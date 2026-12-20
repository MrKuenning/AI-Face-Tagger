"""
ExifTool metadata reader and batch timestamp-preserving writer.

- Reads existing MWG Face Regions (XMP-mwg-rs:RegionList) and flat keywords
  (XMP-dc:Subject, IPTC:Keywords) on initial scan in batches.
- Writes standard MWG Face Regions (normalized center X, Y, W, H, Name, Type=Face)
  plus flat person keywords while preserving all existing non-person keywords.
- Invokes ExifTool in batch mode (-stay_open True -@ argfile) in chunks of ~150
  files, strictly preserving filesystem modification timestamps via both
  ExifTool's -FileModifyDate<FileModifyDate and os.utime() verification.
"""

from __future__ import annotations

import configparser
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from database import FaceRecord, PhotoRecord
from face_engine import ExistingFaceRegion

logger = logging.getLogger(__name__)


@dataclass
class ExistingPhotoMetadata:
    regions: List[ExistingFaceRegion] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    people: List[str] = field(default_factory=list)
    raw_keywords: List[str] = field(default_factory=list)
    has_mwg_regions: bool = False
    has_mp_regions: bool = False
    ignored_regions: List[Tuple[float, float, float, float]] = field(default_factory=list)
    ignore_untagged: bool = False


@dataclass
class PhotoWriteTask:
    photo: PhotoRecord
    confirmed_faces: List[FaceRecord]
    ignored_faces: List[FaceRecord] = field(default_factory=list)
    ignore_untagged: bool = False


@dataclass
class BatchWriteResult:
    succeeded: List[Tuple[int, int, float, List[str]]] = field(default_factory=list)
    # Each succeeded entry: (photo_id, new_file_size, preserved_mtime, written_people_names)
    failed: List[Tuple[str, str]] = field(default_factory=list)
    # Each failed entry: (photo_path, error_message)


def _subprocess_kwargs() -> dict:
    kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return kwargs


def find_exiftool(custom_path: Optional[str] = None) -> Optional[str]:
    """Locate the exiftool executable on PATH or common install directories."""
    if custom_path and Path(custom_path).is_file():
        return str(Path(custom_path))

    for name in ("exiftool", "exiftool.exe", "ExifTool.exe"):
        found = shutil.which(name)
        if found:
            return found

    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "ExifTool" / "ExifTool.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "ExifTool" / "exiftool.exe",
            Path("C:/Program Files/ExifTool/exiftool.exe"),
            Path("C:/Program Files/ExifTool/ExifTool.exe"),
            Path("C:/ExifTool/exiftool.exe"),
        ]
        for cand in candidates:
            if cand.is_file():
                return str(cand)

    return None


def get_exiftool_config_path() -> Optional[str]:
    """Return path to the bundled ExifTool config defining XMP-aifacetagger."""
    candidates = [
        Path(__file__).resolve().parent / "aifacetagger.exiftool.config",
    ]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.insert(0, Path(sys._MEIPASS) / "aifacetagger.exiftool.config")
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _parse_ignored_region_str(raw: str) -> Optional[Tuple[float, float, float, float]]:
    """
    Parse 'x1,y1,x2,y2' into a validated 4-tuple. Current files store normalized
    (0-1) coordinates; files written by early builds stored raw pixel coordinates,
    which are kept as-is (values > 1) and resolved against the image size on scan.
    """
    parts = [p.strip() for p in str(raw).split(",")]
    if len(parts) != 4:
        return None
    try:
        x1, y1, x2, y2 = (float(p) for p in parts)
    except ValueError:
        return None
    if min(x1, y1, x2, y2) < 0.0 or x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def _parse_bool_flag(val) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in ("true", "1", "yes")


def _ensure_list(val) -> List[str]:
    if val is None:
        return []
    if isinstance(val, list):
        return [str(v).strip() for v in val if str(v).strip()]
    s = str(val).strip()
    return [s] if s else []


_PICASA_FACE_RE = re.compile(r"rect64\(([0-9a-fA-F]{1,16})\),([0-9a-fA-F]+)")
_XMP_PACKET_RE = re.compile(rb"<x:xmpmeta\b.*?</x:xmpmeta>", re.DOTALL)
_RDF_PACKET_RE = re.compile(rb"<rdf:RDF\b.*?</rdf:RDF>", re.DOTALL)


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    if ":" in tag:
        return tag.split(":", 1)[1]
    return tag


def _get_attr_or_child(elem: ET.Element, name: str) -> str:
    """Read a value from an XML attribute, direct child, or <rdf:Description> child."""
    targets = [elem]
    for child in elem:
        if _local_tag(child.tag) == "Description":
            targets.append(child)
    for t in targets:
        for k, v in t.attrib.items():
            if _local_tag(k) == name and v and v.strip():
                return v.strip()
        for child in t:
            if _local_tag(child.tag) == name and child.text and child.text.strip():
                return child.text.strip()
    return ""


def _find_child(elem: ET.Element, name: str) -> Optional[ET.Element]:
    for child in elem:
        if _local_tag(child.tag) == name:
            return child
    for child in elem:
        if _local_tag(child.tag) == "Description":
            for grand in child:
                if _local_tag(grand.tag) == name:
                    return grand
    return None


