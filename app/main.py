"""
Main entry point, QThread background workers, and MainWindow controller
for the Picasa-style AI Face Tagger desktop application.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import faulthandler
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

# Keep Windows DLL directory handles alive & pre-import onnxruntime BEFORE PyQt6.
_EARLY_DLL_HANDLES: List = []
try:
    if sys.platform == "win32":
        _search_roots = [Path(_sp) for _sp in list(sys.path)]
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            _search_roots.insert(0, Path(sys._MEIPASS))
        for _root in _search_roots:
            _nv = _root / "nvidia"
            if _nv.is_dir():
                for _dll in _nv.rglob("*.dll"):
                    _d = str(_dll.parent)
                    if hasattr(os, "add_dll_directory"):
                        try:
                            _EARLY_DLL_HANDLES.append(os.add_dll_directory(_d))
                        except OSError:
                            pass
                    if _d not in os.environ.get("PATH", ""):
                        os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")
    import onnxruntime as _ort_preload  # noqa: F401
except Exception:
    pass

from PyQt6.QtCore import Qt, QtMsgType, QThread, QTimer, pyqtSignal, qInstallMessageHandler
from PyQt6.QtGui import QAction, QDragEnterEvent, QDropEvent, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QSplitter,
    QStackedWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from database import (
    DEFAULT_EXCLUDE_PATTERNS,
    FaceDatabase,
    FaceRecord,
    ThumbDatabase,
    parse_exclude_patterns,
    path_matches_exclude,
)
from face_engine import (
    SUPPORTED_EXTENSIONS,
    ClusteringEngine,
    DetectedFace,
    FaceEngine,
    SuggestionEngine,
    encode_face_thumbnail_jpeg,
    load_image_bgr_with_exif,
    load_image_for_detection,
    make_face_thumbnail_key,
    match_existing_regions_to_faces,
    match_ignored_regions_to_faces,
)
from metadata_writer import (
    BatchWriteResult,
    KeywordCleanupResult,
    PhotoWriteTask,
    UpgradeTagsResult,
    find_exiftool,
    get_exiftool_config_path,
    read_existing_metadata_batch,
    strip_person_keywords_batch,
    upgrade_dual_face_tags_batch,
    write_metadata_batch,
)
from ui_widgets import (
    APP_STYLESHEET,
    AssignPersonDialog,
    FaceGridView,
    FloatingPhotoTaggerWindow,
    FolderFilterPanel,
    FoldersDialog,
    MergePeopleDialog,
    PendingTasksDialog,
    PeopleGridWidget,
    PeopleSidebarWidget,
    PersonDetailWidget,
    PhotoTaggerWidget,
    PhotosBrowserWidget,
    SaveErrorReportDialog,
    SettingsDialog,
    ThumbnailCache,
    UnnamedClustersWidget,
    build_app_stylesheet,
)

APP_VERSION = "1.2"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# Background QThread Workers (Non-blocking UI with Progress & Cancel)
# ----------------------------------------------------------------------


class ScanWorker(QThread):
    """Scans root folders, indexes new/changed photos, detects faces, and clusters."""

    progress = pyqtSignal(int, int, str)  # current, total, message
    provider_ready = pyqtSignal(str)      # "CUDA GPU" or "CPU"
    finished_summary = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(
        self,
        db: FaceDatabase,
        thumb_db: ThumbDatabase,
        face_engine: FaceEngine,
        folders: Sequence[str],
        suggestion_threshold: float,
        cluster_distance: float,
        file_paths: Sequence[str] = (),
        force_rescan: bool = False,
        exclude_patterns: Sequence[str] = (),
        min_det_score: float = 0.50,
        exiftool_path: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.thumb_db = thumb_db
        self.face_engine = face_engine
        self.folders = list(folders)
        self.file_paths = list(file_paths)
        self.force_rescan = force_rescan
        self.exclude_patterns = list(exclude_patterns)
        self.suggestion_threshold = suggestion_threshold
        self.cluster_distance = cluster_distance
        self.min_det_score = float(min_det_score)
        self.exiftool_path = exiftool_path or None
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:
        try:
            self.progress.emit(0, 0, "Checking for deleted photos and discovering files...")
            pruned = 0
            if self.folders:
                pruned = self.db.prune_missing_photos(
                    folder_paths=self.folders, thumb_db=self.thumb_db
                )
            if self.exclude_patterns:
                pruned += self.db.prune_excluded_photos(
                    self.exclude_patterns, thumb_db=self.thumb_db
                )
            existing_index = self.db.get_photo_index_map()

            to_scan: List[tuple[str, int, float]] = []
            seen_paths: set[str] = set()
            skipped = 0
            checked_files = 0

            def _consider_file(raw_path: str) -> None:
                nonlocal skipped, checked_files
                ext = os.path.splitext(raw_path)[1].lower()
                if ext not in SUPPORTED_EXTENSIONS:
                    return
                full_path = os.path.normpath(os.path.abspath(raw_path))
                if full_path in seen_paths or not os.path.isfile(full_path):
                    return
                if self.exclude_patterns and path_matches_exclude(full_path, self.exclude_patterns):
                    return
                seen_paths.add(full_path)
                checked_files += 1
                if checked_files % 2000 == 0:
                    self.progress.emit(
                        0,
                        0,
                        f"Discovering files... {checked_files:,} photos checked ({len(to_scan):,} to scan)",
                    )
                try:
                    st = os.stat(full_path)
                except OSError:
                    return
                prev = existing_index.get(full_path)
                if (
                    not self.force_rescan
                    and prev is not None
                    and prev[1] == st.st_size
                    and abs(prev[2] - st.st_mtime) < 1e-3
                ):
                    skipped += 1
                    return
                to_scan.append((full_path, st.st_size, st.st_mtime))

            for fpath in self.file_paths:
                if self.is_cancelled():
                    break
                _consider_file(fpath)

            for root_dir in self.folders:
                if self.is_cancelled():
                    break
                if not os.path.isdir(root_dir):
                    continue
                for dirpath, dirnames, filenames in os.walk(root_dir):
                    if self.is_cancelled():
                        break
                    if self.exclude_patterns:
                        dirnames[:] = [
                            d
                            for d in dirnames
                            if not path_matches_exclude(
                                os.path.join(dirpath, d), self.exclude_patterns
                            )
                        ]
                    for fname in filenames:
                        _consider_file(os.path.join(dirpath, fname))

            if self.is_cancelled():
                self.finished_summary.emit({"cancelled": True, "scanned": 0, "skipped": skipped, "faces": 0})
                return

            total = len(to_scan)
            if total == 0:
                if pruned > 0:
                    _run_suggestions_sync(self.db, self.suggestion_threshold)
                    _run_clustering_sync(self.db, self.cluster_distance)
                self.progress.emit(1, 1, f"All {skipped} photos are already up to date.")
                self.finished_summary.emit(
                    {"cancelled": False, "scanned": 0, "skipped": skipped, "faces": 0, "pruned": pruned}
                )
                return

            # Load face recognition model
            self.progress.emit(0, total, "Loading InsightFace (buffalo_l) model...")
            self.face_engine.ensure_loaded()
            self.provider_ready.emit(self.face_engine.active_provider)

            # Stream in chunks of 200 photos so progress starts within seconds,
            # RAM stays low on 100k+ libraries, and scans are immediately resumable.
            # A bounded 4-thread prefetch pool decodes upcoming JPEGs in parallel
            # so GPU inference is never starved by single-threaded CPU decoding.
            STREAM_CHUNK = 200
            PREFETCH_AHEAD = 8
            scanned_count = 0
            total_faces_found = 0
            errors = 0
            scan_start_t = time.monotonic()

            with ThreadPoolExecutor(max_workers=4) as decode_pool:
                for chunk_start in range(0, total, STREAM_CHUNK):
                    if self.is_cancelled():
                        break

                    chunk = to_scan[chunk_start : chunk_start + STREAM_CHUNK]
                    self.progress.emit(
                        chunk_start,
                        total,
                        f"Reading metadata ({chunk_start + 1:,}-{min(total, chunk_start + len(chunk)):,} of {total:,})...",
                    )
                    existing_meta = read_existing_metadata_batch(
                        [p for p, _, _ in chunk],
                        exiftool_path=self.exiftool_path,
                        chunk_size=STREAM_CHUNK,
                        cancel_check=self.is_cancelled,
                    )
                    if self.is_cancelled():
                        break

                    # Maintain a small bounded prefetch window of decoded images
                    futures: dict[int, object] = {}
                    for pre_i in range(min(PREFETCH_AHEAD, len(chunk))):
                        futures[pre_i] = decode_pool.submit(
                            load_image_for_detection, chunk[pre_i][0]
                        )

                    chunk_thumbs: List[tuple[str, bytes]] = []
                    for local_idx, (photo_path, file_size, mtime) in enumerate(chunk):
                        if self.is_cancelled():
                            break

                        next_pre = local_idx + PREFETCH_AHEAD
                        if next_pre < len(chunk):
                            futures[next_pre] = decode_pool.submit(
                                load_image_for_detection, chunk[next_pre][0]
                            )

                        global_idx = chunk_start + local_idx + 1
                        elapsed = max(0.1, time.monotonic() - scan_start_t)
                        rate = scanned_count / elapsed
                        rate_str = f" ({rate:.1f}/s)" if scanned_count >= 5 else ""
                        self.progress.emit(
                            global_idx,
                            total,
                            f"Scanning ({global_idx:,}/{total:,}){rate_str}: {os.path.basename(photo_path)}",
                        )
                        try:
                            fut = futures.pop(local_idx)
                            img_bgr, width, height, scale_x, scale_y = fut.result()
                            detected_raw = self.face_engine.detect_faces(
                                img_bgr, min_det_score=self.min_det_score
                            )

                            # Rescale bboxes back to full-resolution coordinates for MWG matching & DB storage
                            detected_full: List[DetectedFace] = []
                            for det in detected_raw:
                                x1, y1, x2, y2 = det.bbox
                                detected_full.append(
                                    DetectedFace(
                                        bbox=(
                                            x1 * scale_x,
                                            y1 * scale_y,
                                            x2 * scale_x,
                                            y2 * scale_y,
                                        ),
                                        det_score=det.det_score,
                                        embedding=det.embedding,
                                    )
                                )

                            meta = existing_meta.get(photo_path)
                            matched_names = {}
                            ignored_indices: set[int] = set()
                            meta_ignore_untagged = False
                            existing_kw: List[str] = []
                            existing_ppl: List[str] = []
                            if meta is not None:
                                existing_kw = meta.keywords
                                existing_ppl = meta.people
                                meta_ignore_untagged = bool(meta.ignore_untagged)
                                if meta.regions and detected_full:
                                    matched_names = match_existing_regions_to_faces(
                                        detected_full, meta.regions, width, height
                                    )
                                if meta.ignored_regions and detected_full:
                                    ignored_indices = match_ignored_regions_to_faces(
                                        detected_full, meta.ignored_regions, width, height
                                    )

                            faces_payload = []
                            for f_idx, (det_raw, det_full) in enumerate(
                                zip(detected_raw, detected_full)
                            ):
                                thumb_key = make_face_thumbnail_key(photo_path, f_idx)
                                jpeg_bytes = encode_face_thumbnail_jpeg(img_bgr, det_raw.bbox)
                                if jpeg_bytes:
                                    chunk_thumbs.append((thumb_key, jpeg_bytes))
                                pname = matched_names.get(f_idx)
                                is_ignored = (not pname) and (
                                    meta_ignore_untagged or (f_idx in ignored_indices)
                                )
                                faces_payload.append(
                                    {
                                        "bbox": det_full.bbox,
                                        "det_score": det_full.det_score,
                                        "thumbnail_path": thumb_key,
                                        "embedding": det_full.embedding,
                                        "person_name": pname,
                                        "ignored": is_ignored,
                                    }
                                )

                            scanned_photo_id = self.db.upsert_photo_with_faces(
                                path=photo_path,
                                file_size=file_size,
                                mtime=mtime,
                                width=width,
                                height=height,
                                existing_keywords=existing_kw,
                                existing_people=existing_ppl,
                                faces_data=faces_payload,
                                dirty=False,
                            )
                            # If the file already carries up-to-date (normalized) ignore
                            # markers, remember that so "Write Existing Ignored Faces"
                            # doesn't rewrite it. Legacy pixel-coordinate markers are left
                            # unrecorded so they get upgraded on the next write.
                            if meta is not None and (
                                meta.ignored_regions or meta.ignore_untagged
                            ):
                                legacy_px = any(
                                    max(b) > 1.0001 for b in meta.ignored_regions
                                )
                                if not legacy_px:
                                    self.db.record_ignored_signatures([scanned_photo_id])
                            scanned_count += 1
                            total_faces_found += len(faces_payload)

                            if len(chunk_thumbs) >= 60:
                                self.thumb_db.put_many(chunk_thumbs)
                                chunk_thumbs.clear()
                        except Exception as exc:
                            errors += 1
                            logger.warning("Failed to scan %s: %s", photo_path, exc)

                    if chunk_thumbs:
                        self.thumb_db.put_many(chunk_thumbs)
                        chunk_thumbs.clear()

            # Refresh suggestions & unnamed clusters after indexing
            if not self.is_cancelled() and scanned_count > 0:
                self.progress.emit(total, total, "Updating face suggestions and clusters...")
                _run_suggestions_sync(self.db, self.suggestion_threshold)
                _run_clustering_sync(self.db, self.cluster_distance)

            self.finished_summary.emit(
                {
                    "cancelled": self.is_cancelled(),
                    "scanned": scanned_count,
                    "skipped": skipped,
                    "faces": total_faces_found,
                    "pruned": pruned,
                    "errors": errors,
                }
            )
        except Exception as exc:
            logger.exception("ScanWorker failed")
            self.failed.emit(str(exc))


class RecalculateWorker(QThread):
    """Recalculates adaptive face suggestions (and optionally clusters) in the background."""

    finished_ok = pyqtSignal(int)  # number of suggestions
    failed = pyqtSignal(str)

    def __init__(
        self,
        db: FaceDatabase,
        threshold: float,
        also_cluster: bool = False,
        cluster_distance: float = 0.45,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.threshold = threshold
        self.also_cluster = also_cluster
        self.cluster_distance = cluster_distance

    def run(self) -> None:
        try:
            count = _run_suggestions_sync(self.db, self.threshold)
            if self.also_cluster:
                _run_clustering_sync(self.db, self.cluster_distance)
            self.finished_ok.emit(count)
        except Exception as exc:
            logger.exception("RecalculateWorker failed")
            self.failed.emit(str(exc))


class MetadataWriteWorker(QThread):
    """Writes dirty photo tags via ExifTool in batches of ~150 with timestamp preservation."""

    progress = pyqtSignal(int, int, str)
    finished_result = pyqtSignal(object)  # BatchWriteResult
    failed = pyqtSignal(str)

    def __init__(
        self,
        db: FaceDatabase,
        exiftool_path: Optional[str] = None,
        chunk_size: int = 150,
        photos_to_write: Optional[Sequence] = None,
        write_mwg_regions: bool = True,
        write_mp_regions: bool = True,
        write_keywords: bool = True,
        write_ignored_metadata: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.exiftool_path = exiftool_path
        self.chunk_size = chunk_size
        self.photos_to_write = list(photos_to_write) if photos_to_write is not None else None
        self.write_mwg_regions = bool(write_mwg_regions)
        self.write_mp_regions = bool(write_mp_regions)
        self.write_keywords = bool(write_keywords)
        self.write_ignored_metadata = bool(write_ignored_metadata)
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            dirty_photos = (
                self.photos_to_write
                if self.photos_to_write is not None
                else self.db.get_dirty_photos()
            )
            tasks: List[PhotoWriteTask] = []
            for photo in dirty_photos:
                all_faces = self.db.get_faces_for_photo(photo.id)
                confirmed = [
                    f for f in all_faces if f.status == "confirmed" and f.person_name
                ]
                ignored = [f for f in all_faces if f.status == "ignored"]
                has_untagged = any(
                    f.status in ("unassigned", "suggested") for f in all_faces
                )
                tasks.append(
                    PhotoWriteTask(
                        photo=photo,
                        confirmed_faces=confirmed,
                        ignored_faces=ignored,
                        ignore_untagged=bool(ignored) and not has_untagged,
                    )
                )

            result: BatchWriteResult = write_metadata_batch(
                tasks,
                exiftool_path=self.exiftool_path,
                chunk_size=self.chunk_size,
                progress_cb=lambda cur, tot, msg: self.progress.emit(cur, tot, msg),
                cancel_check=self._cancel_event.is_set,
                write_mwg_regions=self.write_mwg_regions,
                write_mp_regions=self.write_mp_regions,
                write_keywords=self.write_keywords,
                write_ignored_metadata=self.write_ignored_metadata,
            )

            if result.succeeded:
                self.db.mark_photos_clean(result.succeeded)
                if self.write_ignored_metadata and get_exiftool_config_path():
                    self.db.record_ignored_signatures([u[0] for u in result.succeeded])

            self.finished_result.emit(result)
        except Exception as exc:
            logger.exception("MetadataWriteWorker failed")
            self.failed.emit(str(exc))


class KeywordCleanupWorker(QThread):
    """Strips person names from XMP-dc:Subject & IPTC:Keywords across library photos."""

    progress = pyqtSignal(int, int, str)
    finished_result = pyqtSignal(object)  # KeywordCleanupResult
    failed = pyqtSignal(str)

    def __init__(
        self,
        db: FaceDatabase,
        exiftool_path: Optional[str] = None,
        chunk_size: int = 150,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.exiftool_path = exiftool_path
        self.chunk_size = chunk_size
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            entries = self.db.get_all_photos_for_keyword_cleanup()
            result = strip_person_keywords_batch(
                entries,
                exiftool_path=self.exiftool_path,
                chunk_size=self.chunk_size,
                progress_cb=lambda cur, tot, msg: self.progress.emit(cur, tot, msg),
                cancel_check=self._cancel_event.is_set,
            )
            if result.cleaned:
                self.db.update_photos_after_keyword_cleanup(result.cleaned)
            self.finished_result.emit(result)
        except Exception as exc:
            logger.exception("KeywordCleanupWorker failed")
            self.failed.emit(str(exc))


class TagUpgradeWorker(QThread):
    """Upgrades single-format (Picasa-only or WLPG-only) tagged photos to both formats."""

    progress = pyqtSignal(int, int, str)
    finished_result = pyqtSignal(object)  # UpgradeTagsResult
    failed = pyqtSignal(str)

    def __init__(
        self,
        db: FaceDatabase,
        exiftool_path: Optional[str] = None,
        chunk_size: int = 150,
        write_mwg_regions: bool = True,
        write_mp_regions: bool = True,
        write_keywords: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.exiftool_path = exiftool_path
        self.chunk_size = chunk_size
        self.write_mwg_regions = bool(write_mwg_regions)
        self.write_mp_regions = bool(write_mp_regions)
        self.write_keywords = bool(write_keywords)
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            photos = self.db.get_confirmed_photos_for_upgrade()
            tasks: List[PhotoWriteTask] = []
            for photo in photos:
                confirmed = self.db.get_confirmed_faces_for_photo(photo.id)
                if confirmed:
                    tasks.append(PhotoWriteTask(photo=photo, confirmed_faces=confirmed))
            result = upgrade_dual_face_tags_batch(
                tasks,
                exiftool_path=self.exiftool_path,
                chunk_size=self.chunk_size,
                progress_cb=lambda cur, tot, msg: self.progress.emit(cur, tot, msg),
                cancel_check=self._cancel_event.is_set,
                write_mwg_regions=self.write_mwg_regions,
                write_mp_regions=self.write_mp_regions,
                write_keywords=self.write_keywords,
            )
            if result.upgraded:
                self.db.mark_photos_clean(result.upgraded)
            self.finished_result.emit(result)
        except Exception as exc:
            logger.exception("TagUpgradeWorker failed")
            self.failed.emit(str(exc))


class ExifToolInstallWorker(QThread):
    """Installs ExifTool via winget on Windows without freezing the UI."""

    finished_install = pyqtSignal(bool, str)  # success, message

    def run(self) -> None:
        try:
            kwargs: dict = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            proc = subprocess.run(
                [
                    "winget",
                    "install",
                    "--id",
                    "OliverBetz.ExifTool",
                    "-e",
                    "--accept-source-agreements",
                    "--accept-package-agreements",
                ],
                **kwargs,
            )
            exe = find_exiftool()
            if exe:
                self.finished_install.emit(True, f"ExifTool installed successfully ({exe}).")
            elif proc.returncode == 0:
                self.finished_install.emit(
                    True,
                    "ExifTool installation finished. If it is not detected yet, restart the app.",
                )
            else:
                detail = (proc.stderr or proc.stdout or "").strip()
                self.finished_install.emit(
                    False,
                    f"winget exited with code {proc.returncode}.\n\n{detail[:600]}",
                )
        except Exception as exc:
            self.finished_install.emit(False, str(exc))


def _run_suggestions_sync(db: FaceDatabase, threshold: float) -> int:
    confirmed_by_person = db.get_confirmed_embeddings_by_person()
    cand_ids, cand_mat = db.get_candidate_unassigned_embeddings()
    rejections = db.get_all_rejections()

    engine = SuggestionEngine()
    suggestions = engine.compute_suggestions(
        candidate_face_ids=cand_ids,
        candidate_embeddings=cand_mat,
        confirmed_by_person=confirmed_by_person,
        rejections=rejections,
        threshold=threshold,
    )
    db.apply_suggestions(suggestions)
    return len(suggestions)


def _split_conflicting_suggested_clusters(
    cluster_map: Dict[int, int],
    suggested_map: Dict[int, int],
) -> Dict[int, int]:
    """
    Prevent a single unnamed cluster from mixing faces that are confidently
    suggested as different known people (e.g. Kara 66% inside a Lisa 94% cluster).

    If a cluster contains faces with >=2 distinct above-threshold suggested people,
    the dominant suggested person (plus any unmatched faces) keeps the original
    cluster ID, and each other suggested person is split into their own cluster ID.
    """
    if not cluster_map or not suggested_map:
        return cluster_map

    by_cid: Dict[int, List[int]] = {}
    max_cid = 0
    for fid, cid in cluster_map.items():
        if cid >= 0:
            by_cid.setdefault(cid, []).append(fid)
            if cid > max_cid:
                max_cid = cid

    next_cid = max_cid + 1
    out = dict(cluster_map)
    for cid, fids in by_cid.items():
        if len(fids) < 2:
            continue
        pid_counts: Dict[int, int] = {}
        for fid in fids:
            pid = suggested_map.get(fid)
            if pid is not None:
                pid_counts[pid] = pid_counts.get(pid, 0) + 1
        if len(pid_counts) <= 1:
            continue

        # Dominant person keeps the original cluster_id; each minority person gets a new cluster_id
        dominant_pid = max(pid_counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        split_cids: Dict[int, int] = {}
        for pid in sorted(pid_counts.keys()):
            if pid != dominant_pid:
                split_cids[pid] = next_cid
                next_cid += 1

        for fid in fids:
            pid = suggested_map.get(fid)
            if pid is not None and pid in split_cids:
                out[fid] = split_cids[pid]

    return out


def _run_clustering_sync(db: FaceDatabase, distance_threshold: float) -> int:
    cand_ids, cand_mat = db.get_candidate_unassigned_embeddings()
    engine = ClusteringEngine()
    cluster_map = engine.cluster_faces(
        face_ids=cand_ids,
        embeddings=cand_mat,
        distance_threshold=distance_threshold,
    )
    suggested_map = db.get_suggested_person_map()
    cluster_map = _split_conflicting_suggested_clusters(cluster_map, suggested_map)
    db.apply_clusters(cluster_map)
    return len(set(cluster_map.values())) if cluster_map else 0


# ----------------------------------------------------------------------
# Main Application Window
# ----------------------------------------------------------------------


class MainWindow(QMainWindow):
    def __init__(self, data_dir: Path) -> None:
        super().__init__()
        self.setWindowTitle(f"AI Face Tagger v{APP_VERSION} — Picasa-Style People Manager")
        self.resize(1340, 840)
        self.setAcceptDrops(True)

        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)

        self.db = FaceDatabase(data_dir / "faces.db")
        self.thumb_db = ThumbDatabase(data_dir / "thumbs.db")
        self.face_engine = FaceEngine(model_name="buffalo_l")
        self.thumb_cache = ThumbnailCache(max_items=1600, thumb_db=self.thumb_db)

        self._active_worker: Optional[QThread] = None
        self._recalc_worker: Optional[RecalculateWorker] = None
        self._recalc_pending = False
        self._recalc_pending_cluster = False
        self._current_view: str = "clusters"  # "clusters", "person", "unassigned", "ignored"
        self._selected_person_id: Optional[int] = None

        # Persisted settings
        self.confidence_threshold = float(self.db.get_setting("confidence_threshold", "0.55"))
        self.cluster_distance = float(self.db.get_setting("cluster_distance", "0.45"))
        self.min_det_score = float(self.db.get_setting("min_det_score", "0.50"))
        self.people_sort_mode = self.db.get_setting("people_sort_mode", "suggested_desc")
        self.cluster_sort_mode = self.db.get_setting("cluster_sort_mode", "guess_desc")
        self.unnamed_thumb_size = int(self.db.get_setting("unnamed_thumb_size", "110"))
        self.exclude_patterns_raw = self.db.get_setting(
            "exclude_patterns", DEFAULT_EXCLUDE_PATTERNS
        )
        self.write_keywords = self.db.get_setting("write_keywords", "1") == "1"
        self.write_mwg_regions = self.db.get_setting("write_mwg_regions", "1") == "1"
        self.write_mp_regions = self.db.get_setting("write_mp_regions", "1") == "1"
        self.write_ignored_metadata = self.db.get_setting("write_ignored_metadata", "1") == "1"
        self.exiftool_batch_size = int(self.db.get_setting("exiftool_batch_size", "150"))
        self.custom_exiftool_path = self.db.get_setting("exiftool_path", "")
        self.auto_advance_face = self.db.get_setting("auto_advance_face", "1") == "1"
        self.show_boxes_default = self.db.get_setting("show_boxes_default", "1") == "1"
        self._tagger_popped_out = self.db.get_setting("tagger_popped_out", "0") == "1"
        self._tagger_docked_open: bool = False
        self._tagger_window: Optional[FloatingPhotoTaggerWindow] = None
        self._all_unassigned_faces: List = []
        self._all_ignored_faces: List = []

        self._threshold_debounce = QTimer(self)
        self._threshold_debounce.setSingleShot(True)
        self._threshold_debounce.setInterval(250)
        self._threshold_debounce.timeout.connect(self._trigger_recalculate)

        self._thumb_debounce = QTimer(self)
        self._thumb_debounce.setSingleShot(True)
        self._thumb_debounce.setInterval(90)
        self._thumb_debounce.timeout.connect(
            lambda: self._apply_global_thumb_size(self.unnamed_thumb_size, rebuild_clusters=False)
        )

        self._build_ui()
        self._refresh_all_views()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        # Top Toolbar
        toolbar = QToolBar("Main Toolbar")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.btn_folders = QPushButton("Folders...")
        self.btn_folders.clicked.connect(self._open_folders_dialog)
        toolbar.addWidget(self.btn_folders)

        self.btn_scan = QPushButton("Scan Library")
        self.btn_scan.setProperty("accent", "primary")
        self.btn_scan.clicked.connect(self._start_scan)
        toolbar.addWidget(self.btn_scan)

        self.btn_quick_scan = QPushButton("Quick Scan ▾")
        quick_menu = QMenu(self)
        act_quick_files = QAction("Quick Scan Photo Files...", self)
        act_quick_files.triggered.connect(self._quick_scan_files)
        act_quick_folder = QAction("Quick Scan Folder (One-Time)...", self)
        act_quick_folder.triggered.connect(self._quick_scan_folder)
        quick_menu.addAction(act_quick_files)
        quick_menu.addAction(act_quick_folder)
        self.btn_quick_scan.setMenu(quick_menu)
        self.btn_quick_scan.setToolTip(
            "Quickly detect & tag specific photos or a temporary folder (or drag & drop onto window)"
        )
        toolbar.addWidget(self.btn_quick_scan)

        self.btn_recalc = QPushButton("Refresh Suggestions")
        self.btn_recalc.clicked.connect(lambda: self._trigger_recalculate(also_cluster=True))
        toolbar.addWidget(self.btn_recalc)

        toolbar.addSeparator()

        toolbar.addWidget(QLabel("  Thumb Size: "))
        self.global_thumb_slider = QSlider(Qt.Orientation.Horizontal)
        self.global_thumb_slider.setRange(72, 260)
        self.global_thumb_slider.setValue(self.unnamed_thumb_size)
        self.global_thumb_slider.setFixedWidth(120)
        self.global_thumb_slider.setToolTip("Adjust thumbnail size across all views")
        self.global_thumb_slider.valueChanged.connect(self._on_global_thumb_slider_moved)
        self.global_thumb_slider.sliderReleased.connect(self._on_global_thumb_slider_released)
        toolbar.addWidget(self.global_thumb_slider)

        self.global_thumb_label = QLabel(f" {self.unnamed_thumb_size}px ")
        self.global_thumb_label.setFixedWidth(50)
        self.global_thumb_label.setStyleSheet("font-weight: 600; color: #7FB0FF;")
        toolbar.addWidget(self.global_thumb_label)

        spacer = QWidget()
        spacer.setSizePolicy(
            spacer.sizePolicy().Policy.Expanding, spacer.sizePolicy().Policy.Preferred
        )
        toolbar.addWidget(spacer)

        self.btn_settings = QPushButton("Settings...")
        self.btn_settings.setToolTip("Configure metadata export, AI thresholds, and workflow options")
        self.btn_settings.clicked.connect(self._open_settings_dialog)
        toolbar.addWidget(self.btn_settings)

        self.btn_view_pending = QPushButton("View Pending...")
        self.btn_view_pending.setToolTip(
            "Inspect all photos queued for metadata write and clear individual or all pending tasks"
        )
        self.btn_view_pending.setEnabled(False)
        self.btn_view_pending.clicked.connect(self._open_pending_tasks_dialog)
        toolbar.addWidget(self.btn_view_pending)

        self.btn_save_tags = QPushButton("Save Pending Tags to Photos (0)")
        self.btn_save_tags.setProperty("accent", "warning")
        self.btn_save_tags.setEnabled(False)
        self.btn_save_tags.clicked.connect(self._start_metadata_write)
        toolbar.addWidget(self.btn_save_tags)

        # Central Splitter: Left Sidebar + Right Stacked Workspace
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.sidebar = PeopleSidebarWidget(self.thumb_cache)
        self.sidebar.set_active_nav("clusters")
        self.sidebar.set_sort_mode(self.people_sort_mode)
        self.sidebar.view_all_photos.connect(self._show_all_photos)
        self.sidebar.view_all_people.connect(self._show_all_people)
        self.sidebar.view_unnamed_clusters.connect(self._show_unnamed_clusters)
        self.sidebar.view_all_unassigned.connect(self._show_all_unassigned)
        self.sidebar.view_ignored_faces.connect(self._show_ignored_faces)
        self.sidebar.person_selected.connect(self._show_person)
        self.sidebar.person_rename_requested.connect(self._rename_person)
        self.sidebar.person_merge_requested.connect(self._merge_person)
        self.sidebar.person_delete_requested.connect(self._delete_person)
        self.sidebar.search_changed.connect(self._refresh_sidebar)
        self.sidebar.sort_changed.connect(self._on_people_sort_changed)
        splitter.addWidget(self.sidebar)

        self.stack = QStackedWidget()

        # Page 0: Unnamed Clusters
        self.clusters_view = UnnamedClustersWidget(self.thumb_cache)
        self.clusters_view.set_attach_guesses_cb(self._attach_best_guesses)
        self.clusters_view.dist_slider.setValue(int(round(self.cluster_distance * 100)))
        self.clusters_view.set_thumb_size(self.unnamed_thumb_size, rebuild=False)
        self.clusters_view.set_sort_mode(self.cluster_sort_mode)
        self.clusters_view.recluster_requested.connect(self._on_recluster_requested)
        self.clusters_view.tag_cluster_requested.connect(self._on_tag_faces_by_name)
        self.clusters_view.ignore_cluster_requested.connect(self._on_ignore_faces)
        self.clusters_view.preview_face_requested.connect(self._open_photo_preview)
        self.clusters_view.preview_cluster_face_requested.connect(self._open_cluster_photo_preview)
        self.clusters_view.assign_single_requested.connect(self._prompt_assign_faces)
        self.clusters_view.confirm_inspected_faces_requested.connect(
            self._on_confirm_inspected_cluster_faces
        )
        self.clusters_view.remove_from_cluster_requested.connect(
            self._on_remove_faces_from_cluster
        )
        self.clusters_view.inspect_back_requested.connect(self._on_inspect_back)
        self.clusters_view.sort_mode_changed.connect(self._on_cluster_sort_changed)
        self.clusters_view.inspect_grid.face_assign_requested.connect(self._prompt_assign_faces)
        self.clusters_view.inspect_grid.face_ignore_requested.connect(self._on_ignore_faces)
        self.stack.addWidget(self.clusters_view)

        # Page 1: Person Detail View
        self.person_view = PersonDetailWidget(self.thumb_cache)
        self.person_view.set_confirmed_sort_cb(self._sort_confirmed_faces)
        self.person_view.set_suggested_sort_cb(self._sort_suggested_faces)
        self.person_view.set_thumb_size(self.unnamed_thumb_size)
        self.person_view.rename_clicked.connect(self._rename_person)
        self.person_view.merge_clicked.connect(self._merge_person)
        self.person_view.delete_clicked.connect(self._delete_person)
        self.person_view.save_person_tags_clicked.connect(self._save_person_tags)
        self.person_view.confirm_all_above_threshold.connect(self._confirm_all_suggestions)

        # Wire confirmed grid signals
        cg = self.person_view.confirmed_grid
        cg.face_preview_requested.connect(self._open_photo_preview)
        cg.face_assign_requested.connect(self._prompt_assign_faces)
        cg.face_unassign_requested.connect(self._on_unassign_faces)
        cg.face_ignore_requested.connect(self._on_ignore_faces)
        cg.face_set_avatar_requested.connect(self._on_set_person_avatar)
        cg.face_training_excluded_requested.connect(self._on_set_training_excluded)

        # Wire suggestions grid signals
        sg = self.person_view.suggestions_grid
        sg.face_preview_requested.connect(self._open_photo_preview)
        sg.face_confirm_requested.connect(self._on_confirm_suggested_faces)
        sg.face_reject_requested.connect(self._on_reject_suggested_faces)
        sg.face_assign_requested.connect(self._prompt_assign_faces)
        sg.face_ignore_requested.connect(self._on_ignore_faces)
        self.stack.addWidget(self.person_view)

        # Page 2: All Unassigned Faces (with Folder Filter)
        unassigned_page = QWidget()
        ul = QVBoxLayout(unassigned_page)
        ul.setContentsMargins(16, 14, 16, 10)
        u_bar = QHBoxLayout()
        u_title = QLabel("All Unassigned Faces")
        u_title.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF;")
        u_bar.addWidget(u_title)
        self.unassigned_count_lbl = QLabel("")
        self.unassigned_count_lbl.setStyleSheet("color: #9CA6BC; margin-left: 8px;")
        u_bar.addWidget(self.unassigned_count_lbl)
        u_bar.addStretch(1)
        btn_u_folders = QPushButton("Folders")
        btn_u_folders.setCheckable(True)
        btn_u_folders.setChecked(True)
        btn_u_folders.setToolTip("Show or hide the folder filter sidebar")
        u_bar.addWidget(btn_u_folders)

        self.unassigned_sort_combo = QComboBox()
        self.unassigned_sort_combo.addItem("Sort: Highest Similarity %", "sim_desc")
        self.unassigned_sort_combo.addItem("Sort: Lowest Similarity %", "sim_asc")
        self.unassigned_sort_combo.addItem("Sort: Date (Newest First)", "date_desc")
        self.unassigned_sort_combo.addItem("Sort: Date (Oldest First)", "date_asc")
        self.unassigned_sort_combo.addItem("Sort: Path (A–Z)", "path_az")
        self.unassigned_sort_combo.addItem("Sort: Filename (A–Z)", "filename_az")
        self.unassigned_sort_combo.setToolTip("Choose how unassigned faces are ordered")
        self.unassigned_sort_combo.currentIndexChanged.connect(self._apply_unassigned_folder_filter)
        u_bar.addWidget(self.unassigned_sort_combo)

        btn_u_assign = QPushButton("Assign Selected to Person...")
        btn_u_assign.setProperty("accent", "primary")
        btn_u_assign.clicked.connect(
            lambda: self._prompt_assign_faces(self.unassigned_grid.selected_face_ids())
        )
        btn_u_ignore = QPushButton("Ignore Selected")
        btn_u_ignore.clicked.connect(
            lambda: self._on_ignore_faces(self.unassigned_grid.selected_face_ids())
        )
        u_bar.addWidget(btn_u_assign)
        u_bar.addWidget(btn_u_ignore)
        ul.addLayout(u_bar)

        u_split = QSplitter(Qt.Orientation.Horizontal)
        self.unassigned_folder_filter = FolderFilterPanel()
        self.unassigned_folder_filter.filter_changed.connect(self._apply_unassigned_folder_filter)
        btn_u_folders.toggled.connect(self.unassigned_folder_filter.setVisible)
        u_split.addWidget(self.unassigned_folder_filter)

        self.unassigned_grid = FaceGridView(self.thumb_cache)
        self.unassigned_grid.set_thumb_size(self.unnamed_thumb_size)
        self.unassigned_grid.face_preview_requested.connect(self._open_photo_preview)
        self.unassigned_grid.face_assign_requested.connect(self._prompt_assign_faces)
        self.unassigned_grid.face_ignore_requested.connect(self._on_ignore_faces)
        u_split.addWidget(self.unassigned_grid)
        u_split.setStretchFactor(0, 0)
        u_split.setStretchFactor(1, 1)
        u_split.setSizes([230, 840])
        ul.addWidget(u_split, 1)
        self.stack.addWidget(unassigned_page)

        # Page 3: Ignored Faces (with Folder Filter)
        ignored_page = QWidget()
        il = QVBoxLayout(ignored_page)
        il.setContentsMargins(16, 14, 16, 10)
        i_bar = QHBoxLayout()
        i_title = QLabel("Ignored Faces")
        i_title.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF;")
        i_bar.addWidget(i_title)
        self.ignored_count_lbl = QLabel("")
        self.ignored_count_lbl.setStyleSheet("color: #9CA6BC; margin-left: 8px;")
        i_bar.addWidget(self.ignored_count_lbl)
        i_bar.addStretch(1)
        btn_i_folders = QPushButton("Folders")
        btn_i_folders.setCheckable(True)
        btn_i_folders.setChecked(True)
        btn_i_folders.setToolTip("Show or hide the folder filter sidebar")
        i_bar.addWidget(btn_i_folders)
        btn_i_restore = QPushButton("Restore Selected to Unassigned")
        btn_i_restore.setProperty("accent", "primary")
        btn_i_restore.clicked.connect(
            lambda: self._on_restore_ignored(self.ignored_grid.selected_face_ids())
        )
        i_bar.addWidget(btn_i_restore)
        il.addLayout(i_bar)

        i_split = QSplitter(Qt.Orientation.Horizontal)
        self.ignored_folder_filter = FolderFilterPanel()
        self.ignored_folder_filter.filter_changed.connect(self._apply_ignored_folder_filter)
        btn_i_folders.toggled.connect(self.ignored_folder_filter.setVisible)
        i_split.addWidget(self.ignored_folder_filter)

        self.ignored_grid = FaceGridView(self.thumb_cache, ignored_mode=True)
        self.ignored_grid.set_thumb_size(self.unnamed_thumb_size)
        self.ignored_grid.face_preview_requested.connect(self._open_photo_preview)
        self.ignored_grid.face_assign_requested.connect(self._prompt_assign_faces)
        self.ignored_grid.face_restore_requested.connect(self._on_restore_ignored)
        i_split.addWidget(self.ignored_grid)
        i_split.setStretchFactor(0, 0)
        i_split.setStretchFactor(1, 1)
        i_split.setSizes([230, 840])
        il.addWidget(i_split, 1)
        self.stack.addWidget(ignored_page)

        # Page 4: All Photos (Browse by Image + Folder Tree)
        self.photos_view = PhotosBrowserWidget()
        self.photos_view.set_thumb_size(self.unnamed_thumb_size)
        self.photos_view.photo_open_requested.connect(self._open_photo_browser_dialog)
        self.photos_view.filter_changed.connect(self._refresh_photos_grid_only)
        self.photos_view.save_selected_photos_requested.connect(self._save_selected_photos)
        self.photos_view.save_folder_tags_requested.connect(self._save_folder_tags)
        self.photos_view.remove_folder_requested.connect(self._remove_folder_from_library)
        self.photos_view.exclude_folder_requested.connect(self._exclude_folder_from_library)
        self.stack.addWidget(self.photos_view)

        # Page 5: Docked Photo Tagger (can pop out into a reusable non-modal window)
        self._tagger_dock_page = QWidget()
        self._tagger_dock_layout = QVBoxLayout(self._tagger_dock_page)
        self._tagger_dock_layout.setContentsMargins(0, 0, 0, 0)
        self._tagger_dock_layout.setSpacing(0)

        self.photo_tagger = PhotoTaggerWidget(
            get_faces_cb=self._get_photo_faces_with_best_guesses,
            get_people_names_cb=lambda: [p.name for p in self.db.get_people_summary()],
            add_manual_face_cb=self._create_manual_face,
            get_ranked_candidates_cb=self._get_ranked_candidates_for_face,
            thumb_cache=self.thumb_cache,
            auto_advance_face=self.auto_advance_face,
            show_boxes_default=self.show_boxes_default,
            parent=self._tagger_dock_page,
        )
        self.photo_tagger.assign_face_requested.connect(
            lambda fid, pname: self._on_tag_faces_by_name([fid], pname)
        )
        self.photo_tagger.confirm_all_suggested_requested.connect(
            self._on_confirm_photo_suggestions
        )
        self.photo_tagger.ignore_all_remaining_requested.connect(
            self._on_ignore_faces
        )
        self.photo_tagger.unassign_face_requested.connect(
            lambda fid: self._on_unassign_faces([fid])
        )
        self.photo_tagger.ignore_face_requested.connect(
            lambda fid: self._on_ignore_faces([fid])
        )
        self.photo_tagger.delete_face_requested.connect(self._on_delete_face)
        self.photo_tagger.training_excluded_changed.connect(
            lambda fid, excl: self._on_set_training_excluded([fid], excl)
        )
        self.photo_tagger.save_photo_requested.connect(
            lambda pid: self._save_selected_photos([pid])
        )
        self.photo_tagger.close_requested.connect(self._on_tagger_close_requested)
        self.photo_tagger.popout_toggled.connect(self._toggle_tagger_popout)
        self.photo_tagger.title_changed.connect(self._on_tagger_title_changed)
        self.photo_tagger.set_docked_mode(True)
        self._tagger_dock_layout.addWidget(self.photo_tagger)
        self.stack.addWidget(self._tagger_dock_page)

        # Page 6: All People Grid View (with Sorting & Search)
        self.people_grid_view = PeopleGridWidget(self.thumb_cache)
        self.people_grid_view.set_thumb_size(self.unnamed_thumb_size)
        self.people_grid_view.person_selected.connect(self._show_person)
        self.people_grid_view.person_rename_requested.connect(self._rename_person)
        self.people_grid_view.person_merge_requested.connect(self._merge_person)
        self.people_grid_view.person_delete_requested.connect(self._delete_person)
        self.stack.addWidget(self.people_grid_view)

        splitter.addWidget(self.stack)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([275, 1065])
        self.setCentralWidget(splitter)

        # Status Bar
        sb = self.statusBar()
        self.status_msg = QLabel("Ready")
        sb.addWidget(self.status_msg, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(220)
        self.progress_bar.setVisible(False)
        sb.addPermanentWidget(self.progress_bar)

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setProperty("accent", "danger")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel_active_worker)
        sb.addPermanentWidget(self.btn_cancel)

        exif_ok = (
            "ExifTool: Ready"
            if find_exiftool(self.custom_exiftool_path or None)
            else "ExifTool: Missing"
        )
        self.provider_label = QLabel(f"  {exif_ok}  ")
        self.provider_label.setStyleSheet("color: #9CA6BC;")
        sb.addPermanentWidget(self.provider_label)

        self.stats_label = QLabel("")
        self.stats_label.setStyleSheet("color: #B4BED4; padding-right: 8px;")
        sb.addPermanentWidget(self.stats_label)

    # ------------------------------------------------------------------
    # Refresh & Navigation
    # ------------------------------------------------------------------

    def _refresh_all_views(self) -> None:
        stats = self.db.get_library_stats()
        self._refresh_sidebar(stats=stats)
        self._refresh_status_stats(stats=stats)

        # Keep docked Photo Tagger open while tagging faces inside it
        if self._tagger_docked_open and not self._tagger_popped_out:
            self.stack.setCurrentIndex(5)
            return

        if self._current_view == "person" and self._selected_person_id is not None:
            person = self.db.get_person_by_id(self._selected_person_id)
            if person is not None:
                conf = self.db.get_confirmed_faces_for_person(person.id)
                sugg = self.db.get_suggested_faces_for_person(person.id)
                p_dirty = self.db.get_dirty_count_for_person(person.id)
                self.person_view.load_person(
                    person, conf, sugg, self.confidence_threshold, dirty_count=p_dirty
                )
                self.stack.setCurrentIndex(1)
                return
            self._current_view = "clusters"
            self._selected_person_id = None
            self.sidebar.set_active_nav("clusters")

        if self._current_view == "photos":
            self._refresh_photos_view()
            self.stack.setCurrentIndex(4)
        elif self._current_view == "people_grid":
            all_people = self.db.get_people_summary("", sort_by="confirmed_desc")
            self.people_grid_view.set_people(all_people)
            self.stack.setCurrentIndex(6)
        elif self._current_view == "clusters":
            self.clusters_view.set_folder_tree(
                self.db.get_folders(),
                self.db.get_indexed_folder_counts(),
            )
            clusters = self.db.get_unnamed_clusters()
            # Score up to 3 representative faces per cluster (capped at 4,000 total)
            # so startup stays fast even on 100k+ face libraries while giving every
            # visible cluster an accurate Best Guess %.
            rep_faces: List = []
            for _, flist in clusters:
                rep_faces.extend(flist[:3])
                if len(rep_faces) >= 4000:
                    break
            self._attach_best_guesses(rep_faces)
            names = [p.name for p in self.db.get_people_summary()]
            self.clusters_view.set_clusters(clusters, names, preserve_state=True)
            self.stack.setCurrentIndex(0)
        elif self._current_view == "unassigned":
            self.unassigned_folder_filter.set_folder_tree(
                self.db.get_folders(),
                self.db.get_indexed_folder_counts(),
            )
            self._all_unassigned_faces = self.db.get_unassigned_faces(include_suggested=True)
            self._attach_best_guesses(self._all_unassigned_faces[:4000])
            self._apply_unassigned_folder_filter()
            self.stack.setCurrentIndex(2)
        elif self._current_view == "ignored":
            self.ignored_folder_filter.set_folder_tree(
                self.db.get_folders(),
                self.db.get_indexed_folder_counts(),
            )
            self._all_ignored_faces = self.db.get_ignored_faces()
            self._apply_ignored_folder_filter()
            self.stack.setCurrentIndex(3)

    def _apply_unassigned_folder_filter(self) -> None:
        sel = self.unassigned_folder_filter.selected_folder()
        if sel:
            filtered = [
                f for f in self._all_unassigned_faces
                if self.unassigned_folder_filter.matches_path(f.photo_path)
            ]
            self.unassigned_count_lbl.setText(
                f"{len(filtered):,} face(s) in {os.path.basename(sel) or sel}"
            )
        else:
            filtered = list(self._all_unassigned_faces)
            self.unassigned_count_lbl.setText(f"{len(filtered):,} face(s)")

        mode = str(self.unassigned_sort_combo.currentData() or "sim_desc")
        if mode == "sim_desc":
            filtered.sort(
                key=lambda f: (
                    0 if f.suggested_person_name else 1,
                    -float(f.suggestion_score or 0.0),
                    f.id,
                )
            )
        elif mode == "sim_asc":
            filtered.sort(
                key=lambda f: (
                    0 if f.suggested_person_name else 1,
                    float(f.suggestion_score or 0.0),
                    f.id,
                )
            )
        elif mode == "date_desc":
            filtered.sort(key=lambda f: (-self._photo_sort_timestamp(f), -f.id))
        elif mode == "date_asc":
            filtered.sort(key=lambda f: (self._photo_sort_timestamp(f), f.id))
        elif mode == "path_az":
            filtered.sort(key=lambda f: (f.photo_path.lower(), f.id))
        elif mode == "filename_az":
            filtered.sort(
                key=lambda f: (os.path.basename(f.photo_path).lower(), f.photo_path.lower(), f.id)
            )

        self.unassigned_grid.set_faces(filtered)

    def _apply_ignored_folder_filter(self) -> None:
        sel = self.ignored_folder_filter.selected_folder()
        if sel:
            filtered = [
                f for f in self._all_ignored_faces
                if self.ignored_folder_filter.matches_path(f.photo_path)
            ]
            self.ignored_count_lbl.setText(
                f"{len(filtered):,} face(s) in {os.path.basename(sel) or sel}"
            )
        else:
            filtered = self._all_ignored_faces
            self.ignored_count_lbl.setText(f"{len(filtered):,} face(s)")
        self.ignored_grid.set_faces(filtered)

    def _refresh_photos_view(self) -> None:
        self.photos_view.set_folder_tree(
            self.db.get_folders(),
            self.db.get_indexed_folder_counts(),
        )
        self._refresh_photos_grid_only()

    def _refresh_photos_grid_only(self) -> None:
        filter_mode, query, folder_path, include_sub = self.photos_view.current_filter()
        photos = self.db.get_photos_summary(
            filter_mode=filter_mode,
            search_query=query,
            folder_path=folder_path,
            include_subfolders=include_sub,
        )
        self.photos_view.set_photos(photos)

    def _refresh_sidebar(
        self, search_text: Optional[str] = None, stats: Optional[dict] = None
    ) -> None:
        query = self.sidebar.search_input.text() if search_text is None else search_text
        people = self.db.get_people_summary(query, sort_by=self.people_sort_mode)
        if stats is None:
            stats = self.db.get_library_stats()
        self.sidebar.update_counts(
            stats["clusters"],
            stats["unassigned"],
            stats["ignored"],
            stats["photos"],
            people_count=stats["people"],
            confirmed_count=stats["confirmed"],
        )
        self.sidebar.set_people(people, self._selected_person_id)

    def _on_people_sort_changed(self, sort_mode: str) -> None:
        self.people_sort_mode = sort_mode
        self.db.set_setting("people_sort_mode", sort_mode)
        self._refresh_sidebar()

    def _on_cluster_sort_changed(self, sort_mode: str) -> None:
        self.cluster_sort_mode = sort_mode
        self.db.set_setting("cluster_sort_mode", sort_mode)

    def _apply_global_thumb_size(self, size_px: int, rebuild_clusters: bool = True) -> None:
        self.photos_view.set_thumb_size(size_px)
        self.people_grid_view.set_thumb_size(size_px)
        self.person_view.set_thumb_size(size_px)
        self.unassigned_grid.set_thumb_size(size_px)
        self.ignored_grid.set_thumb_size(size_px)
        if rebuild_clusters:
            self.clusters_view.set_thumb_size(size_px, rebuild=True)

    def _on_global_thumb_slider_moved(self, size_px: int) -> None:
        self.unnamed_thumb_size = size_px
        self.global_thumb_label.setText(f" {size_px}px ")
        self._thumb_debounce.start()
        if not self.global_thumb_slider.isSliderDown():
            self.db.set_setting("unnamed_thumb_size", str(size_px))
            self._apply_global_thumb_size(size_px, rebuild_clusters=True)

    def _on_global_thumb_slider_released(self) -> None:
        self._thumb_debounce.stop()
        size_px = self.global_thumb_slider.value()
        self.unnamed_thumb_size = size_px
        self.db.set_setting("unnamed_thumb_size", str(size_px))
        self._apply_global_thumb_size(size_px, rebuild_clusters=True)

    def _refresh_status_stats(self, stats: Optional[dict] = None) -> None:
        if stats is None:
            stats = self.db.get_library_stats()
        self.stats_label.setText(
            f"Photos: {stats['photos']:,}  |  People: {stats['people']:,}  |  "
            f"Tagged Faces: {stats['confirmed']:,}  |  Suggestions: {stats['suggested']:,}"
        )
        dirty = stats["dirty"]
        self.btn_save_tags.setText(f"Save Pending Tags to Photos ({dirty:,})")
        self.btn_save_tags.setEnabled(dirty > 0 and self._active_worker is None)
        self.btn_view_pending.setEnabled(dirty > 0 and self._active_worker is None)

    def _exit_docked_tagger_if_open(self) -> None:
        if self._tagger_docked_open:
            self._tagger_docked_open = False
            self.photo_tagger.clear_photo()

    def _show_all_photos(self) -> None:
        self._exit_docked_tagger_if_open()
        self._current_view = "photos"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_all_people(self) -> None:
        self._exit_docked_tagger_if_open()
        self._current_view = "people_grid"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_unnamed_clusters(self) -> None:
        self._exit_docked_tagger_if_open()
        self._current_view = "clusters"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_all_unassigned(self) -> None:
        self._exit_docked_tagger_if_open()
        self._current_view = "unassigned"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_ignored_faces(self) -> None:
        self._exit_docked_tagger_if_open()
        self._current_view = "ignored"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_person(self, person_id: int) -> None:
        self._exit_docked_tagger_if_open()
        self._current_view = "person"
        self._selected_person_id = person_id
        self._refresh_all_views()

    # ------------------------------------------------------------------
    # Folders & Scanning
    # ------------------------------------------------------------------

    def _open_folders_dialog(self) -> None:
        current = self.db.get_folders()
        dlg = FoldersDialog(current, exclude_patterns_raw=self.exclude_patterns_raw, parent=self)
        if dlg.exec():
            updated = dlg.get_folders()
            removed_folders = [old for old in current if old not in updated]
            added_folders = [new for new in updated if new not in current]

            new_excl_raw = dlg.get_exclude_patterns_raw()
            excl_changed = new_excl_raw != self.exclude_patterns_raw
            self.exclude_patterns_raw = new_excl_raw
            self.db.set_setting("exclude_patterns", new_excl_raw)
            patterns = parse_exclude_patterns(new_excl_raw)

            removed_photos_total = 0
            if removed_folders:
                for old in removed_folders:
                    removed_photos_total += self.db.remove_folder(
                        old, remove_indexed_photos=True, thumb_db=self.thumb_db
                    )

            for new in added_folders:
                self.db.add_folder(new)

            pruned_excl = 0
            if patterns:
                pruned_excl = self.db.prune_excluded_photos(patterns, thumb_db=self.thumb_db)

            if removed_folders or pruned_excl > 0 or excl_changed:
                self._refresh_all_views()
                self._trigger_recalculate(also_cluster=True)
                parts = []
                if removed_folders:
                    parts.append(
                        f"removed {len(removed_folders)} folder(s) ({removed_photos_total} photo(s))"
                    )
                if pruned_excl:
                    parts.append(f"excluded {pruned_excl} matching photo(s)")
                if parts:
                    self.status_msg.setText("Library updated: " + ", ".join(parts) + ".")

            # If all library folders are now empty, offer to clear any remaining quick-scanned/orphaned photos
            if not updated:
                remaining_stats = self.db.get_library_stats()
                if remaining_stats["photos"] > 0:
                    ans_clear = QMessageBox.question(
                        self,
                        "Clear Remaining Photos from Library?",
                        f"All library sources have been removed, but {remaining_stats['photos']} "
                        "previously scanned or quick-scanned photo(s) remain in the database.\n\n"
                        "Remove them from the app's library? (Your actual files on disk are NOT touched.)",
                    )
                    if ans_clear == QMessageBox.StandardButton.Yes:
                        for orphan_dir in list(self.db.get_indexed_folder_counts().keys()):
                            self.db.remove_folder(
                                orphan_dir, remove_indexed_photos=True, thumb_db=self.thumb_db
                            )
                        self._refresh_all_views()
                        self.status_msg.setText("Cleared all remaining photos from library.")

            if dlg.rescan_folders:
                if self._active_worker is not None:
                    QMessageBox.information(
                        self, "Busy", "Another background task is currently running."
                    )
                    return
                self._launch_scan_worker(
                    folders=dlg.rescan_folders, file_paths=(), force_rescan=True
                )
            elif added_folders and QMessageBox.question(
                self,
                "Scan Folders",
                "Scan the newly added folder(s) for photos now?",
            ) == QMessageBox.StandardButton.Yes:
                self._start_scan()

    def _exclude_folder_from_library(self, folder_path: str) -> None:
        folder_name = os.path.basename(os.path.normpath(folder_path))
        box = QMessageBox(self)
        box.setWindowTitle("Exclude Folder from Scans")
        box.setText(
            f"How would you like to exclude '{folder_path}'?\n\n"
            "Already-indexed photos from excluded folders will be removed from the app "
            "(actual files on disk are NEVER modified or deleted)."
        )
        btn_by_name = box.addButton(
            f"Exclude all folders named '{folder_name}'", QMessageBox.ButtonRole.AcceptRole
        )
        btn_exact = box.addButton(
            "Exclude only this exact folder", QMessageBox.ButtonRole.ActionRole
        )
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_by_name and folder_name:
            new_pat = folder_name
        elif clicked == btn_exact:
            new_pat = os.path.normpath(os.path.abspath(folder_path))
        else:
            return

        patterns = parse_exclude_patterns(self.exclude_patterns_raw)
        if new_pat.lower() not in {p.lower() for p in patterns}:
            patterns.append(new_pat)
            self.exclude_patterns_raw = ", ".join(patterns)
            self.db.set_setting("exclude_patterns", self.exclude_patterns_raw)

        removed = self.db.prune_excluded_photos(patterns, thumb_db=self.thumb_db)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=True)
        self.status_msg.setText(f"Excluded '{new_pat}' and removed {removed} photo(s) from library.")

    def _remove_folder_from_library(self, folder_path: str) -> None:
        ans = QMessageBox.question(
            self,
            "Remove Folder from Library",
            f"Remove '{folder_path}' and its indexed photos from the app?\n\n"
            "Your actual photo files on disk will NOT be modified or deleted.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        removed = self.db.remove_folder(
            folder_path, remove_indexed_photos=True, thumb_db=self.thumb_db
        )
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=True)
        self.status_msg.setText(f"Removed {removed} indexed photo(s) from '{folder_path}'.")

    def _start_scan(self) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return

        folders = self.db.get_folders()
        if not folders:
            self._open_folders_dialog()
            # _open_folders_dialog already prompts to scan newly added folders
            # (or launches a force rescan); never double-launch ScanWorker.
            return

        self._launch_scan_worker(folders=folders, file_paths=())

    def _quick_scan_files(self) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Photos for Quick Face Detection",
            "",
            "Images (*.jpg *.jpeg *.png *.webp *.tif *.tiff)",
        )
        if files:
            self._launch_scan_worker(folders=(), file_paths=files)

    def _quick_scan_folder(self) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "Select Temporary Folder for Quick Face Detection"
        )
        if folder:
            self._launch_scan_worker(folders=[folder], file_paths=())

    def _launch_scan_worker(
        self,
        folders: Sequence[str],
        file_paths: Sequence[str],
        force_rescan: bool = False,
    ) -> None:
        worker = ScanWorker(
            db=self.db,
            thumb_db=self.thumb_db,
            face_engine=self.face_engine,
            folders=folders,
            file_paths=file_paths,
            force_rescan=force_rescan,
            exclude_patterns=parse_exclude_patterns(self.exclude_patterns_raw),
            suggestion_threshold=self.confidence_threshold,
            cluster_distance=self.cluster_distance,
            min_det_score=self.min_det_score,
            exiftool_path=self.custom_exiftool_path or None,
            parent=self,
        )
        worker.progress.connect(self._on_worker_progress)
        worker.provider_ready.connect(self._on_provider_ready)
        worker.finished_summary.connect(self._on_scan_finished)
        worker.failed.connect(self._on_worker_failed)
        self._begin_busy_worker(worker, "Starting photo scan...")

    # ------------------------------------------------------------------
    # Drag & Drop Quick Detect Support
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    local = url.toLocalFile()
                    if os.path.isdir(local) or (
                        os.path.isfile(local)
                        and os.path.splitext(local)[1].lower() in SUPPORTED_EXTENSIONS
                    ):
                        event.acceptProposedAction()
                        return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            event.ignore()
            return

        dropped_folders: List[str] = []
        dropped_files: List[str] = []
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            local = url.toLocalFile()
            if os.path.isdir(local):
                dropped_folders.append(local)
            elif (
                os.path.isfile(local)
                and os.path.splitext(local)[1].lower() in SUPPORTED_EXTENSIONS
            ):
                dropped_files.append(local)

        if dropped_folders or dropped_files:
            event.acceptProposedAction()
            self._launch_scan_worker(folders=dropped_folders, file_paths=dropped_files)
        else:
            event.ignore()

    def _on_provider_ready(self, provider: str) -> None:
        exif_ok = (
            "ExifTool: Ready"
            if find_exiftool(self.custom_exiftool_path or None)
            else "ExifTool: Missing"
        )
        self.provider_label.setText(f"  Engine: {provider}  |  {exif_ok}  ")

    def _on_scan_finished(self, summary: dict) -> None:
        self._end_busy_worker()
        self._refresh_all_views()
        if summary.get("cancelled"):
            self.status_msg.setText(
                f"Scan cancelled ({summary.get('scanned', 0)} photos indexed before cancel)."
            )
        else:
            pruned = summary.get("pruned", 0)
            pruned_txt = f", {pruned} deleted file(s) removed" if pruned else ""
            self.status_msg.setText(
                f"Scan complete: {summary.get('scanned', 0)} scanned, "
                f"{summary.get('skipped', 0)} unchanged skipped, "
                f"{summary.get('faces', 0)} faces detected{pruned_txt}."
            )

    # ------------------------------------------------------------------
    # Adaptive Suggestion & Clustering Recalculation
    # ------------------------------------------------------------------

    def _on_recluster_requested(self, distance: float) -> None:
        self.cluster_distance = distance
        self.db.set_setting("cluster_distance", f"{distance:.4f}")
        self._trigger_recalculate(also_cluster=True)

    def _trigger_recalculate(self, also_cluster: bool = False) -> None:
        if self._active_worker is not None:
            self._recalc_pending = True
            self._recalc_pending_cluster = self._recalc_pending_cluster or also_cluster
            return
        if self._recalc_worker is not None and self._recalc_worker.isRunning():
            self._recalc_pending = True
            self._recalc_pending_cluster = self._recalc_pending_cluster or also_cluster
            return
        self._recalc_pending = False
        self._recalc_pending_cluster = False
        self.status_msg.setText("Recalculating suggestions...")
        worker = RecalculateWorker(
            db=self.db,
            threshold=self.confidence_threshold,
            also_cluster=also_cluster,
            cluster_distance=self.cluster_distance,
            parent=self,
        )
        worker.finished_ok.connect(self._on_recalc_finished)
        worker.failed.connect(lambda err: self.status_msg.setText(f"Recalculation error: {err}"))
        worker.finished.connect(self._on_recalc_thread_finished)
        worker.finished.connect(worker.deleteLater)
        self._recalc_worker = worker
        worker.start()

    def _on_recalc_finished(self, suggestion_count: int) -> None:
        was_recluster = bool(self._recalc_worker is not None and self._recalc_worker.also_cluster)
        # When browsing Unnamed Clusters (or inspecting a cluster) and only background
        # suggestions were recalculated (not a full Re-cluster), update sidebar/status
        # counts without tearing down and rebuilding all cluster cards under the user.
        if (
            not was_recluster
            and self._current_view == "clusters"
            and not (self._tagger_docked_open and not self._tagger_popped_out)
        ):
            stats = self.db.get_library_stats()
            self._refresh_sidebar(stats=stats)
            self._refresh_status_stats(stats=stats)
        else:
            self._refresh_all_views()
        self.status_msg.setText(
            f"Suggestions updated ({suggestion_count} pending above {int(round(self.confidence_threshold * 100))}%)."
        )

    def _on_recalc_thread_finished(self) -> None:
        self._recalc_worker = None
        if self._recalc_pending and self._active_worker is None:
            want_cluster = self._recalc_pending_cluster
            self._recalc_pending = False
            self._recalc_pending_cluster = False
            self._trigger_recalculate(also_cluster=want_cluster)

    # ------------------------------------------------------------------
    # Face Tagging, Confirmation, Rejection, Merge & Rename Actions
    # ------------------------------------------------------------------

    def _on_confirm_suggested_faces(self, face_ids: List[int]) -> None:
        if not face_ids or self._selected_person_id is None:
            return
        self.db.confirm_faces(face_ids, self._selected_person_id)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=False)

    def _confirm_all_suggestions(self, person_id: int) -> None:
        sugg = self.db.get_suggested_faces_for_person(person_id)
        eligible = [f.id for f in sugg if f.suggestion_score >= self.confidence_threshold]
        if not eligible:
            return
        if (
            len(eligible) > 10
            and QMessageBox.question(
                self,
                "Confirm Suggestions",
                f"Confirm all {len(eligible)} suggested faces above "
                f"{int(round(self.confidence_threshold * 100))}%?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.db.confirm_faces(eligible, person_id)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=False)

    def _on_reject_suggested_faces(self, face_ids: List[int]) -> None:
        if not face_ids or self._selected_person_id is None:
            return
        self.db.reject_suggestions(face_ids, self._selected_person_id)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=False)

    def _refresh_after_faces_removed_from_pool(
        self,
        face_ids: Sequence[int],
        new_person_name: Optional[str] = None,
    ) -> None:
        """
        Fast UI refresh when faces are tagged or ignored: if currently viewing
        Unnamed Clusters, remove only the affected card(s)/face(s) in-place
        instead of re-querying, re-scoring 4,000 faces, and rebuilding 60 cards.
        """
        if (
            self._current_view == "clusters"
            and not (self._tagger_docked_open and not self._tagger_popped_out)
        ):
            self.clusters_view.remove_faces_in_place(
                face_ids, new_person_name=new_person_name
            )
            stats = self.db.get_library_stats()
            self._refresh_sidebar(stats=stats)
            self._refresh_status_stats(stats=stats)
            return
        self._refresh_all_views()

    def _on_tag_faces_by_name(self, face_ids: List[int], person_name: str) -> None:
        clean = person_name.strip()
        if not face_ids or not clean:
            return
        person_id = self.db.get_or_create_person(clean)
        self.db.confirm_faces(face_ids, person_id)
        self._refresh_after_faces_removed_from_pool(face_ids, new_person_name=clean)
        self._trigger_recalculate(also_cluster=False)

    def _on_confirm_inspected_cluster_faces(self, face_ids: List[int], person_name: str) -> None:
        clean = person_name.strip()
        if not face_ids or not clean:
            return
        person_id = self.db.get_or_create_person(clean)
        self.db.confirm_faces(face_ids, person_id)
        stats = self.db.get_library_stats()
        self._refresh_sidebar(stats=stats)
        self._refresh_status_stats(stats=stats)

    def _on_remove_faces_from_cluster(
        self, face_ids: List[int], rejected_person_name: str
    ) -> None:
        if not face_ids:
            return
        self.db.detach_faces_from_cluster(
            face_ids, rejected_person_name=rejected_person_name or None
        )
        stats = self.db.get_library_stats()
        self._refresh_sidebar(stats=stats)
        self._refresh_status_stats(stats=stats)

    def _on_inspect_back(self, dirty: bool) -> None:
        if dirty:
            self._refresh_all_views()
            self._trigger_recalculate(also_cluster=False)

    def _on_confirm_photo_suggestions(self, pairs: List[tuple[int, str]]) -> None:
        if not pairs:
            return
        by_name: dict[str, List[int]] = {}
        for fid, pname in pairs:
            clean = pname.strip()
            if clean:
                by_name.setdefault(clean, []).append(int(fid))
        if not by_name:
            return
        all_fids: List[int] = []
        last_name: Optional[str] = None
        for pname, fids in by_name.items():
            pid = self.db.get_or_create_person(pname)
            self.db.confirm_faces(fids, pid)
            all_fids.extend(fids)
            last_name = pname
        self._refresh_after_faces_removed_from_pool(all_fids, new_person_name=last_name)
        self._trigger_recalculate(also_cluster=False)

    def _prompt_assign_faces(self, face_ids: List[int]) -> None:
        if not face_ids:
            return
        names = [p.name for p in self.db.get_people_summary()]
        dlg = AssignPersonDialog(names, len(face_ids), self)
        if dlg.exec():
            chosen = dlg.selected_name()
            if chosen:
                self._on_tag_faces_by_name(face_ids, chosen)

    def _on_unassign_faces(self, face_ids: List[int]) -> None:
        if not face_ids:
            return
        self.db.unassign_faces(face_ids)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=False)

    def _on_ignore_faces(self, face_ids: List[int]) -> None:
        if not face_ids:
            return
        self.db.ignore_faces(
            face_ids, mark_dirty_for_ignores=self.write_ignored_metadata
        )
        self._refresh_after_faces_removed_from_pool(face_ids)
        self._trigger_recalculate(also_cluster=False)

    def _on_restore_ignored(self, face_ids: List[int]) -> None:
        if not face_ids:
            return
        self.db.restore_ignored_faces(
            face_ids, mark_dirty_for_ignores=self.write_ignored_metadata
        )
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=True)

    def _on_set_person_avatar(self, face_id: int) -> None:
        if self._selected_person_id is not None:
            self.db.set_person_cover(self._selected_person_id, face_id)
            self._refresh_all_views()

    _FILENAME_DATE_RE = re.compile(
        r"(?<!\d)(19\d{2}|20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)"
    )

    @classmethod
    def _photo_sort_timestamp(cls, face: FaceRecord) -> float:
        """
        Best-effort photo date timestamp: parses YYYY-MM-DD / YYYYMMDD from the
        filename when present (helpful for copied/scanned photos), otherwise falls
        back to the preserved file modification time (photo_mtime).
        """
        fname = os.path.basename(face.photo_path)
        m = cls._FILENAME_DATE_RE.search(fname)
        if m is not None:
            try:
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                return datetime(y, mo, d).timestamp()
            except ValueError:
                pass
        return float(face.photo_mtime or 0.0)

    def _sort_confirmed_faces(
        self, person_id: int, faces: List[FaceRecord], mode: str
    ) -> List[FaceRecord]:
        return self._sort_person_faces(person_id, faces, mode, use_suggested=False)

    def _sort_suggested_faces(
        self, person_id: int, faces: List[FaceRecord], mode: str
    ) -> List[FaceRecord]:
        if len(faces) <= 1 or mode == "score_desc":
            return faces
        return self._sort_person_faces(person_id, faces, mode, use_suggested=True)

    def _sort_person_faces(
        self, person_id: int, faces: List[FaceRecord], mode: str, use_suggested: bool = False
    ) -> List[FaceRecord]:
        if len(faces) <= 1 or mode in ("added_desc", "score_desc"):
            return faces

        if mode == "date_desc":
            return sorted(
                faces,
                key=lambda f: (-self._photo_sort_timestamp(f), -f.id),
            )

        if mode == "date_asc":
            return sorted(
                faces,
                key=lambda f: (self._photo_sort_timestamp(f), f.id),
            )

        if mode == "folder_az":
            return sorted(
                faces,
                key=lambda f: (
                    os.path.dirname(f.photo_path).lower(),
                    os.path.basename(f.photo_path).lower(),
                    f.id,
                ),
            )

        if mode == "outliers_first":
            if use_suggested:
                # For Suggestions, lowest match score against the person is the clearest outlier signal
                return sorted(
                    faces,
                    key=lambda f: (float(f.suggestion_score or 0.0), f.id),
                )
            fids, mat = self.db.get_confirmed_embeddings_for_person(person_id)
            if len(fids) <= 1:
                return faces
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            norms = np.where(norms > 1e-12, norms, 1.0)
            E = (mat / norms).astype(np.float32, copy=False)
            n = len(fids)
            k = min(5, n - 1)
            scores: Dict[int, float] = {}
            chunk = 1000
            for start in range(0, n, chunk):
                end = min(n, start + chunk)
                sims = E[start:end] @ E.T  # (batch, n)
                # Exclude self-similarity on the diagonal
                row_idx = np.arange(end - start)
                sims[row_idx, start + row_idx] = -2.0
                if k == n - 1:
                    top_k = np.sort(sims, axis=1)[:, -k:]
                else:
                    top_k = np.partition(sims, n - k, axis=1)[:, -k:]
                means = top_k.mean(axis=1)
                for offset, val in enumerate(means):
                    scores[fids[start + offset]] = float(val)
            # Lowest top-5 similarity first (outliers at top); manual boxes at end
            return sorted(
                faces,
                key=lambda f: (scores.get(f.id, 2.0), f.id),
            )

        if mode == "visual_groups":
            fids, mat = (
                self.db.get_suggested_embeddings_for_person(person_id)
                if use_suggested
                else self.db.get_confirmed_embeddings_for_person(person_id)
            )
            if len(fids) <= 1:
                return faces
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            norms = np.where(norms > 1e-12, norms, 1.0)
            E = (mat / norms).astype(np.float32, copy=False)
            engine = ClusteringEngine()
            cluster_map = engine.cluster_faces(
                face_ids=fids, embeddings=E, distance_threshold=0.38
            )
            by_cid: Dict[int, List[int]] = {}
            idx_by_fid = {fid: i for i, fid in enumerate(fids)}
            for fid, cid in cluster_map.items():
                by_cid.setdefault(cid, []).append(fid)

            face_by_id = {f.id: f for f in faces}
            # Order multi-face visual eras chronologically (oldest median date -> newest),
            # placing singleton outliers together at the end.
            group_order: List[tuple] = []
            for cid, group_fids in by_cid.items():
                is_singleton = 1 if len(group_fids) == 1 else 0
                ts_vals = sorted(
                    self._photo_sort_timestamp(face_by_id[fid])
                    for fid in group_fids
                    if fid in face_by_id
                )
                med_ts = ts_vals[len(ts_vals) // 2] if ts_vals else 0.0
                group_order.append((is_singleton, med_ts, -len(group_fids), cid, group_fids))
            group_order.sort()

            ordered: List[FaceRecord] = []
            seen: set[int] = set()
            for _, _, _, _, group_fids in group_order:
                # Within each visual era, sort by similarity to the era centroid
                if len(group_fids) > 1:
                    idxs = [idx_by_fid[fid] for fid in group_fids]
                    sub = E[idxs]
                    centroid = sub.mean(axis=0)
                    cn = float(np.linalg.norm(centroid))
                    if cn > 1e-12:
                        centroid /= cn
                    csims = sub @ centroid
                    ranked = sorted(
                        zip(group_fids, csims.tolist()),
                        key=lambda kv: -kv[1],
                    )
                    for fid, _ in ranked:
                        if fid in face_by_id:
                            ordered.append(face_by_id[fid])
                            seen.add(fid)
                else:
                    fid = group_fids[0]
                    if fid in face_by_id:
                        ordered.append(face_by_id[fid])
                        seen.add(fid)
            # Append any manual boxes (no AI embedding) at the end
            for f in faces:
                if f.id not in seen:
                    ordered.append(f)
            return ordered

        return faces

    def _rename_person(self, person_id: int) -> None:
        person = self.db.get_person_by_id(person_id)
        if person is None:
            return
        new_name, ok = QInputDialog.getText(
            self, "Rename Person", "New name:", text=person.name
        )
        if ok and new_name.strip() and new_name.strip() != person.name:
            try:
                self.db.rename_person(person_id, new_name.strip())
                self._refresh_all_views()
            except ValueError as exc:
                QMessageBox.warning(self, "Rename Failed", str(exc))

    def _merge_person(self, source_person_id: int) -> None:
        all_people = self.db.get_people_summary()
        source = next((p for p in all_people if p.id == source_person_id), None)
        if source is None or len(all_people) < 2:
            QMessageBox.information(self, "Merge People", "At least two people are required to merge.")
            return
        dlg = MergePeopleDialog(source, all_people, self)
        if dlg.exec():
            target_id = dlg.target_person_id()
            if target_id is not None and target_id != source_person_id:
                self.db.merge_people(source_person_id, target_id)
                if self._selected_person_id == source_person_id:
                    self._selected_person_id = target_id
                self._refresh_all_views()
                self._trigger_recalculate(also_cluster=False)

    def _delete_person(self, person_id: int) -> None:
        person = self.db.get_person_by_id(person_id)
        if person is None:
            return
        ans = QMessageBox.question(
            self,
            "Delete Person",
            f"Delete '{person.name}'?\nAll {person.confirmed_count} confirmed faces will "
            "return to Unassigned (photos will be marked dirty to remove their tag on next save).",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.db.delete_person(person_id)
            if self._selected_person_id == person_id:
                self._selected_person_id = None
                self._current_view = "clusters"
                self.sidebar.set_active_nav("clusters")
            self._refresh_all_views()
            self._trigger_recalculate(also_cluster=False)

    def _open_photo_preview(self, face: FaceRecord) -> None:
        self._open_photo_browser_dialog(
            photo_list=[(face.photo_id, face.photo_path)],
            start_index=0,
            active_face_id=face.id,
        )

    def _open_cluster_photo_preview(
        self, face: FaceRecord, cluster_faces: Sequence[FaceRecord]
    ) -> None:
        photo_list: List[tuple[int, str]] = []
        seen_pids: set[int] = set()
        start_idx = 0
        for cf in cluster_faces:
            if cf.photo_id not in seen_pids:
                seen_pids.add(cf.photo_id)
                if cf.photo_id == face.photo_id:
                    start_idx = len(photo_list)
                photo_list.append((cf.photo_id, cf.photo_path))
        if not photo_list:
            photo_list = [(face.photo_id, face.photo_path)]
            start_idx = 0
        self._open_photo_browser_dialog(
            photo_list=photo_list,
            start_index=start_idx,
            active_face_id=face.id,
        )

    def _attach_best_guesses(self, faces: Sequence[FaceRecord]) -> None:
        """
        Enrich any below-threshold 'unassigned' faces in-memory with the engine's
        closest non-rejected person match (e.g. 'Sally Smith (13%)') without
        adding them to anyone's main Suggestions queue.
        """
        unassigned = [f for f in faces if f.status == "unassigned" and not f.suggested_person_name]
        if not unassigned:
            return

        confirmed_by_person = self.db.get_confirmed_embeddings_by_person()
        if not confirmed_by_person:
            return

        cand_ids, cand_mat = self.db.get_embeddings_for_face_ids([f.id for f in unassigned])
        if not cand_ids:
            return

        rejections = self.db.get_all_rejections()
        best = SuggestionEngine().compute_suggestions(
            candidate_face_ids=cand_ids,
            candidate_embeddings=cand_mat,
            confirmed_by_person=confirmed_by_person,
            rejections=rejections,
            threshold=-1.0,
        )
        if not best:
            return

        name_by_id = {p.id: p.name for p in self.db.get_people_summary()}
        for face in unassigned:
            guess = best.get(face.id)
            if guess is not None:
                pid, score = guess
                pname = name_by_id.get(pid)
                if pname:
                    face.suggested_person_id = pid
                    face.suggested_person_name = pname
                    face.suggestion_score = max(0.0, float(score))

    def _get_photo_faces_with_best_guesses(self, photo_id: int) -> List[FaceRecord]:
        faces = self.db.get_faces_for_photo(photo_id)
        self._attach_best_guesses(faces)
        return faces

    def _create_manual_face(
        self, photo_id: int, bbox: tuple[float, float, float, float]
    ) -> Optional[int]:
        photo = self.db.get_photo_by_id(photo_id)
        if photo is None:
            return None
        thumb_key = ""
        try:
            img_bgr, _, _ = load_image_bgr_with_exif(photo.path)
            jpg_bytes = encode_face_thumbnail_jpeg(img_bgr, bbox)
            if jpg_bytes:
                thumb_key = f"db:manual_{photo_id}_{int(time.time() * 1000)}"
                self.thumb_db.put_many([(thumb_key, jpg_bytes)])
        except Exception as exc:
            logger.warning("Failed to crop manual face thumbnail for %s: %s", photo.path, exc)

        fid = self.db.insert_manual_face(photo_id, bbox, thumb_key)
        self._refresh_all_views()
        return fid

    def _on_delete_face(self, face_id: int) -> None:
        self.db.delete_face(face_id, thumb_db=self.thumb_db)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=False)

    def _on_set_training_excluded(self, face_ids: List[int], excluded: bool) -> None:
        if not face_ids:
            return
        self.db.set_faces_training_excluded(face_ids, excluded)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=False)
        action_txt = "excluded from" if excluded else "included in"
        self.status_msg.setText(f"{len(face_ids)} face(s) {action_txt} AI training.")

    def _get_ranked_candidates_for_face(self, face_id: int):
        """
        Return (top_matches, all_people_sorted) for the photo viewer's right-side picker:
          top_matches: [(name, cover_thumb, score), ...] ranked highest similarity first
          all_people_sorted: [(name, cover_thumb), ...] sorted A-Z
        """
        people = self.db.get_people_summary(sort_by="first_name")
        by_id = {p.id: p for p in people}
        all_sorted = [(p.name, p.cover_thumbnail) for p in people]

        cand_ids, cand_mat = self.db.get_embeddings_for_face_ids([face_id])
        if not cand_ids or cand_mat.shape[0] == 0:
            return [], all_sorted

        confirmed_by_person = self.db.get_confirmed_embeddings_by_person()
        if not confirmed_by_person:
            return [], all_sorted

        rejections = self.db.get_all_rejections()
        ranked = SuggestionEngine().compute_ranked_matches_for_face(
            face_id=face_id,
            face_embedding=cand_mat[0],
            confirmed_by_person=confirmed_by_person,
            rejections=rejections,
            top_n=8,
        )
        top_matches = []
        for pid, score in ranked:
            p = by_id.get(pid)
            if p is not None:
                top_matches.append((p.name, p.cover_thumbnail, score))
        return top_matches, all_sorted

    def _ensure_floating_tagger_window(self) -> FloatingPhotoTaggerWindow:
        if self._tagger_window is None:
            self._tagger_window = FloatingPhotoTaggerWindow(parent=None)
            self._tagger_window.setWindowIcon(self.windowIcon())
            self._tagger_window.window_closed.connect(self._on_floating_tagger_closed)
        return self._tagger_window

    def _on_tagger_title_changed(self, title: str) -> None:
        if self._tagger_window is not None:
            self._tagger_window.setWindowTitle(title)

    def _on_floating_tagger_closed(self) -> None:
        self.photo_tagger.clear_photo()

    def _on_tagger_close_requested(self) -> None:
        if self._tagger_popped_out and self._tagger_window is not None:
            self._tagger_window.close()
        else:
            self._tagger_docked_open = False
            self.photo_tagger.clear_photo()
            self._refresh_all_views()

    def _toggle_tagger_popout(self) -> None:
        if not self._tagger_popped_out:
            # Docked -> Pop Out into reusable non-modal floating window
            self._tagger_popped_out = True
            self.db.set_setting("tagger_popped_out", "1")
            self._tagger_docked_open = False

            self._tagger_dock_layout.removeWidget(self.photo_tagger)
            win = self._ensure_floating_tagger_window()
            win.set_tagger_widget(self.photo_tagger)
            self.photo_tagger.set_docked_mode(False)
            self.photo_tagger.show()
            win.show()
            win.raise_()
            win.activateWindow()

            # Immediately restore the underlying grid in the main window
            self._refresh_all_views()
        else:
            # Popped Out -> Dock back inside Page 5 of the main window
            self._tagger_popped_out = False
            self.db.set_setting("tagger_popped_out", "0")
            if self._tagger_window is not None:
                self._tagger_window._layout.removeWidget(self.photo_tagger)
                self._tagger_window.hide()
            self._tagger_dock_layout.addWidget(self.photo_tagger)
            self.photo_tagger.set_docked_mode(True)
            self.photo_tagger.show()
            self._tagger_docked_open = True
            self.stack.setCurrentIndex(5)
            self.raise_()
            self.activateWindow()

    def _open_photo_browser_dialog(
        self,
        photo_list: list,
        start_index: int,
        active_face_id: Optional[int] = None,
    ) -> None:
        if not photo_list:
            return
        self.photo_tagger.load_photos(
            photo_list=photo_list,
            start_index=start_index,
            active_face_id=active_face_id,
            auto_advance_face=self.auto_advance_face,
            show_boxes_default=self.show_boxes_default,
        )
        if self._tagger_popped_out:
            # Reuse the single non-modal floating window (no modal ding!)
            if self.photo_tagger.parent() is self._tagger_dock_page:
                self._tagger_dock_layout.removeWidget(self.photo_tagger)
            win = self._ensure_floating_tagger_window()
            if self.photo_tagger.parent() is not win:
                win.set_tagger_widget(self.photo_tagger)
            self.photo_tagger.set_docked_mode(False)
            self.photo_tagger.show()
            win.show()
            win.raise_()
            win.activateWindow()
        else:
            # Show docked inside the main window right pane
            if self._tagger_window is not None and self.photo_tagger.parent() is self._tagger_window:
                self._tagger_window._layout.removeWidget(self.photo_tagger)
                self._tagger_window.hide()
            if self.photo_tagger.parent() is not self._tagger_dock_page:
                self._tagger_dock_layout.addWidget(self.photo_tagger)
            self.photo_tagger.set_docked_mode(True)
            self.photo_tagger.show()
            self._tagger_docked_open = True
            self.stack.setCurrentIndex(5)

    # ------------------------------------------------------------------
    # Safe Metadata Export via ExifTool
    # ------------------------------------------------------------------

    def _open_pending_tasks_dialog(self) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return
        items = self.db.get_dirty_photos_summary()
        dlg = PendingTasksDialog(items, parent=self)

        def _refresh_counts() -> None:
            stats = self.db.get_library_stats()
            self._refresh_sidebar(stats=stats)
            self._refresh_status_stats(stats=stats)
            if self._current_view == "person" and self._selected_person_id is not None:
                p_dirty = self.db.get_dirty_count_for_person(self._selected_person_id)
                self.person_view.btn_save_person.setText(f"Save Pending ({p_dirty})")
                self.person_view.btn_save_person.setEnabled(p_dirty > 0)

        def _clear_selected(photo_ids: List[int]) -> None:
            cleared = self.db.clear_dirty_photos(photo_ids)
            _refresh_counts()
            self.status_msg.setText(f"Cleared {cleared:,} photo(s) from the pending save queue.")

        def _clear_all() -> None:
            cleared = self.db.clear_dirty_photos(None)
            _refresh_counts()
            self.status_msg.setText(f"Cleared all {cleared:,} pending save task(s).")

        def _open_photo(photo_id: int, photo_path: str) -> None:
            dlg.accept()
            self._open_photo_browser_dialog(
                photo_list=[(photo_id, photo_path)],
                start_index=0,
                active_face_id=None,
            )

        dlg.clear_selected_requested.connect(_clear_selected)
        dlg.clear_all_requested.connect(_clear_all)
        dlg.open_photo_requested.connect(_open_photo)
        dlg.save_all_requested.connect(self._start_metadata_write)
        dlg.exec()

    def _start_metadata_write(self) -> None:
        photos = self.db.get_dirty_photos()
        self._run_scoped_metadata_write(photos, scope_desc="all pending photos")

    def _save_folder_tags(self, folder_path: str, include_subfolders: bool) -> None:
        photos = self.db.get_dirty_photos(
            folder_path=folder_path, include_subfolders=include_subfolders
        )
        if not photos:
            QMessageBox.information(
                self, "Nothing to Save", "No unsaved (dirty) photos in the selected folder."
            )
            return
        self._run_scoped_metadata_write(
            photos, scope_desc=f"folder '{os.path.basename(folder_path) or folder_path}'"
        )

    def _save_selected_photos(self, photo_ids: List[int]) -> None:
        photos = self.db.get_dirty_photos(
            photo_ids=photo_ids, include_clean_if_explicit_ids=True
        )
        if not photos:
            return
        self._run_scoped_metadata_write(photos, scope_desc="the selected photo(s)")

    def _save_person_tags(self, person_id: int) -> None:
        person = self.db.get_person_by_id(person_id)
        photos = self.db.get_dirty_photos(person_id=person_id)
        if not photos:
            QMessageBox.information(
                self, "Nothing to Save", "All photos for this person are already saved."
            )
            return
        name = person.name if person else "this person"
        self._run_scoped_metadata_write(photos, scope_desc=f"unsaved photos of {name}")

    def _open_settings_dialog(self) -> None:
        current = {
            "write_keywords": self.write_keywords,
            "write_mwg_regions": self.write_mwg_regions,
            "write_mp_regions": self.write_mp_regions,
            "write_ignored_metadata": self.write_ignored_metadata,
            "exiftool_batch_size": self.exiftool_batch_size,
            "exiftool_path": self.custom_exiftool_path,
            "confidence_threshold": self.confidence_threshold,
            "cluster_distance": self.cluster_distance,
            "min_det_score": self.min_det_score,
            "unnamed_thumb_size": self.unnamed_thumb_size,
            "auto_advance_face": self.auto_advance_face,
            "show_boxes_default": self.show_boxes_default,
        }
        dlg = SettingsDialog(current, self)
        if not dlg.exec():
            return

        vals = dlg.get_settings()
        old_thresh = self.confidence_threshold
        old_dist = self.cluster_distance
        old_thumb = self.unnamed_thumb_size

        self.write_keywords = bool(vals["write_keywords"])
        self.write_mwg_regions = bool(vals["write_mwg_regions"])
        self.write_mp_regions = bool(vals["write_mp_regions"])
        self.write_ignored_metadata = bool(vals["write_ignored_metadata"])
        self.exiftool_batch_size = int(vals["exiftool_batch_size"])
        self.custom_exiftool_path = str(vals["exiftool_path"])
        self.confidence_threshold = float(vals["confidence_threshold"])
        self.cluster_distance = float(vals["cluster_distance"])
        self.min_det_score = float(vals["min_det_score"])
        self.unnamed_thumb_size = int(vals["unnamed_thumb_size"])
        self.auto_advance_face = bool(vals["auto_advance_face"])
        self.show_boxes_default = bool(vals["show_boxes_default"])

        # Persist to SQLite
        self.db.set_setting("write_keywords", "1" if self.write_keywords else "0")
        self.db.set_setting("write_mwg_regions", "1" if self.write_mwg_regions else "0")
        self.db.set_setting("write_mp_regions", "1" if self.write_mp_regions else "0")
        self.db.set_setting(
            "write_ignored_metadata", "1" if self.write_ignored_metadata else "0"
        )
        self.db.set_setting("exiftool_batch_size", str(self.exiftool_batch_size))
        self.db.set_setting("exiftool_path", self.custom_exiftool_path)
        self.db.set_setting("confidence_threshold", f"{self.confidence_threshold:.4f}")
        self.db.set_setting("cluster_distance", f"{self.cluster_distance:.4f}")
        self.db.set_setting("min_det_score", f"{self.min_det_score:.4f}")
        self.db.set_setting("unnamed_thumb_size", str(self.unnamed_thumb_size))
        self.db.set_setting("auto_advance_face", "1" if self.auto_advance_face else "0")
        self.db.set_setting("show_boxes_default", "1" if self.show_boxes_default else "0")

        # Sync live toolbar & view sliders without double-triggering
        self.clusters_view.dist_slider.blockSignals(True)
        self.clusters_view.dist_slider.setValue(int(round(self.cluster_distance * 100)))
        self.clusters_view.dist_slider.blockSignals(False)

        if self.unnamed_thumb_size != old_thumb:
            self.global_thumb_slider.blockSignals(True)
            self.global_thumb_slider.setValue(self.unnamed_thumb_size)
            self.global_thumb_slider.blockSignals(False)
            self.global_thumb_label.setText(f" {self.unnamed_thumb_size}px ")
            self._apply_global_thumb_size(self.unnamed_thumb_size, rebuild_clusters=True)

        # Refresh ExifTool status label in case custom path changed
        exif_ok = (
            "ExifTool: Ready"
            if find_exiftool(self.custom_exiftool_path or None)
            else "ExifTool: Missing"
        )
        if self.face_engine.active_provider != "Not initialized":
            self.provider_label.setText(
                f"  Engine: {self.face_engine.active_provider}  |  {exif_ok}  "
            )
        else:
            self.provider_label.setText(f"  {exif_ok}  ")

        # Recalculate suggestions/clusters if thresholds changed
        thresh_changed = abs(self.confidence_threshold - old_thresh) > 1e-4
        dist_changed = abs(self.cluster_distance - old_dist) > 1e-4
        if thresh_changed or dist_changed:
            self._trigger_recalculate(also_cluster=dist_changed)
        self.status_msg.setText("Settings saved.")

        if dlg.cleanup_keywords_requested:
            self._start_keyword_cleanup()
        elif dlg.upgrade_tags_requested:
            self._start_tag_upgrade()
        elif dlg.write_existing_ignored_requested:
            self._start_write_existing_ignored()

    def _start_write_existing_ignored(self) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return

        exe = find_exiftool(self.custom_exiftool_path or None)
        if not exe:
            QMessageBox.warning(
                self,
                "ExifTool Not Found",
                "ExifTool is required to write ignored-face metadata into photo files.",
            )
            return

        photos, total_with_ignored = self.db.get_photos_needing_ignore_write()
        if not photos:
            if total_with_ignored == 0:
                QMessageBox.information(
                    self,
                    "No Ignored Faces Found",
                    "There are currently no photos with ignored faces in your library.",
                )
            else:
                QMessageBox.information(
                    self,
                    "Already Up To Date",
                    f"All {total_with_ignored:,} photo(s) with ignored faces already carry "
                    "up-to-date ignore markers. Nothing to write.",
                )
            return

        already = max(0, total_with_ignored - len(photos))
        ans = QMessageBox.question(
            self,
            "Write Existing Ignored Faces to Metadata",
            f"Write private ignored-face markers (XMP-aifacetagger) to {len(photos):,} photo(s)?\n\n"
            f"• {total_with_ignored:,} photo(s) have ignored faces; "
            f"{already:,} already have up-to-date markers and are skipped.\n"
            f"• Completely invisible in Windows Photos, Lightroom, DigiKam, and Immich.\n"
            f"• Preserves all existing confirmed face tags, keywords, and original file timestamps.\n"
            f"• If cancelled partway through, remaining photos stay queued in Save Pending.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        self.db.mark_photos_dirty([ph.id for ph in photos])
        self._refresh_all_views()

        worker = MetadataWriteWorker(
            db=self.db,
            exiftool_path=exe,
            chunk_size=self.exiftool_batch_size,
            photos_to_write=photos,
            write_mwg_regions=self.write_mwg_regions,
            write_mp_regions=self.write_mp_regions,
            write_keywords=self.write_keywords,
            write_ignored_metadata=True,
            parent=self,
        )
        worker.progress.connect(self._on_worker_progress)
        worker.finished_result.connect(self._on_metadata_write_finished)
        worker.failed.connect(self._on_worker_failed)
        self._begin_busy_worker(worker, f"Writing ignored-face metadata to {len(photos):,} photo(s)...")

    def _start_keyword_cleanup(self) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return

        exe = find_exiftool(self.custom_exiftool_path or None)
        if not exe:
            if sys.platform == "win32" and shutil.which("winget"):
                ans_inst = QMessageBox.question(
                    self,
                    "ExifTool Not Found",
                    "ExifTool is required to update photo keywords.\n\n"
                    "Would you like to install ExifTool automatically via winget now?",
                )
                if ans_inst == QMessageBox.StandardButton.Yes:
                    self._start_exiftool_install()
                return
            QMessageBox.critical(
                self,
                "ExifTool Not Found",
                "ExifTool is required to update photo keywords.\n\n"
                "Please install ExifTool and add it to your PATH (or set its path in Settings).",
            )
            return

        entries = self.db.get_all_photos_for_keyword_cleanup()
        if not entries:
            QMessageBox.information(self, "No Photos", "There are no photos in the library to clean.")
            return

        ans = QMessageBox.question(
            self,
            "Remove Person Names from Photo Keywords",
            f"Inspect {len(entries)} library photo(s) and remove person names from "
            "XMP-dc:Subject and IPTC:Keywords?\n\n"
            "• All face region tags (MWG & Windows People) will be kept intact.\n"
            "• All non-person keywords will be preserved.\n"
            "• Photos without person keywords will not be modified.\n"
            "• Original file modification timestamps will be strictly preserved.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        worker = KeywordCleanupWorker(
            self.db,
            exiftool_path=exe,
            chunk_size=self.exiftool_batch_size,
            parent=self,
        )
        worker.progress.connect(self._on_worker_progress)
        worker.finished_result.connect(self._on_keyword_cleanup_finished)
        worker.failed.connect(self._on_worker_failed)
        self._begin_busy_worker(worker, f"Inspecting keywords across {len(entries)} photos...")

    def _on_keyword_cleanup_finished(self, result: KeywordCleanupResult) -> None:
        self._end_busy_worker()
        cleaned_cnt = len(result.cleaned)
        skipped_cnt = result.skipped
        err_cnt = len(result.failed)
        self.status_msg.setText(
            f"Keyword cleanup complete: {cleaned_cnt} cleaned, {skipped_cnt} unchanged, {err_cnt} failed."
        )
        if err_cnt > 0:
            sample = "\n".join(f"• {os.path.basename(p)}: {e}" for p, e in result.failed[:8])
            QMessageBox.warning(
                self,
                "Keyword Cleanup Completed with Errors",
                f"Removed person keywords from {cleaned_cnt} photo(s) ({skipped_cnt} unchanged), "
                f"but {err_cnt} failed:\n\n{sample}",
            )
        else:
            QMessageBox.information(
                self,
                "Keyword Cleanup Complete",
                f"Removed person names from keywords on {cleaned_cnt} photo(s).\n"
                f"{skipped_cnt} photo(s) had no person keywords and were left untouched.\n\n"
                "All face regions, non-person keywords, and original timestamps were preserved.",
            )

    def _start_tag_upgrade(self) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return

        exe = find_exiftool(self.custom_exiftool_path or None)
        if not exe:
            if sys.platform == "win32" and shutil.which("winget"):
                ans_inst = QMessageBox.question(
                    self,
                    "ExifTool Not Found",
                    "ExifTool is required to upgrade photo face tags.\n\n"
                    "Would you like to install ExifTool automatically via winget now?",
                )
                if ans_inst == QMessageBox.StandardButton.Yes:
                    self._start_exiftool_install()
                return
            QMessageBox.critical(
                self,
                "ExifTool Not Found",
                "ExifTool is required to upgrade photo face tags.\n\n"
                "Please install ExifTool and add it to your PATH (or set its path in Settings).",
            )
            return

        photos = self.db.get_confirmed_photos_for_upgrade()
        if not photos:
            QMessageBox.information(
                self, "No Tagged Photos", "There are no confirmed tagged photos in the library to upgrade."
            )
            return

        kw_note = (
            "• Person names will also be synced to keyword tags (per your Settings)."
            if self.write_keywords
            else "• Existing photo keywords will be left untouched (per your Settings)."
        )
        ans = QMessageBox.question(
            self,
            "Upgrade / Sync Face Tags to Both Formats",
            f"Inspect {len(photos):,} tagged photo(s) and upgrade any that are missing "
            "Picasa/MWG or Windows People (WLPG) face regions?\n\n"
            "• Photos that already have both formats on disk will be skipped untouched.\n"
            f"{kw_note}\n"
            "• Original file modification timestamps will be strictly preserved.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        worker = TagUpgradeWorker(
            self.db,
            exiftool_path=exe,
            chunk_size=self.exiftool_batch_size,
            write_mwg_regions=self.write_mwg_regions,
            write_mp_regions=self.write_mp_regions,
            write_keywords=self.write_keywords,
            parent=self,
        )
        worker.progress.connect(self._on_worker_progress)
        worker.finished_result.connect(self._on_tag_upgrade_finished)
        worker.failed.connect(self._on_worker_failed)
        self._begin_busy_worker(worker, f"Checking tag formats across {len(photos):,} tagged photos...")

    def _on_tag_upgrade_finished(self, result: UpgradeTagsResult) -> None:
        self._end_busy_worker()
        self._refresh_all_views()
        up_cnt = len(result.upgraded)
        skip_cnt = result.skipped
        err_cnt = len(result.failed)
        self.status_msg.setText(
            f"Tag upgrade complete: {up_cnt:,} upgraded, {skip_cnt:,} already had both, {err_cnt:,} failed."
        )
        if err_cnt > 0:
            for fp, ferr in result.failed:
                logger.warning("Tag upgrade failed for %s: %s", fp, ferr)
            dlg = SaveErrorReportDialog(up_cnt, result.failed, self)
            dlg.exec()
        else:
            QMessageBox.information(
                self,
                "Face Tag Upgrade Complete",
                f"Upgraded {up_cnt:,} photo(s) to include both MWG and Windows People face regions.\n"
                f"{skip_cnt:,} photo(s) already had both formats and were left untouched.\n\n"
                "Original file timestamps were strictly preserved.",
            )

    def _run_scoped_metadata_write(self, photos: Sequence, scope_desc: str) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return

        exe = find_exiftool(self.custom_exiftool_path or None)
        if not exe:
            if sys.platform == "win32" and shutil.which("winget"):
                ans_inst = QMessageBox.question(
                    self,
                    "ExifTool Not Found",
                    "ExifTool is required to write face tags to photo files.\n\n"
                    "Would you like to install ExifTool automatically via winget now?",
                )
                if ans_inst == QMessageBox.StandardButton.Yes:
                    self._start_exiftool_install()
                return
            QMessageBox.critical(
                self,
                "ExifTool Not Found",
                "ExifTool is required to write face tags to photo files.\n\n"
                "Please install ExifTool and ensure 'exiftool' is on your system PATH "
                "(see README.md for setup instructions).",
            )
            return

        count = len(photos)
        if count == 0:
            return

        enabled_formats: List[str] = []
        if self.write_mwg_regions:
            enabled_formats.append("Picasa/MWG Face Regions")
        if self.write_mp_regions:
            enabled_formats.append("Windows People Regions (XMP-MP)")
        if self.write_keywords:
            enabled_formats.append("person keyword tags")
        if self.write_ignored_metadata:
            enabled_formats.append("private ignored-face markers (XMP-aifacetagger)")
        formats_str = ", ".join(enabled_formats) if enabled_formats else "metadata"

        ans = QMessageBox.question(
            self,
            "Save Tags to Photos",
            f"Write {formats_str} to {count} photo(s) ({scope_desc})?\n\n"
            "Existing non-person keywords and original file modification timestamps "
            "will be strictly preserved.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        worker = MetadataWriteWorker(
            self.db,
            exiftool_path=exe,
            chunk_size=self.exiftool_batch_size,
            photos_to_write=photos,
            write_mwg_regions=self.write_mwg_regions,
            write_mp_regions=self.write_mp_regions,
            write_keywords=self.write_keywords,
            write_ignored_metadata=self.write_ignored_metadata,
            parent=self,
        )
        worker.progress.connect(self._on_worker_progress)
        worker.finished_result.connect(self._on_metadata_write_finished)
        worker.failed.connect(self._on_worker_failed)
        self._begin_busy_worker(worker, f"Writing metadata to {count} photos...")

    def _start_exiftool_install(self) -> None:
        worker = ExifToolInstallWorker(parent=self)
        worker.finished_install.connect(self._on_exiftool_install_finished)
        self._begin_busy_worker(worker, "Installing ExifTool via winget...")

    def _on_exiftool_install_finished(self, ok: bool, msg: str) -> None:
        self._end_busy_worker()
        exif_ok = (
            "ExifTool: Ready"
            if find_exiftool(self.custom_exiftool_path or None)
            else "ExifTool: Missing"
        )
        if self.face_engine.active_provider != "Not initialized":
            self.provider_label.setText(
                f"  Engine: {self.face_engine.active_provider}  |  {exif_ok}  "
            )
        else:
            self.provider_label.setText(f"  {exif_ok}  ")
        if ok:
            self.status_msg.setText("ExifTool installed.")
            QMessageBox.information(self, "ExifTool Installed", msg)
        else:
            self.status_msg.setText("ExifTool installation failed.")
            QMessageBox.warning(self, "ExifTool Install Failed", msg)

    def _on_metadata_write_finished(self, result: BatchWriteResult) -> None:
        self._end_busy_worker()
        self._refresh_all_views()

        ok_cnt = len(result.succeeded)
        err_cnt = len(result.failed)
        self.status_msg.setText(f"Saved metadata to {ok_cnt} photo(s) ({err_cnt} failed).")
        if err_cnt > 0:
            missing_paths = [p for p, e in result.failed if "not found on disk" in e.lower()]
            if missing_paths:
                ans = QMessageBox.question(
                    self,
                    "Deleted Photos Found",
                    f"{len(missing_paths)} photo(s) no longer exist on disk.\n\n"
                    "Remove them from the app's database so they stop showing up as pending?",
                )
                if ans == QMessageBox.StandardButton.Yes:
                    removed = self.db.prune_missing_photos(
                        photo_paths=missing_paths, thumb_db=self.thumb_db
                    )
                    self._refresh_all_views()
                    self.status_msg.setText(
                        f"Saved {ok_cnt} photo(s) and cleaned up {removed} deleted file(s) from database."
                    )
                    other_errors = [
                        (p, e) for p, e in result.failed if "not found on disk" not in e.lower()
                    ]
                    if not other_errors:
                        return
                    for fp, ferr in other_errors:
                        logger.warning("Metadata save failed for %s: %s", fp, ferr)
                    dlg = SaveErrorReportDialog(ok_cnt, other_errors, self)
                    dlg.exec()
                    return
            for fp, ferr in result.failed:
                logger.warning("Metadata save failed for %s: %s", fp, ferr)
            dlg = SaveErrorReportDialog(ok_cnt, result.failed, self)
            dlg.exec()
        else:
            QMessageBox.information(
                self,
                "Tags Saved",
                f"Successfully wrote MWG + Windows People face regions and keywords to {ok_cnt} photo(s) "
                "with original timestamps preserved.",
            )

    # ------------------------------------------------------------------
    # Worker Lifecycle Helpers
    # ------------------------------------------------------------------

    def _begin_busy_worker(self, worker: QThread, initial_msg: str) -> None:
        self._active_worker = worker
        self.btn_scan.setEnabled(False)
        self.btn_quick_scan.setEnabled(False)
        self.btn_folders.setEnabled(False)
        self.btn_recalc.setEnabled(False)
        self.btn_settings.setEnabled(False)
        self.btn_view_pending.setEnabled(False)
        self.btn_save_tags.setEnabled(False)
        self.clusters_view.btn_recluster.setEnabled(False)
        self.photo_tagger.btn_save_photo.setEnabled(False)
        if isinstance(worker, MetadataWriteWorker):
            # Prevent mid-save face edits from being silently marked clean when write finishes
            self.photo_tagger.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)
        self.btn_cancel.setVisible(True)
        self.status_msg.setText(initial_msg)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _end_busy_worker(self) -> None:
        self._active_worker = None
        self.btn_scan.setEnabled(True)
        self.btn_quick_scan.setEnabled(True)
        self.btn_folders.setEnabled(True)
        self.btn_recalc.setEnabled(True)
        self.btn_settings.setEnabled(True)
        self.clusters_view.btn_recluster.setEnabled(True)
        self.photo_tagger.btn_save_photo.setEnabled(True)
        self.photo_tagger.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.btn_cancel.setVisible(False)
        self._refresh_status_stats()
        if self._recalc_pending:
            want_cluster = self._recalc_pending_cluster
            self._recalc_pending = False
            self._recalc_pending_cluster = False
            self._trigger_recalculate(also_cluster=want_cluster)

    def _on_worker_progress(self, current: int, total: int, message: str) -> None:
        self.status_msg.setText(message)
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(current, total))
        else:
            self.progress_bar.setRange(0, 0)

    def _on_worker_failed(self, error_msg: str) -> None:
        self._end_busy_worker()
        self.status_msg.setText("Task failed.")
        QMessageBox.critical(self, "Operation Failed", error_msg)

    def _cancel_active_worker(self) -> None:
        if self._active_worker is not None and hasattr(self._active_worker, "cancel"):
            self._active_worker.cancel()
            self.status_msg.setText("Cancelling...")

    def closeEvent(self, event) -> None:
        if self._tagger_window is not None:
            self._tagger_window.close()
        if self._active_worker is not None and self._active_worker.isRunning():
            if hasattr(self._active_worker, "cancel"):
                self._active_worker.cancel()
            self._active_worker.wait(5000)
        if self._recalc_worker is not None and self._recalc_worker.isRunning():
            self._recalc_worker.wait(3000)
        self.db.close()
        self.thumb_db.close()
        super().closeEvent(event)


def _resolve_resource(relative_name: str) -> Path:
    """Resolve bundled asset paths for both normal Python and PyInstaller .exe."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        cand = Path(sys._MEIPASS) / relative_name
        if cand.is_file():
            return cand
    return Path(__file__).resolve().parent / relative_name