def parse_xmp_xml_metadata(xmp_bytes: bytes) -> ExistingPhotoMetadata:
    """
    Pure-Python parser for embedded XMP packets.
    Extracts:
      - Picasa / standard MWG Face Regions (mwg-rs:RegionInfo / RegionList)
      - Windows Live Photo Gallery / Windows People tags (MP:RegionInfo / MPRI:Regions)
      - Flat keywords (dc:subject)
    Works without requiring ExifTool to be installed.
    """
    meta = ExistingPhotoMetadata()
    if not xmp_bytes:
        return meta

    try:
        xml_text = xmp_bytes.decode("utf-8", errors="replace")
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return meta

    region_names: List[str] = []
    subjects: List[str] = []

    for elem in root.iter():
        ltag = _local_tag(elem.tag)

        # 1) MWG Face Regions: <mwg-rs:RegionList><rdf:Bag><rdf:li ...>
        if ltag == "RegionList":
            for li in elem.iter():
                if _local_tag(li.tag) != "li":
                    continue
                rtype = _get_attr_or_child(li, "Type")
                if rtype and rtype.lower() != "face":
                    continue
                name = _get_attr_or_child(li, "Name")
                if not name:
                    continue
                area_el = _find_child(li, "Area")
                if area_el is not None:
                    try:
                        cx = float(_get_attr_or_child(area_el, "x") or 0.0)
                        cy = float(_get_attr_or_child(area_el, "y") or 0.0)
                        rw = float(_get_attr_or_child(area_el, "w") or 0.0)
                        rh = float(_get_attr_or_child(area_el, "h") or 0.0)
                        if rw > 0.0 and rh > 0.0:
                            meta.has_mwg_regions = True
                            meta.regions.append(
                                ExistingFaceRegion(name=name, cx=cx, cy=cy, w=rw, h=rh)
                            )
                            region_names.append(name)
                    except ValueError:
                        continue

        # 2) Windows Live Photo Gallery / Windows People: <MPRI:Regions><rdf:Bag><rdf:li ...>
        elif ltag == "Regions":
            for li in elem.iter():
                if _local_tag(li.tag) != "li":
                    continue
                name = _get_attr_or_child(li, "PersonDisplayName")
                if not name:
                    continue
                meta.has_mp_regions = True
                region_names.append(name)
                rect_str = _get_attr_or_child(li, "Rectangle")
                if rect_str:
                    parts = [p.strip() for p in rect_str.split(",")]
                    if len(parts) == 4:
                        try:
                            left, top, rw, rh = (float(p) for p in parts)
                            if rw > 0.0 and rh > 0.0:
                                existing_low = {r.name.lower() for r in meta.regions}
                                if name.lower() not in existing_low:
                                    meta.regions.append(
                                        ExistingFaceRegion(
                                            name=name,
                                            cx=left + rw * 0.5,
                                            cy=top + rh * 0.5,
                                            w=rw,
                                            h=rh,
                                        )
                                    )
                        except ValueError:
                            continue

        # 3) Flat keywords: <dc:subject><rdf:Bag><rdf:li>...</rdf:li>
        elif ltag == "subject":
            for li in elem.iter():
                if _local_tag(li.tag) == "li" and li.text and li.text.strip():
                    subjects.append(li.text.strip())

        # 4) Private AI Face Tagger ignored regions & photo-level ignore flag
        elif ltag == "IgnoredRegions":
            for li in elem.iter():
                if _local_tag(li.tag) == "li" and li.text:
                    box = _parse_ignored_region_str(li.text)
                    if box is not None:
                        meta.ignored_regions.append(box)
        elif ltag == "IgnoreUntagged":
            if elem.text and _parse_bool_flag(elem.text):
                meta.ignore_untagged = True
        else:
            # Also check attributes on <rdf:Description aifacetagger:IgnoreUntagged="True">
            for k, v in elem.attrib.items():
                if _local_tag(k) == "IgnoreUntagged" and _parse_bool_flag(v):
                    meta.ignore_untagged = True

    # Deduplicate regions (e.g. when both MWG and WLPG store the same face)
    deduped: List[ExistingFaceRegion] = []
    seen_reg: set[Tuple[str, int, int]] = set()
    for reg in meta.regions:
        key = (reg.name.lower(), int(round(reg.cx * 20)), int(round(reg.cy * 20)))
        if key not in seen_reg:
            seen_reg.add(key)
            deduped.append(reg)
    meta.regions = deduped

    region_names_low = {n.lower() for n in region_names}
    meta.people = list(dict.fromkeys(region_names))
    seen_raw: set[str] = set()
    for kw in subjects:
        low = kw.lower()
        if low not in seen_raw:
            seen_raw.add(low)
            meta.raw_keywords.append(kw)
            if low not in region_names_low:
                meta.keywords.append(kw)
    return meta


def read_xmp_xml_from_file(photo_path: str) -> Optional[ExistingPhotoMetadata]:
    """Read embedded XMP packet directly from an image file without external tools."""
    try:
        # Read first 128 KB (covers 99.9% of JPEG/PNG/WebP XMP headers at 16x less disk I/O)
        with open(photo_path, "rb") as fh:
            data = fh.read(128 * 1024)
        m = _XMP_PACKET_RE.search(data) or _RDF_PACKET_RE.search(data)
        if not m:
            return None
        return parse_xmp_xml_metadata(m.group(0))
    except Exception:
        return None


def parse_microsoft_mp_regions(region_info) -> Tuple[List[ExistingFaceRegion], List[str]]:
    """
    Parse Windows Live Photo Gallery / Microsoft People tags (XMP-MP:RegionInfo).
    Rectangle format is "left, top, width, height" in normalized [0, 1] coords.
    Returns (regions_with_boxes, all_person_names).
    """
    regions: List[ExistingFaceRegion] = []
    names: List[str] = []
    if not isinstance(region_info, dict):
        return regions, names

    raw_list = region_info.get("Regions") or []
    if isinstance(raw_list, dict):
        raw_list = [raw_list]

    for item in raw_list:
        if not isinstance(item, dict):
            continue
        name = str(item.get("PersonDisplayName", "")).strip()
        if not name:
            continue
        names.append(name)
        rect_str = item.get("Rectangle")
        if isinstance(rect_str, str):
            parts = [p.strip() for p in rect_str.split(",")]
            if len(parts) == 4:
                try:
                    left, top, rw, rh = (float(p) for p in parts)
                    if rw > 0.0 and rh > 0.0:
                        cx = left + rw * 0.5
                        cy = top + rh * 0.5
                        regions.append(
                            ExistingFaceRegion(name=name, cx=cx, cy=cy, w=rw, h=rh)
                        )
                except ValueError:
                    continue
    return regions, names


def parse_picasa_rect64(hex_str: str) -> Optional[Tuple[float, float, float, float]]:
    """
    Decode a Picasa rect64(HEX) value into normalized center (cx, cy, w, h).
    """
    try:
        val = int(hex_str, 16)
    except ValueError:
        return None
    left = ((val >> 48) & 0xFFFF) / 65535.0
    top = ((val >> 32) & 0xFFFF) / 65535.0
    right = ((val >> 16) & 0xFFFF) / 65535.0
    bottom = (val & 0xFFFF) / 65535.0
    rw = right - left
    rh = bottom - top
    if rw <= 0.0 or rh <= 0.0:
        return None
    return (left + rw * 0.5, top + rh * 0.5, rw, rh)


def read_picasa_ini_regions(photo_paths: Sequence[str]) -> Dict[str, List[ExistingFaceRegion]]:
    """
    Read legacy Picasa face tags from .picasa.ini / Picasa.ini sidecar files
    in each photo's folder. Returns {normalized_photo_path: [ExistingFaceRegion, ...]}.
    """
    out: Dict[str, List[ExistingFaceRegion]] = {}
    by_dir: Dict[str, List[str]] = {}
    for p in photo_paths:
        norm = os.path.normpath(os.path.abspath(p))
        by_dir.setdefault(os.path.dirname(norm), []).append(norm)

    for folder, files in by_dir.items():
        ini_path = None
        for candidate in (".picasa.ini", "Picasa.ini"):
            full = os.path.join(folder, candidate)
            if os.path.isfile(full):
                ini_path = full
                break
        if ini_path is None:
            continue

        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str  # preserve case
        try:
            with open(ini_path, "r", encoding="utf-8-sig", errors="replace") as fh:
                parser.read_file(fh)
        except Exception as exc:
            logger.debug("Could not parse %s: %s", ini_path, exc)
            continue

        contacts: Dict[str, str] = {}
        for sec_name in ("Contacts2", "Contacts"):
            if parser.has_section(sec_name):
                for hash_id, val in parser.items(sec_name):
                    person_name = val.split(";")[0].strip()
                    if person_name:
                        contacts[hash_id.strip().lower()] = person_name

        # Map lowercase filename -> section name for case-insensitive lookup
        section_lookup = {s.lower(): s for s in parser.sections()}
        for norm_path in files:
            fname_low = os.path.basename(norm_path).lower()
            sec = section_lookup.get(fname_low)
            if not sec or not parser.has_option(sec, "faces"):
                continue
            faces_val = parser.get(sec, "faces", fallback="")
            regions: List[ExistingFaceRegion] = []
            for m in _PICASA_FACE_RE.finditer(faces_val):
                rect_hex, hash_id = m.group(1), m.group(2).lower()
                name = contacts.get(hash_id, "").strip()
                if not name or name.lower() == "ffffffffffffffff":
                    continue
                box = parse_picasa_rect64(rect_hex)
                if box is not None:
                    cx, cy, rw, rh = box
                    regions.append(ExistingFaceRegion(name=name, cx=cx, cy=cy, w=rw, h=rh))
            if regions:
                out[norm_path] = regions

    return out