def _default_data_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / ".cache"
    return Path(__file__).resolve().parent.parent / ".cache"


_CRASH_LOG_HANDLE = None


def _setup_diagnostic_logging(data_dir: Path) -> None:
    """
    Configure persistent rotating app.log + crash.log (preserving previous
    crash logs across restarts) and install Python, threading, and Qt
    exception/message hooks so sudden exits always leave a trace.
    """
    global _CRASH_LOG_HANDLE
    data_dir.mkdir(parents=True, exist_ok=True)
    app_log_path = data_dir / "app.log"
    crash_log_path = data_dir / "crash.log"
    prev_crash_path = data_dir / "crash.prev.log"

    # Preserve non-empty previous crash.log so relaunching never wipes evidence
    try:
        if crash_log_path.is_file() and crash_log_path.stat().st_size > 0:
            shutil.copy2(crash_log_path, prev_crash_path)
    except OSError:
        pass

    # Attach rotating file handler to root logger
    try:
        root_logger = logging.getLogger()
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        file_handler = RotatingFileHandler(
            str(app_log_path),
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(fmt)
        root_logger.addHandler(file_handler)
    except OSError:
        pass

    # Enable faulthandler into crash.log (append mode with timestamped header)
    try:
        _CRASH_LOG_HANDLE = open(crash_log_path, "a", encoding="utf-8")
        _CRASH_LOG_HANDLE.write(
            f"\n=== AI Face Tagger v{APP_VERSION} session started "
            f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} (PID {os.getpid()}) ===\n"
        )
        _CRASH_LOG_HANDLE.flush()
        faulthandler.enable(file=_CRASH_LOG_HANDLE, all_threads=True)
    except OSError:
        _CRASH_LOG_HANDLE = None

    def _write_crash_text(header: str, body: str) -> None:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        msg = f"\n[{stamp}] {header}\n{body}\n"
        logger.error("%s\n%s", header, body)
        if _CRASH_LOG_HANDLE is not None:
            try:
                _CRASH_LOG_HANDLE.write(msg)
                _CRASH_LOG_HANDLE.flush()
            except OSError:
                pass

    # Unhandled main-thread Python exceptions (including inside PyQt6 slots!)
    prev_excepthook = sys.excepthook

    def _excepthook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            prev_excepthook(exc_type, exc_value, exc_tb)
            return
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        _write_crash_text("UNHANDLED PYTHON EXCEPTION", tb_text)
        try:
            app_inst = QApplication.instance()
            if app_inst is not None and threading.current_thread() is threading.main_thread():
                QMessageBox.critical(
                    None,
                    "Unexpected Error",
                    f"An unexpected error occurred:\n\n{exc_type.__name__}: {exc_value}\n\n"
                    f"Full details were saved to:\n{app_log_path}",
                )
        except Exception:
            pass

    sys.excepthook = _excepthook

    # Unhandled background thread exceptions
    def _thread_excepthook(args) -> None:
        tb_text = "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        )
        tname = getattr(args.thread, "name", "unknown")
        _write_crash_text(f"UNHANDLED THREAD EXCEPTION ({tname})", tb_text)

    threading.excepthook = _thread_excepthook

    # Qt internal warning / critical / fatal messages
    def _qt_message_handler(msg_type, context, message) -> None:
        text = str(message)
        if msg_type == QtMsgType.QtFatalMsg:
            _write_crash_text("QT FATAL", text)
        elif msg_type == QtMsgType.QtCriticalMsg:
            _write_crash_text("QT CRITICAL", text)
        elif msg_type == QtMsgType.QtWarningMsg:
            logger.warning("[Qt] %s", text)

    qInstallMessageHandler(_qt_message_handler)
    logger.info("Session started (v%s, data_dir=%s)", APP_VERSION, data_dir)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=f"AI Face Tagger v{APP_VERSION} (Picasa-style PyQt6 Desktop App)"
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"AI Face Tagger {APP_VERSION}",
    )
    parser.add_argument(
        "--data-dir",
        type=str,
        default=str(_default_data_dir()),
        help="Directory for SQLite database and face thumbnail cache (default: ./.cache)",
    )
    parser.add_argument(
        "--probe-gpu",
        type=str,
        default="",
        help=argparse.SUPPRESS,
    )
    args, qt_args = parser.parse_known_args()

    # Internal isolated GPU probe mode when running as a compiled PyInstaller .exe
    if args.probe_gpu:
        from face_engine import run_inprocess_gpu_probe
        return run_inprocess_gpu_probe(args.probe_gpu)

    data_dir = Path(args.data_dir)
    _setup_diagnostic_logging(data_dir)

    app = QApplication([sys.argv[0], *qt_args])
    app.setStyle("Fusion")
    app.setStyleSheet(build_app_stylesheet(_resolve_resource("chevron_down.png")))

    icon_path = _resolve_resource("icon.ico")
    if not icon_path.is_file():
        icon_path = _resolve_resource("icon.png")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow(data_dir)
    if icon_path.is_file():
        window.setWindowIcon(QIcon(str(icon_path)))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