def read_existing_metadata_batch(
    photo_paths: Sequence[str],
    exiftool_path: Optional[str] = None,
    chunk_size: int = 150,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, ExistingPhotoMetadata]:
    """
    Read existing people tags and flat keywords from photos in chunks:
    - Picasa / standard MWG Face Regions (XMP-mwg-rs:RegionList)
    - Windows People / Microsoft Photo Regions (XMP-MP:RegionInfo)
    - Legacy Picasa .picasa.ini sidecar files
    - Flat keywords (XMP-dc:Subject, IPTC:Keywords)
    """
    results: Dict[str, ExistingPhotoMetadata] = {}
    total = len(photo_paths)
    if total == 0:
        return results

    # 1) Read legacy .picasa.ini sidecars (fast, folder-level)
    picasa_ini_map = read_picasa_ini_regions(photo_paths)
    exe = find_exiftool(exiftool_path)

    # 2) Only run pure-Python 128 KB XMP header scan when ExifTool is NOT available
    # (avoids double-reading every file on 170k+ libraries when ExifTool is present)
    if not exe:
        for p in photo_paths:
            if cancel_check and cancel_check():
                return results
            norm_p = os.path.normpath(os.path.abspath(p))
            xmp_meta = read_xmp_xml_from_file(norm_p)
            if xmp_meta is not None and (
                xmp_meta.regions
                or xmp_meta.keywords
                or xmp_meta.people
                or xmp_meta.raw_keywords
                or xmp_meta.ignored_regions
                or xmp_meta.ignore_untagged
            ):
                results[norm_p] = xmp_meta

    cfg_path = get_exiftool_config_path()
    if exe:
        for start in range(0, total, chunk_size):
            if cancel_check and cancel_check():
                return results
            chunk = [
                os.path.normpath(os.path.abspath(p))
                for p in photo_paths[start : start + chunk_size]
            ]
            if progress_cb:
                progress_cb(
                    start,
                    total,
                    f"Reading metadata ({start + 1}-{min(total, start + len(chunk))} of {total})...",
                )
            argfile_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    suffix=".args",
                    delete=False,
                ) as tf:
                    argfile_path = tf.name
                    tf.write("-fast2\n")
                    tf.write("-j\n")
                    tf.write("-n\n")
                    tf.write("-G1\n")
                    tf.write("-struct\n")
                    tf.write("-charset\n")
                    tf.write("filename=utf8\n")
                    tf.write("-XMP-mwg-rs:RegionInfo\n")
                    tf.write("-XMP-MP:RegionInfoMP\n")
                    tf.write("-XMP-dc:Subject\n")
                    tf.write("-IPTC:Keywords\n")
                    tf.write("-XMP-aifacetagger:IgnoredRegions\n")
                    tf.write("-XMP-aifacetagger:IgnoreUntagged\n")
                    for p in chunk:
                        tf.write(f"{p}\n")

                cmd = [exe]
                if cfg_path:
                    cmd.extend(["-config", cfg_path])
                cmd.extend(["-@", argfile_path])
                proc = subprocess.run(
                    cmd,
                    **_subprocess_kwargs(),
                )
                if not proc.stdout.strip():
                    continue

                entries = json.loads(proc.stdout)
                for entry in entries:
                    src = entry.get("SourceFile")
                    if not src:
                        continue
                    norm_src = os.path.normpath(os.path.abspath(src))
                    # Merge into any already-parsed pure-Python XMP metadata (never wipe regions!)
                    meta = results.get(norm_src, ExistingPhotoMetadata())
                    region_names: List[str] = list(meta.people)

                    # 1) Parse MWG Face Regions (XMP-mwg-rs:RegionInfo -> RegionList)
                    mwg_info = entry.get("XMP-mwg-rs:RegionInfo") or entry.get("RegionInfo")
                    raw_regions = []
                    if isinstance(mwg_info, dict) and "RegionList" in mwg_info:
                        raw_regions = mwg_info.get("RegionList") or []
                    elif "RegionList" in entry:
                        raw_regions = entry.get("RegionList") or []
                    if isinstance(raw_regions, dict):
                        raw_regions = [raw_regions]

                    existing_keys = {
                        (r.name.lower(), int(round(r.cx * 20)), int(round(r.cy * 20)))
                        for r in meta.regions
                    }
                    for reg in raw_regions:
                        if not isinstance(reg, dict):
                            continue
                        rtype = str(reg.get("Type", "Face"))
                        if rtype and rtype.lower() != "face":
                            continue
                        name = str(reg.get("Name", "")).strip()
                        area = reg.get("Area")
                        if name and isinstance(area, dict):
                            try:
                                cx = float(area.get("X", 0.0))
                                cy = float(area.get("Y", 0.0))
                                rw = float(area.get("W", 0.0))
                                rh = float(area.get("H", 0.0))
                                if rw > 0.0 and rh > 0.0:
                                    meta.has_mwg_regions = True
                                    k = (name.lower(), int(round(cx * 20)), int(round(cy * 20)))
                                    if k not in existing_keys:
                                        existing_keys.add(k)
                                        meta.regions.append(
                                            ExistingFaceRegion(name=name, cx=cx, cy=cy, w=rw, h=rh)
                                        )
                                    region_names.append(name)
                            except (TypeError, ValueError):
                                continue

                    # 2) Parse Windows People tags (XMP-MP:RegionInfoMP / XMP-MP:RegionInfo)
                    mp_info = (
                        entry.get("XMP-MP:RegionInfoMP")
                        or entry.get("XMP-MP:RegionInfo")
                    )
                    mp_regions, mp_names = parse_microsoft_mp_regions(mp_info)
                    if mp_regions or mp_names:
                        meta.has_mp_regions = True
                    region_names.extend(mp_names)
                    for mr in mp_regions:
                        k = (mr.name.lower(), int(round(mr.cx * 20)), int(round(mr.cy * 20)))
                        if k not in existing_keys:
                            existing_keys.add(k)
                            meta.regions.append(mr)

                    # Parse flat keywords from both XMP-dc:Subject and IPTC:Keywords
                    seen_lower: set[str] = set()
                    merged_kw: List[str] = []
                    raw_kw = (
                        list(meta.raw_keywords)
                        + list(meta.keywords)
                        + _ensure_list(entry.get("XMP-dc:Subject") or entry.get("Subject"))
                        + _ensure_list(entry.get("IPTC:Keywords") or entry.get("Keywords"))
                    )
                    for kw in raw_kw:
                        low = kw.lower()
                        if low not in seen_lower:
                            seen_lower.add(low)
                            merged_kw.append(kw)

                    # Parse private AI Face Tagger ignored regions & photo-level flag
                    raw_ign = _ensure_list(
                        entry.get("XMP-aifacetagger:IgnoredRegions")
                        or entry.get("IgnoredRegions")
                    )
                    if raw_ign:
                        seen_ign = {
                            (int(round(b[0] * 50)), int(round(b[1] * 50)), int(round(b[2] * 50)), int(round(b[3] * 50)))
                            for b in meta.ignored_regions
                        }
                        for rs in raw_ign:
                            box = _parse_ignored_region_str(rs)
                            if box is not None:
                                bk = (
                                    int(round(box[0] * 50)),
                                    int(round(box[1] * 50)),
                                    int(round(box[2] * 50)),
                                    int(round(box[3] * 50)),
                                )
                                if bk not in seen_ign:
                                    seen_ign.add(bk)
                                    meta.ignored_regions.append(box)
                    if _parse_bool_flag(
                        entry.get("XMP-aifacetagger:IgnoreUntagged")
                        or entry.get("IgnoreUntagged")
                    ):
                        meta.ignore_untagged = True

                    # Keep full raw_keywords for cleanup tools, and non-person keywords for merging
                    region_names_lower = {n.lower() for n in region_names}
                    meta.people = list(dict.fromkeys(region_names))
                    meta.raw_keywords = merged_kw
                    meta.keywords = [
                        kw for kw in merged_kw if kw.lower() not in region_names_lower
                    ]
                    if (
                        meta.regions
                        or meta.keywords
                        or meta.people
                        or meta.raw_keywords
                        or meta.ignored_regions
                        or meta.ignore_untagged
                    ):
                        results[norm_src] = meta
            except Exception as exc:
                logger.warning("Failed to read existing metadata chunk via ExifTool: %s", exc)
            finally:
                if argfile_path and os.path.exists(argfile_path):
                    try:
                        os.remove(argfile_path)
                    except OSError:
                        pass
    else:
        logger.info("ExifTool not found; using .picasa.ini fallback only if present.")

    # 3) Merge legacy .picasa.ini regions if a photo had no embedded XMP regions
    for norm_src, ini_regions in picasa_ini_map.items():
        meta = results.setdefault(norm_src, ExistingPhotoMetadata())
        if not meta.regions:
            meta.regions.extend(ini_regions)
            ini_names = [r.name for r in ini_regions]
            meta.people = list(dict.fromkeys(meta.people + ini_names))
            ini_names_low = {n.lower() for n in ini_names}
            meta.keywords = [kw for kw in meta.keywords if kw.lower() not in ini_names_low]

    return results


def _sanitize_arg_value(value: str) -> str:
    """Strip CR/LF so values never split across lines in an ExifTool -@ argfile."""
    return value.replace("\r", " ").replace("\n", " ").strip()


def _parse_numbered_ready_blocks(output: str) -> Dict[int, str]:
    """Parse ExifTool -execute{idx} output into {idx: block_text} safely."""
    blocks: Dict[int, str] = {}
    pos = 0
    for m in re.finditer(r"\{ready(\d+)\}", output):
        idx = int(m.group(1))
        blocks[idx] = output[pos : m.start()]
        pos = m.end()
    return blocks


def _escape_struct_value(value: str) -> str:
    """Escape special characters for ExifTool struct string values."""
    # In ExifTool struct syntax, '|' escapes '|', ',', '}', ']', '='
    out = _sanitize_arg_value(value).replace("|", "||")
    for ch in (",", "}", "]", "=", "{", "["):
        out = out.replace(ch, f"|{ch}")
    return out


def build_mwg_region_info_arg(photo: PhotoRecord, confirmed_faces: Sequence[FaceRecord]) -> str:
    """
    Build the ExifTool -XMP-mwg-rs:RegionInfo=... argument for a photo.
    Converts pixel bounding boxes (x1, y1, x2, y2) to MWG normalized center
    coordinates (X, Y, W, H in [0.0, 1.0]).
    """
    valid_faces = [
        f for f in confirmed_faces
        if f.status == "confirmed" and f.person_name and photo.width > 0 and photo.height > 0
    ]
    if not valid_faces:
        return "-XMP-mwg-rs:RegionInfo="

    region_items: List[str] = []
    w_img = float(photo.width)
    h_img = float(photo.height)

    for face in valid_faces:
        x1 = max(0.0, min(w_img, face.bbox_x1))
        y1 = max(0.0, min(h_img, face.bbox_y1))
        x2 = max(0.0, min(w_img, face.bbox_x2))
        y2 = max(0.0, min(h_img, face.bbox_y2))

        rw = max(1e-6, (x2 - x1) / w_img)
        rh = max(1e-6, (y2 - y1) / h_img)
        cx = max(0.0, min(1.0, ((x1 + x2) * 0.5) / w_img))
        cy = max(0.0, min(1.0, ((y1 + y2) * 0.5) / h_img))

        safe_name = _escape_struct_value(face.person_name or "")
        region_items.append(
            f"{{Area={{X={cx:.6f},Y={cy:.6f},W={rw:.6f},H={rh:.6f},Unit=normalized}},"
            f"Name={safe_name},Type=Face}}"
        )

    regions_str = ",".join(region_items)
    return (
        f"-XMP-mwg-rs:RegionInfo={{AppliedToDimensions="
        f"{{W={photo.width},H={photo.height},Unit=pixel}},"
        f"RegionList=[{regions_str}]}}"
    )


def build_microsoft_mp_region_info_arg(
    photo: PhotoRecord, confirmed_faces: Sequence[FaceRecord]
) -> str:
    """
    Build the ExifTool -XMP-MP:RegionInfo=... argument for standard Windows
    People / Microsoft Photo Region tags.
    Converts pixel bounding boxes (x1, y1, x2, y2) to top-left normalized
    Rectangle strings ("left, top, width, height") with struct-escaped commas.
    """
    valid_faces = [
        f
        for f in confirmed_faces
        if f.status == "confirmed" and f.person_name and photo.width > 0 and photo.height > 0
    ]
    if not valid_faces:
        return "-XMP-MP:RegionInfoMP="

    region_items: List[str] = []
    w_img = float(photo.width)
    h_img = float(photo.height)

    for face in valid_faces:
        x1 = max(0.0, min(w_img, face.bbox_x1))
        y1 = max(0.0, min(h_img, face.bbox_y1))
        x2 = max(0.0, min(w_img, face.bbox_x2))
        y2 = max(0.0, min(h_img, face.bbox_y2))

        left = max(0.0, min(1.0, x1 / w_img))
        top = max(0.0, min(1.0, y1 / h_img))
        rw = max(1e-6, (x2 - x1) / w_img)
        rh = max(1e-6, (y2 - y1) / h_img)

        safe_name = _escape_struct_value(face.person_name or "")
        rect_escaped = _escape_struct_value(f"{left:.6f}, {top:.6f}, {rw:.6f}, {rh:.6f}")
        region_items.append(
            f"{{PersonDisplayName={safe_name},Rectangle={rect_escaped}}}"
        )

    regions_str = ",".join(region_items)
    return f"-XMP-MP:RegionInfoMP={{Regions=[{regions_str}]}}"


def compute_merged_keywords(
    existing_keywords: Sequence[str],
    previous_people: Sequence[str],
    current_people: Sequence[str],
) -> List[str]:
    """
    Preserve all existing non-person keywords while updating person keywords
    to match current_people (removing old/renamed/deleted person names that
    are no longer tagged on this photo).
    """
    prev_lower = {p.strip().lower() for p in previous_people if p.strip()}
    curr_clean = list(dict.fromkeys(p.strip() for p in current_people if p.strip()))
    curr_lower = {p.lower() for p in curr_clean}

    merged: List[str] = []
    seen: set[str] = set()

    # Keep all non-person existing keywords
    for kw in existing_keywords:
        clean = kw.strip()
        if not clean:
            continue
        low = clean.lower()
        if low in prev_lower and low not in curr_lower:
            continue
        if low not in seen:
            seen.add(low)
            merged.append(clean)

    # Add current confirmed people
    for person in curr_clean:
        low = person.lower()
        if low not in seen:
            seen.add(low)
            merged.append(person)

    return merged


def build_photo_exiftool_args(
    task: PhotoWriteTask,
    write_mwg_regions: bool = True,
    write_mp_regions: bool = True,
    write_keywords: bool = True,
    write_ignored_metadata: bool = True,
    exec_index: Optional[int] = None,
) -> List[str]:
    """Build the ExifTool argument lines for a single photo."""
    photo = task.photo
    confirmed_people = list(
        dict.fromkeys(
            f.person_name.strip()
            for f in task.confirmed_faces
            if f.status == "confirmed" and f.person_name
        )
    )
    args: List[str] = [
        "-m",
        "-charset",
        "filename=utf8",
        "-charset",
        "iptc=utf8",
        "-overwrite_original",
        "-FileModifyDate<FileModifyDate",
    ]
    if write_mwg_regions:
        args.append(build_mwg_region_info_arg(photo, task.confirmed_faces))
    if write_mp_regions:
        args.append(build_microsoft_mp_region_info_arg(photo, task.confirmed_faces))
    if write_keywords:
        merged_keywords = compute_merged_keywords(
            photo.existing_keywords,
            photo.existing_people,
            confirmed_people,
        )
        args.append("-XMP-dc:Subject=")
        args.append("-IPTC:Keywords=")
        for kw in merged_keywords:
            safe_kw = _sanitize_arg_value(kw)
            if safe_kw:
                args.append(f"-XMP-dc:Subject+={safe_kw}")
                args.append(f"-IPTC:Keywords+={safe_kw}")
    if write_ignored_metadata:
        args.append("-XMP-aifacetagger:IgnoredRegions=")
        args.append("-XMP-aifacetagger:IgnoreUntagged=")
        w_img = float(photo.width)
        h_img = float(photo.height)
        if w_img > 0 and h_img > 0:
            for f in task.ignored_faces:
                if f.status != "ignored":
                    continue
                nx1 = max(0.0, min(1.0, f.bbox_x1 / w_img))
                ny1 = max(0.0, min(1.0, f.bbox_y1 / h_img))
                nx2 = max(0.0, min(1.0, f.bbox_x2 / w_img))
                ny2 = max(0.0, min(1.0, f.bbox_y2 / h_img))
                if nx2 > nx1 and ny2 > ny1:
                    args.append(
                        f"-XMP-aifacetagger:IgnoredRegions+="
                        f"{nx1:.5f},{ny1:.5f},{nx2:.5f},{ny2:.5f}"
                    )
        if task.ignore_untagged:
            args.append("-XMP-aifacetagger:IgnoreUntagged=True")
    args.append(photo.path)
    args.append(f"-execute{exec_index}" if exec_index is not None else "-execute")
    return args


def write_metadata_batch(
    tasks: Sequence[PhotoWriteTask],
    exiftool_path: Optional[str] = None,
    chunk_size: int = 150,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    write_mwg_regions: bool = True,
    write_mp_regions: bool = True,
    write_keywords: bool = True,
    write_ignored_metadata: bool = True,
) -> BatchWriteResult:
    """
    Write MWG Face Regions, Windows People (XMP-MP) Regions, and/or flat keywords
    to dirty photos in chunks of ~150 using ExifTool (-stay_open True -@ argfile),
    strictly preserving original filesystem modification timestamps.
    """
    result = BatchWriteResult()
    total = len(tasks)
    if total == 0:
        return result

    exe = find_exiftool(exiftool_path)
    if not exe:
        raise FileNotFoundError(
            "ExifTool executable was not found. Please install ExifTool and add it "
            "to your system PATH (see README.md for instructions)."
        )

    cfg_path = get_exiftool_config_path() if write_ignored_metadata else None
    effective_write_ignored = bool(write_ignored_metadata and cfg_path)

    processed = 0
    for start in range(0, total, chunk_size):
        if cancel_check and cancel_check():
            break

        chunk = tasks[start : start + chunk_size]
        # Snapshot original timestamps before ExifTool touches any file
        orig_times: Dict[str, Tuple[int, int]] = {}
        valid_chunk: List[PhotoWriteTask] = []
        for task in chunk:
            p = task.photo.path
            if not os.path.isfile(p):
                result.failed.append((p, "File not found on disk"))
                processed += 1
                continue
            try:
                st = os.stat(p)
                # Remove any stale leftover *_exiftool_tmp from an earlier interrupted run
                tmp_path = p + "_exiftool_tmp"
                if os.path.isfile(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                orig_times[p] = (st.st_atime_ns, st.st_mtime_ns)
                valid_chunk.append(task)
            except OSError as exc:
                result.failed.append((p, f"Cannot stat file: {exc}"))
                processed += 1

        if not valid_chunk:
            if progress_cb:
                progress_cb(processed, total, f"Processed {processed}/{total} photos...")
            continue

        if progress_cb:
            progress_cb(
                processed,
                total,
                f"Writing metadata batch ({start + 1}-{min(total, start + len(chunk))} of {total})...",
            )

        argfile_path = None
        handled_in_chunk = 0
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".args",
                delete=False,
            ) as tf:
                argfile_path = tf.name
                for idx, task in enumerate(valid_chunk):
                    for line in build_photo_exiftool_args(
                        task,
                        write_mwg_regions=write_mwg_regions,
                        write_mp_regions=write_mp_regions,
                        write_keywords=write_keywords,
                        write_ignored_metadata=effective_write_ignored,
                        exec_index=idx,
                    ):
                        tf.write(f"{line}\n")
                tf.write("-stay_open\n")
                tf.write("False\n")

            run_kw = _subprocess_kwargs()
            run_kw["stderr"] = subprocess.STDOUT
            cmd = [exe]
            if cfg_path:
                cmd.extend(["-config", cfg_path])
            cmd.extend(["-stay_open", "True", "-@", argfile_path])
            proc = subprocess.run(
                cmd,
                **run_kw,
            )

            # Parse numbered "{ready{idx}}" blocks so output can never shift out of alignment
            stdout_blocks = _parse_numbered_ready_blocks(proc.stdout)

            for idx, task in enumerate(valid_chunk):
                p = task.photo.path
                block = stdout_blocks.get(idx, "")
                # Strictly verify and restore original filesystem timestamps
                atime_ns, mtime_ns = orig_times[p]
                try:
                    cur_st = os.stat(p)
                    if cur_st.st_mtime_ns != mtime_ns:
                        os.utime(p, ns=(atime_ns, mtime_ns))
                        cur_st = os.stat(p)
                    new_size = cur_st.st_size
                    new_mtime = cur_st.st_mtime
                except OSError as exc:
                    result.failed.append((p, f"Timestamp verification failed: {exc}"))
                    handled_in_chunk += 1
                    processed += 1
                    continue

                if "1 image files updated" in block or "1 image files unchanged" in block:
                    confirmed_people = list(
                        dict.fromkeys(
                            f.person_name.strip()
                            for f in task.confirmed_faces
                            if f.status == "confirmed" and f.person_name
                        )
                    )
                    result.succeeded.append((task.photo.id, new_size, new_mtime, confirmed_people))
                else:
                    err_detail = block.strip() or "ExifTool reported an error"
                    result.failed.append((p, err_detail))

                handled_in_chunk += 1
                processed += 1

        except Exception as exc:
            for task in valid_chunk[handled_in_chunk:]:
                result.failed.append((task.photo.path, str(exc)))
                processed += 1
        finally:
            if argfile_path and os.path.exists(argfile_path):
                try:
                    os.remove(argfile_path)
                except OSError:
                    pass

        if progress_cb:
            progress_cb(processed, total, f"Saved metadata for {processed}/{total} photos...")

    return result


@dataclass
class KeywordCleanupResult:
    cleaned: List[Tuple[int, int, float, List[str]]] = field(default_factory=list)
    skipped: int = 0
    failed: List[Tuple[str, str]] = field(default_factory=list)


def filter_out_person_keywords(
    existing_keywords: Sequence[str],
    person_names: Sequence[str],
) -> Tuple[List[str], bool]:
    """
    Remove any keywords matching person_names (case-insensitive) while preserving
    order and all non-person keywords. Returns (remaining_keywords, changed).
    """
    remove_lower = {p.strip().lower() for p in person_names if p and p.strip()}
    remaining: List[str] = []
    seen: set[str] = set()
    changed = False
    for kw in existing_keywords:
        clean = kw.strip()
        if not clean:
            continue
        low = clean.lower()
        if low in remove_lower:
            changed = True
            continue
        if low not in seen:
            seen.add(low)
            remaining.append(clean)
    return remaining, changed


def strip_person_keywords_batch(
    photo_entries: Sequence[Tuple[int, str, Sequence[str]]],
    exiftool_path: Optional[str] = None,
    chunk_size: int = 150,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> KeywordCleanupResult:
    """
    Safely strip person names from XMP-dc:Subject and IPTC:Keywords across
    the given photos without touching face regions, non-person keywords, or
    original file modification timestamps.

    Each item in photo_entries is (photo_id, photo_path, known_person_names_for_photo).
    Reads each photo's current keywords and face regions fresh from disk before modifying.
    """
    result = KeywordCleanupResult()
    total = len(photo_entries)
    if total == 0:
        return result

    exe = find_exiftool(exiftool_path)
    if not exe:
        raise FileNotFoundError(
            "ExifTool executable was not found. Please install ExifTool and add it "
            "to your system PATH (see README.md for instructions)."
        )

    cfg_path = get_exiftool_config_path() if write_ignored_metadata else None
    effective_write_ignored = bool(write_ignored_metadata and cfg_path)

    processed = 0
    for start in range(0, total, chunk_size):
        if cancel_check and cancel_check():
            break

        chunk = photo_entries[start : start + chunk_size]
        existing_entries: List[Tuple[int, str, Sequence[str]]] = []
        for pid, ppath, pnames in chunk:
            if not os.path.isfile(ppath):
                result.skipped += 1
                processed += 1
                continue
            existing_entries.append((pid, ppath, pnames))

        if not existing_entries:
            if progress_cb:
                progress_cb(processed, total, f"Checked {processed}/{total} photos...")
            continue

        if progress_cb:
            progress_cb(
                processed,
                total,
                f"Inspecting keywords ({start + 1}-{min(total, start + len(chunk))} of {total})...",
            )

        fresh_meta = read_existing_metadata_batch(
            [p for _, p, _ in existing_entries],
            exiftool_path=exe,
            chunk_size=chunk_size,
            cancel_check=cancel_check,
        )
        if cancel_check and cancel_check():
            break

        to_write: List[Tuple[int, str, List[str]]] = []
        for pid, ppath, db_names in existing_entries:
            norm_p = os.path.normpath(os.path.abspath(ppath))
            meta = fresh_meta.get(norm_p)
            if meta is None or not meta.raw_keywords:
                result.skipped += 1
                processed += 1
                continue

            names_to_strip = list(db_names) + list(meta.people) + [r.name for r in meta.regions]
            remaining, changed = filter_out_person_keywords(meta.raw_keywords, names_to_strip)
            if not changed:
                result.skipped += 1
                processed += 1
                continue

            to_write.append((pid, ppath, remaining))

        if not to_write:
            if progress_cb:
                progress_cb(processed, total, f"Checked {processed}/{total} photos...")
            continue

        orig_times: Dict[str, Tuple[int, int]] = {}
        valid_write: List[Tuple[int, str, List[str]]] = []
        for pid, ppath, remaining in to_write:
            try:
                st = os.stat(ppath)
                tmp_path = ppath + "_exiftool_tmp"
                if os.path.isfile(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                orig_times[ppath] = (st.st_atime_ns, st.st_mtime_ns)
                valid_write.append((pid, ppath, remaining))
            except OSError as exc:
                result.failed.append((ppath, f"Cannot stat file: {exc}"))
                processed += 1

        if not valid_write:
            continue

        if progress_cb:
            progress_cb(
                processed,
                total,
                f"Cleaning person keywords from {len(valid_write)} photo(s)...",
            )

        argfile_path = None
        handled_in_chunk = 0
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".args",
                delete=False,
            ) as tf:
                argfile_path = tf.name
                for idx, (_, ppath, remaining) in enumerate(valid_write):
                    tf.write("-m\n")
                    tf.write("-charset\n")
                    tf.write("filename=utf8\n")
                    tf.write("-charset\n")
                    tf.write("iptc=utf8\n")
                    tf.write("-overwrite_original\n")
                    tf.write("-FileModifyDate<FileModifyDate\n")
                    tf.write("-XMP-dc:Subject=\n")
                    tf.write("-IPTC:Keywords=\n")
                    for kw in remaining:
                        safe_kw = _sanitize_arg_value(kw)
                        if safe_kw:
                            tf.write(f"-XMP-dc:Subject+={safe_kw}\n")
                            tf.write(f"-IPTC:Keywords+={safe_kw}\n")
                    tf.write(f"{ppath}\n")
                    tf.write(f"-execute{idx}\n")
                tf.write("-stay_open\n")
                tf.write("False\n")

            run_kw = _subprocess_kwargs()
            run_kw["stderr"] = subprocess.STDOUT
            proc = subprocess.run(
                [exe, "-stay_open", "True", "-@", argfile_path],
                **run_kw,
            )
            stdout_blocks = _parse_numbered_ready_blocks(proc.stdout)

            for idx, (pid, ppath, remaining) in enumerate(valid_write):
                block = stdout_blocks.get(idx, "")
                atime_ns, mtime_ns = orig_times[ppath]
                try:
                    cur_st = os.stat(ppath)
                    if cur_st.st_mtime_ns != mtime_ns:
                        os.utime(ppath, ns=(atime_ns, mtime_ns))
                        cur_st = os.stat(ppath)
                    new_size = cur_st.st_size
                    new_mtime = cur_st.st_mtime
                except OSError as exc:
                    result.failed.append((ppath, f"Timestamp verification failed: {exc}"))
                    handled_in_chunk += 1
                    processed += 1
                    continue

                if "1 image files updated" in block or "1 image files unchanged" in block:
                    result.cleaned.append((pid, new_size, new_mtime, remaining))
                else:
                    err_detail = block.strip() or "ExifTool reported an error"
                    result.failed.append((ppath, err_detail))
                handled_in_chunk += 1
                processed += 1
        except Exception as exc:
            for _, ppath, _ in valid_write[handled_in_chunk:]:
                result.failed.append((ppath, str(exc)))
                processed += 1
        finally:
            if argfile_path and os.path.exists(argfile_path):
                try:
                    os.remove(argfile_path)
                except OSError:
                    pass

        if progress_cb:
            progress_cb(processed, total, f"Processed {processed}/{total} photos...")

    return result


@dataclass
class UpgradeTagsResult:
    upgraded: List[Tuple[int, int, float, List[str]]] = field(default_factory=list)
    skipped: int = 0
    failed: List[Tuple[str, str]] = field(default_factory=list)


def photo_needs_tag_upgrade(
    meta: Optional[ExistingPhotoMetadata],
    want_mwg: bool = True,
    want_mp: bool = True,
) -> bool:
    """Return True if the photo is missing at least one requested face-region format."""
    if meta is None:
        return bool(want_mwg or want_mp)
    if want_mwg and not meta.has_mwg_regions:
        return True
    if want_mp and not meta.has_mp_regions:
        return True
    return False


def upgrade_dual_face_tags_batch(
    tasks: Sequence[PhotoWriteTask],
    exiftool_path: Optional[str] = None,
    chunk_size: int = 150,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    write_mwg_regions: bool = True,
    write_mp_regions: bool = True,
    write_keywords: bool = False,
) -> UpgradeTagsResult:
    """
    Inspect confirmed photos on disk and upgrade any photo that is missing
    Picasa/MWG (XMP-mwg-rs:RegionInfo) or Windows People/WLPG (XMP-MP:RegionInfoMP)
    so every tagged photo has both formats, while skipping photos that already
    have both and strictly preserving original file modification timestamps.
    """
    result = UpgradeTagsResult()
    total = len(tasks)
    if total == 0:
        return result

    exe = find_exiftool(exiftool_path)
    if not exe:
        raise FileNotFoundError(
            "ExifTool executable was not found. Please install ExifTool and add it "
            "to your system PATH (see README.md for instructions)."
        )

    cfg_path = get_exiftool_config_path() if write_ignored_metadata else None
    effective_write_ignored = bool(write_ignored_metadata and cfg_path)

    processed = 0
    for start in range(0, total, chunk_size):
        if cancel_check and cancel_check():
            break

        chunk = tasks[start : start + chunk_size]
        existing_tasks: List[PhotoWriteTask] = []
        for task in chunk:
            if not os.path.isfile(task.photo.path):
                result.skipped += 1
                processed += 1
                continue
            existing_tasks.append(task)

        if not existing_tasks:
            if progress_cb:
                progress_cb(processed, total, f"Checked {processed:,}/{total:,} photos...")
            continue

        if progress_cb:
            progress_cb(
                processed,
                total,
                f"Checking tag formats ({start + 1:,}-{min(total, start + len(chunk)):,} of {total:,})...",
            )

        fresh_meta = read_existing_metadata_batch(
            [t.photo.path for t in existing_tasks],
            exiftool_path=exe,
            chunk_size=chunk_size,
            cancel_check=cancel_check,
        )
        if cancel_check and cancel_check():
            break

        to_upgrade: List[PhotoWriteTask] = []
        for task in existing_tasks:
            norm_p = os.path.normpath(os.path.abspath(task.photo.path))
            meta = fresh_meta.get(norm_p)
            if not photo_needs_tag_upgrade(
                meta, want_mwg=write_mwg_regions, want_mp=write_mp_regions
            ):
                result.skipped += 1
                processed += 1
                continue
            to_upgrade.append(task)

        if not to_upgrade:
            if progress_cb:
                progress_cb(processed, total, f"Checked {processed:,}/{total:,} photos...")
            continue

        if progress_cb:
            progress_cb(
                processed,
                total,
                f"Upgrading {len(to_upgrade)} photo(s) ({processed:,}/{total:,})...",
            )

        batch_res = write_metadata_batch(
            to_upgrade,
            exiftool_path=exe,
            chunk_size=chunk_size,
            cancel_check=cancel_check,
            write_mwg_regions=write_mwg_regions,
            write_mp_regions=write_mp_regions,
            write_keywords=write_keywords,
        )
        result.upgraded.extend(batch_res.succeeded)
        result.failed.extend(batch_res.failed)
        processed += len(to_upgrade)

        if progress_cb:
            progress_cb(
                processed,
                total,
                f"Upgraded {len(result.upgraded):,} photo(s) ({processed:,}/{total:,} checked)...",
            )

    return result
