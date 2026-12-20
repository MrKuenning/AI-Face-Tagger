"""
Face detection, thumbnail extraction, adaptive suggestion scoring, and
unassigned face clustering engine.

Uses InsightFace ('buffalo_l') via ONNX Runtime with automatic CUDA -> CPU
fallback, NumPy vectorized cosine similarity for instant suggestion updates,
and scikit-learn AgglomerativeClustering (cosine distance) for grouping
unnamed faces.
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import sys
import threading
import warnings
from dataclasses import dataclass
from pathlib import Path

warnings.filterwarnings("ignore", message=".*`estimate` is deprecated.*", category=FutureWarning)
from typing import Dict, List, Optional, Sequence, Set, Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS: Set[str] = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".tif",
    ".tiff",
}


@dataclass
class DetectedFace:
    bbox: Tuple[float, float, float, float]  # (x1, y1, x2, y2) in pixels
    det_score: float
    embedding: np.ndarray  # L2-normalized float32 (512,)


@dataclass
class ExistingFaceRegion:
    name: str
    cx: float  # normalized center X [0, 1]
    cy: float  # normalized center Y [0, 1]
    w: float   # normalized width [0, 1]
    h: float   # normalized height [0, 1]


def normalize_embedding(vec: np.ndarray) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm > 1e-12:
        arr = arr / norm
    return arr


def load_image_bgr_with_exif(photo_path: str | Path) -> Tuple[np.ndarray, int, int]:
    """
    Load an image respecting EXIF orientation so rotated phone photos
    align with how viewers and MWG face regions orient the image.

    Returns (bgr_image, width, height).
    """
    with Image.open(photo_path) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode != "RGB":
            img = img.convert("RGB")
        rgb = np.asarray(img, dtype=np.uint8)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    h, w = bgr.shape[:2]
    return bgr, w, h


def load_image_for_detection(
    photo_path: str | Path,
    max_dim: int = 1600,
) -> Tuple[np.ndarray, int, int, float, float]:
    """
    Fast EXIF-aware image loader for face detection.
    Uses libjpeg DCT draft() decoding on large JPEGs and downscales huge images
    to <= max_dim on the long edge (InsightFace buffalo_l resizes to 640x640
    internally), while returning the exact original (orig_w, orig_h) and
    (scale_x, scale_y) factors so stored face bounding boxes stay pixel-accurate.

    Returns (bgr_small, orig_w, orig_h, scale_x, scale_y).
    """
    with Image.open(photo_path) as img:
        raw_w, raw_h = img.size
        try:
            exif = img.getexif()
            orient = int(exif.get(274, 1)) if exif else 1
        except Exception:
            orient = 1
        if orient in (5, 6, 7, 8):
            orig_w, orig_h = raw_h, raw_w
        else:
            orig_w, orig_h = raw_w, raw_h

        if max(raw_w, raw_h) > max_dim:
            try:
                img.draft("RGB", (max_dim, max_dim))
            except Exception:
                pass

        img = ImageOps.exif_transpose(img)
        if img.mode != "RGB":
            img = img.convert("RGB")
        if max(img.size) > max_dim:
            img.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
        rgb = np.asarray(img, dtype=np.uint8)

    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    dec_h, dec_w = bgr.shape[:2]
    scale_x = float(orig_w) / float(max(1, dec_w))
    scale_y = float(orig_h) / float(max(1, dec_h))
    return bgr, orig_w, orig_h, scale_x, scale_y


def make_face_thumbnail_key(photo_path: str, face_index: int) -> str:
    """Return a stable thumbs.db key for a face crop."""
    path_hash = hashlib.sha1(photo_path.encode("utf-8", errors="ignore")).hexdigest()[:16]
    return f"db:{path_hash}_f{face_index}"


def encode_face_thumbnail_jpeg(
    image_bgr: np.ndarray,
    bbox: Tuple[float, float, float, float],
    thumb_size: int = 180,
    margin: float = 0.35,
    jpeg_quality: int = 88,
) -> bytes:
    """
    Extract a square, generously padded face crop (Picasa style) and encode
    it directly to JPEG bytes in memory (for fast storage in thumbs.db).
    """
    h, w = image_bgr.shape[:2]
    x1, y1, x2, y2 = bbox
    bw = max(1.0, x2 - x1)
    bh = max(1.0, y2 - y1)
    side = max(bw, bh) * (1.0 + 2.0 * margin)
    cx = (x1 + x2) * 0.5
    cy = (y1 + y2) * 0.5

    crop_x1 = max(0, int(round(cx - side * 0.5)))
    crop_y1 = max(0, int(round(cy - side * 0.5)))
    crop_x2 = min(w, int(round(cx + side * 0.5)))
    crop_y2 = min(h, int(round(cy + side * 0.5)))

    if crop_x2 <= crop_x1 or crop_y2 <= crop_y1:
        crop = image_bgr
    else:
        crop = image_bgr[crop_y1:crop_y2, crop_x1:crop_x2]

    # Pad to square if near an image edge so thumbnails never stretch
    ch, cw = crop.shape[:2]
    if ch != cw:
        max_dim = max(ch, cw)
        top = (max_dim - ch) // 2
        bottom = max_dim - ch - top
        left = (max_dim - cw) // 2
        right = max_dim - cw - left
        crop = cv2.copyMakeBorder(
            crop, top, bottom, left, right, cv2.BORDER_REPLICATE
        )

    interp = cv2.INTER_AREA if crop.shape[0] > thumb_size else cv2.INTER_LANCZOS4
    resized = cv2.resize(crop, (thumb_size, thumb_size), interpolation=interp)

    ok, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    return buf.tobytes() if ok else b""


def save_face_thumbnail(
    image_bgr: np.ndarray,
    bbox: Tuple[float, float, float, float],
    output_dir: Path,
    photo_path: str,
    face_index: int,
    thumb_size: int = 180,
    margin: float = 0.35,
) -> str:
    """Legacy disk-file helper (kept for compatibility)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    jpeg_bytes = encode_face_thumbnail_jpeg(image_bgr, bbox, thumb_size=thumb_size, margin=margin)
    path_hash = hashlib.sha1(photo_path.encode("utf-8", errors="ignore")).hexdigest()[:16]
    out_path = output_dir / f"{path_hash}_f{face_index}.jpg"
    out_path.write_bytes(jpeg_bytes)
    return str(out_path)


def compute_iou(
    box_a: Tuple[float, float, float, float],
    box_b: Tuple[float, float, float, float],
) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0.0 else 0.0


def match_existing_regions_to_faces(
    detected_faces: Sequence[DetectedFace],
    existing_regions: Sequence[ExistingFaceRegion],
    img_width: int,
    img_height: int,
    iou_threshold: float = 0.15,
) -> Dict[int, str]:
    """
    Match existing face regions (MWG / Windows WLPG / Picasa.ini) to newly
    detected faces using IoU and containment fallback (to handle larger
    head-and-shoulder boxes from Picasa or Windows Live Photo Gallery).
    Returns {detected_face_index: person_name}.
    """
    if not detected_faces or not existing_regions or img_width <= 0 or img_height <= 0:
        return {}

    region_boxes: List[Tuple[str, Tuple[float, float, float, float]]] = []
    for reg in existing_regions:
        if not reg.name.strip():
            continue
        rw = reg.w * img_width
        rh = reg.h * img_height
        cx = reg.cx * img_width
        cy = reg.cy * img_height
        box = (cx - rw * 0.5, cy - rh * 0.5, cx + rw * 0.5, cy + rh * 0.5)
        region_boxes.append((reg.name.strip(), box))

    pairs: List[Tuple[float, int, int]] = []
    for f_idx, face in enumerate(detected_faces):
        fx1, fy1, fx2, fy2 = face.bbox
        fcx = (fx1 + fx2) * 0.5
        fcy = (fy1 + fy2) * 0.5
        f_area = max(1.0, (fx2 - fx1) * (fy2 - fy1))

        for r_idx, (_, r_box) in enumerate(region_boxes):
            iou = compute_iou(face.bbox, r_box)
            if iou >= iou_threshold:
                pairs.append((iou, f_idx, r_idx))
                continue

            # Containment fallback for oversized head/shoulder boxes
            rx1, ry1, rx2, ry2 = r_box
            rcx = (rx1 + rx2) * 0.5
            rcy = (ry1 + ry2) * 0.5
            ix1 = max(fx1, rx1)
            iy1 = max(fy1, ry1)
            ix2 = min(fx2, rx2)
            iy2 = min(fy2, ry2)
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            r_area = max(1.0, (rx2 - rx1) * (ry2 - ry1))
            overlap_min = inter / min(f_area, r_area)

            face_in_region = (rx1 <= fcx <= rx2) and (ry1 <= fcy <= ry2)
            region_in_face = (fx1 <= rcx <= fx2) and (fy1 <= rcy <= fy2)
            if (face_in_region or region_in_face) and overlap_min >= 0.35:
                pairs.append((overlap_min * 0.5, f_idx, r_idx))

    pairs.sort(key=lambda t: t[0], reverse=True)
    matched_faces: Dict[int, str] = {}
    used_regions: Set[int] = set()
    for _, f_idx, r_idx in pairs:
        if f_idx in matched_faces or r_idx in used_regions:
            continue
        matched_faces[f_idx] = region_boxes[r_idx][0]
        used_regions.add(r_idx)
    return matched_faces


def match_ignored_regions_to_faces(
    detected_faces: Sequence[DetectedFace],
    ignored_regions: Sequence[Tuple[float, float, float, float]],
    img_width: int,
    img_height: int,
    iou_threshold: float = 0.25,
) -> Set[int]:
    """
    Match private XMP-aifacetagger:IgnoredRegions normalized (x1, y1, x2, y2)
    boxes to newly detected faces. Returns the set of detected_face indices
    that should be automatically marked as ignored.
    """
    if not detected_faces or not ignored_regions or img_width <= 0 or img_height <= 0:
        return set()

    ign_px = []
    for (x1, y1, x2, y2) in ignored_regions:
        if max(x1, y1, x2, y2) <= 1.0001:
            # Normalized (0-1) coordinates
            ign_px.append((x1 * img_width, y1 * img_height, x2 * img_width, y2 * img_height))
        else:
            # Legacy raw pixel coordinates written by early builds
            ign_px.append((x1, y1, x2, y2))
    matched: Set[int] = set()
    for f_idx, face in enumerate(detected_faces):
        fx1, fy1, fx2, fy2 = face.bbox
        fcx = (fx1 + fx2) * 0.5
        fcy = (fy1 + fy2) * 0.5
        f_area = max(1.0, (fx2 - fx1) * (fy2 - fy1))
        for r_box in ign_px:
            if compute_iou(face.bbox, r_box) >= iou_threshold:
                matched.add(f_idx)
                break
            rx1, ry1, rx2, ry2 = r_box
            rcx = (rx1 + rx2) * 0.5
            rcy = (ry1 + ry2) * 0.5
            ix1 = max(fx1, rx1)
            iy1 = max(fy1, ry1)
            ix2 = min(fx2, rx2)
            iy2 = min(fy2, ry2)
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            r_area = max(1.0, (rx2 - rx1) * (ry2 - ry1))
            overlap_min = inter / min(f_area, r_area)
            face_in_r = (rx1 <= fcx <= rx2) and (ry1 <= fcy <= ry2)
            r_in_face = (fx1 <= rcx <= fx2) and (fy1 <= rcy <= fy2)
            if (face_in_r or r_in_face) and overlap_min >= 0.40:
                matched.add(f_idx)
                break
    return matched


# Keep os.add_dll_directory() handles alive for the lifetime of the process
# (on Windows, Python removes the DLL directory as soon as the handle is GC'd!).
_DLL_DIR_HANDLES: List = []


def _register_nvidia_pip_dll_dirs() -> None:
    """
    Recursively locate all pip-installed NVIDIA CUDA / cuDNN DLL folders under
    site-packages/nvidia (handles both CUDA 12 nvidia/*/bin and CUDA 13
    nvidia/cu13/bin/x86_64 layouts) and register them safely on Windows.
    """
    if sys.platform != "win32":
        return

    dll_dirs: List[str] = []
    search_roots = [Path(sp) for sp in list(sys.path)]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        search_roots.insert(0, Path(sys._MEIPASS))

    for root in search_roots:
        nv_root = root / "nvidia"
        if not nv_root.is_dir():
            continue
        for dll in nv_root.rglob("*.dll"):
            d_str = str(dll.parent)
            if d_str not in dll_dirs:
                dll_dirs.append(d_str)
                if hasattr(os, "add_dll_directory"):
                    try:
                        _DLL_DIR_HANDLES.append(os.add_dll_directory(d_str))
                    except OSError:
                        pass

    if dll_dirs:
        cur_path = os.environ.get("PATH", "")
        missing_from_path = [d for d in dll_dirs if d not in cur_path]
        if missing_from_path:
            os.environ["PATH"] = os.pathsep.join(missing_from_path) + os.pathsep + cur_path


def run_inprocess_gpu_probe(
    provider_name: str,
    model_name: str = "buffalo_l",
    det_size: Tuple[int, int] = (640, 640),
) -> int:
    """Entry point used by --probe-gpu when running as a frozen PyInstaller .exe."""
    import faulthandler

    faulthandler.enable()
    _register_nvidia_pip_dll_dirs()
    import onnxruntime as ort

    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception:
            pass
    from insightface.app import FaceAnalysis

    kwargs: dict = {}
    if provider_name == "CUDAExecutionProvider":
        prov_spec = ("CUDAExecutionProvider", {"cudnn_conv_algo_search": "DEFAULT"})
    elif provider_name == "DmlExecutionProvider":
        opts = ort.SessionOptions()
        opts.enable_mem_pattern = False
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        kwargs["sess_options"] = opts
        prov_spec = "DmlExecutionProvider"
    else:
        prov_spec = provider_name

    app = FaceAnalysis(
        name=model_name,
        allowed_modules=["detection", "recognition"],
        providers=[prov_spec, "CPUExecutionProvider"],
        **kwargs,
    )
    app.prepare(ctx_id=0, det_size=det_size)
    img = np.zeros((160, 160, 3), dtype=np.uint8)
    app.get(img)
    provs = app.det_model.session.get_providers() if hasattr(app.det_model, "session") else []
    return 0 if provider_name in provs else 2


def _probe_gpu_provider_safe(provider_name: str, model_name: str, det_size: Tuple[int, int]) -> bool:
    """
    Test-initialize InsightFace with a GPU provider inside an isolated child
    process first. If a native CUDA/DirectML driver crash (segfault / abort)
    occurs, only the probe process exits and the main GUI stays alive and
    cleanly falls back instead of force-closing.
    """
    probe_code = f"""
import faulthandler
import os
import sys
from pathlib import Path
faulthandler.enable()

handles = []
if sys.platform == "win32":
    for sp in list(sys.path):
        nv = Path(sp) / "nvidia"
        if nv.is_dir():
            for dll in nv.rglob("*.dll"):
                d = str(dll.parent)
                if hasattr(os, "add_dll_directory"):
                    try:
                        handles.append(os.add_dll_directory(d))
                    except OSError:
                        pass
                if d not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")

import numpy as np
import onnxruntime as ort
print("[probe] stage=preload", flush=True)
if hasattr(ort, "preload_dlls"):
    try:
        ort.preload_dlls()
    except Exception as exc:
        print(f"[probe] preload_warn={{exc}}", flush=True)
from insightface.app import FaceAnalysis

prov = {provider_name!r}
kwargs = {{}}
if prov == "CUDAExecutionProvider":
    prov_spec = ("CUDAExecutionProvider", {{"cudnn_conv_algo_search": "DEFAULT"}})
elif prov == "DmlExecutionProvider":
    opts = ort.SessionOptions()
    opts.enable_mem_pattern = False
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    kwargs["sess_options"] = opts
    prov_spec = "DmlExecutionProvider"
else:
    prov_spec = prov

print("[probe] stage=FaceAnalysis", flush=True)
app = FaceAnalysis(
    name={model_name!r},
    allowed_modules=["detection", "recognition"],
    providers=[prov_spec, "CPUExecutionProvider"],
    **kwargs,
)
print("[probe] stage=prepare", flush=True)
app.prepare(ctx_id=0, det_size={det_size!r})
print("[probe] stage=infer", flush=True)
img = np.zeros((160, 160, 3), dtype=np.uint8)
app.get(img)
provs = app.det_model.session.get_providers() if hasattr(app.det_model, "session") else []
print(f"[probe] stage=done provs={{provs}}", flush=True)
sys.exit(0 if prov in provs else 2)
"""
    kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 45,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    cmd = (
        [sys.executable, "--probe-gpu", provider_name]
        if getattr(sys, "frozen", False)
        else [sys.executable, "-c", probe_code]
    )
    try:
        proc = subprocess.run(cmd, **kwargs)
        if proc.returncode == 0:
            return True
        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        logger.warning(
            "GPU probe for %s failed (exit code %s):\n%s",
            provider_name,
            proc.returncode,
            combined[-1000:],
        )
        return False
    except Exception as exc:
        logger.warning("GPU probe for %s errored: %s", provider_name, exc)
        return False


class FaceEngine:
    """
    InsightFace ('buffalo_l') wrapper with lazy loading and automatic
    CUDA GPU -> CPU execution provider fallback.
    """

    def __init__(self, model_name: str = "buffalo_l", det_size: Tuple[int, int] = (640, 640)) -> None:
        self.model_name = model_name
        self.det_size = det_size
        self._app = None
        self._load_lock = threading.Lock()
        self.active_provider: str = "Not initialized"

    def ensure_loaded(self) -> None:
        if self._app is not None:
            return
        with self._load_lock:
            if self._app is not None:
                return
            self._ensure_loaded_locked()

    def _ensure_loaded_locked(self) -> None:

        try:
            import onnxruntime as ort
            from insightface.app import FaceAnalysis
        except ImportError as exc:
            raise RuntimeError(
                "Missing face recognition dependencies. Please install "
                "'insightface' and 'onnxruntime' (or 'onnxruntime-gpu').\n"
                f"Original error: {exc}"
            ) from exc

        if not hasattr(ort, "InferenceSession"):
            raise RuntimeError(
                "ONNX Runtime is installed in a broken/conflicting state "
                "(missing InferenceSession). This usually happens if both "
                "'onnxruntime' and 'onnxruntime-gpu' were installed together.\n\n"
                "Fix: Run install.bat again, or run:\n"
                "  pip uninstall -y onnxruntime onnxruntime-gpu\n"
                "  pip install --force-reinstall onnxruntime"
            )

        # Register pip-installed NVIDIA CUDA/cuDNN DLL folders (CUDA 12 or 13)
        _register_nvidia_pip_dll_dirs()
        if hasattr(ort, "preload_dlls"):
            try:
                ort.preload_dlls()
            except Exception as exc:
                logger.debug("onnxruntime.preload_dlls() skipped: %s", exc)

        available = ort.get_available_providers()
        use_cuda = "CUDAExecutionProvider" in available
        use_dml = "DmlExecutionProvider" in available

        # Only load detection + recognition (skips unused 2d106det, 1k3d68, genderage
        # models — 2-3x faster and prevents DirectML VRAM exhaustion).
        modules = ["detection", "recognition"]

        if use_cuda and _probe_gpu_provider_safe("CUDAExecutionProvider", self.model_name, self.det_size):
            try:
                app = FaceAnalysis(
                    name=self.model_name,
                    allowed_modules=modules,
                    providers=[
                        ("CUDAExecutionProvider", {"cudnn_conv_algo_search": "DEFAULT"}),
                        "CPUExecutionProvider",
                    ],
                )
                app.prepare(ctx_id=0, det_size=self.det_size)
                provs = (
                    app.det_model.session.get_providers()
                    if hasattr(app, "det_model") and hasattr(app.det_model, "session")
                    else []
                )
                if "CUDAExecutionProvider" in provs:
                    self._app = app
                    self.active_provider = "CUDA GPU"
                    logger.info("InsightFace loaded with CUDAExecutionProvider.")
                    return
                logger.warning("CUDA session fell back to %s; trying next provider.", provs)
            except Exception as exc:
                logger.warning("CUDA initialization failed, trying next provider: %s", exc)

        if use_dml and _probe_gpu_provider_safe("DmlExecutionProvider", self.model_name, self.det_size):
            try:
                dml_opts = ort.SessionOptions()
                dml_opts.enable_mem_pattern = False
                dml_opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
                app = FaceAnalysis(
                    name=self.model_name,
                    allowed_modules=modules,
                    providers=["DmlExecutionProvider", "CPUExecutionProvider"],
                    sess_options=dml_opts,
                )
                app.prepare(ctx_id=0, det_size=self.det_size)
                provs = (
                    app.det_model.session.get_providers()
                    if hasattr(app, "det_model") and hasattr(app.det_model, "session")
                    else []
                )
                if "DmlExecutionProvider" in provs:
                    self._app = app
                    self.active_provider = "DirectML GPU"
                    logger.info("InsightFace loaded with DmlExecutionProvider.")
                    return
                logger.warning("DirectML session fell back to %s; falling back to CPU.", provs)
            except Exception as exc:
                logger.warning("DirectML initialization failed, falling back to CPU: %s", exc)

        app = FaceAnalysis(
            name=self.model_name,
            allowed_modules=modules,
            providers=["CPUExecutionProvider"],
        )
        app.prepare(ctx_id=-1, det_size=self.det_size)
        self._app = app
        self.active_provider = "CPU"
        logger.info("InsightFace loaded with CPUExecutionProvider.")

    def detect_faces(
        self,
        image_bgr: np.ndarray,
        min_det_score: float = 0.50,
    ) -> List[DetectedFace]:
        """Detect all faces in a BGR image and return bounding boxes + 512-D embeddings."""
        self.ensure_loaded()
        assert self._app is not None

        h, w = image_bgr.shape[:2]
        raw_faces = self._app.get(image_bgr)
        results: List[DetectedFace] = []
        for rf in raw_faces:
            score = float(getattr(rf, "det_score", 1.0))
            if score < min_det_score:
                continue
            emb = getattr(rf, "normed_embedding", None)
            if emb is None:
                emb = getattr(rf, "embedding", None)
            if emb is None:
                continue

            x1, y1, x2, y2 = [float(v) for v in rf.bbox[:4]]
            x1 = max(0.0, min(float(w), x1))
            y1 = max(0.0, min(float(h), y1))
            x2 = max(0.0, min(float(w), x2))
            y2 = max(0.0, min(float(h), y2))
            if x2 - x1 < 4.0 or y2 - y1 < 4.0:
                continue

            results.append(
                DetectedFace(
                    bbox=(x1, y1, x2, y2),
                    det_score=score,
                    embedding=normalize_embedding(emb),
                )
            )
        return results


class SuggestionEngine:
    """
    Adaptive, zero-retraining suggestion engine using NumPy cosine similarity.

    Hybrid score per (unassigned face, person):
        score = max_weight * max_similarity + topk_weight * mean(top_k similarities)
    where k = min(3, num_confirmed_for_person).
    """

    def __init__(
        self,
        max_weight: float = 0.65,
        topk_weight: float = 0.35,
        top_k: int = 3,
    ) -> None:
        self.max_weight = max_weight
        self.topk_weight = topk_weight
        self.top_k = top_k

    def compute_ranked_matches_for_face(
        self,
        face_id: int,
        face_embedding: np.ndarray,
        confirmed_by_person: Dict[int, np.ndarray],
        rejections: Set[Tuple[int, int]],
        top_n: int = 8,
    ) -> List[Tuple[int, float]]:
        """
        Compute ranked (person_id, hybrid_score) contenders for a single face,
        sorted highest similarity first (even below the auto-suggestion threshold).
        """
        if not confirmed_by_person or face_embedding.size == 0:
            return []
        u_norm = float(np.linalg.norm(face_embedding))
        if u_norm < 1e-6:
            return []
        u = (face_embedding.reshape(-1) / u_norm).astype(np.float32)

        scored: List[Tuple[int, float]] = []
        for person_id, conf_mat in confirmed_by_person.items():
            if conf_mat.size == 0 or (face_id, person_id) in rejections:
                continue
            p_norms = np.linalg.norm(conf_mat, axis=1, keepdims=True)
            p_norms = np.where(p_norms > 1e-12, p_norms, 1.0)
            C = (conf_mat / p_norms).astype(np.float32, copy=False)

            sims = C @ u
            m = sims.shape[0]
            max_sim = float(np.max(sims))
            if m == 1:
                hybrid = max_sim
            elif m >= 5:
                # Outlier-resistant scoring for well-known people: require agreement
                # across top-5 faces so one blurry/side-profile photo cannot dominate.
                top5_vals = np.partition(sims, m - 5)[-5:]
                hybrid = float(0.30 * max_sim + 0.70 * float(np.mean(top5_vals)))
            elif m <= self.top_k:
                hybrid = float(self.max_weight * max_sim + self.topk_weight * float(np.mean(sims)))
            else:
                top_k_vals = np.partition(sims, m - self.top_k)[-self.top_k :]
                hybrid = float(self.max_weight * max_sim + self.topk_weight * float(np.mean(top_k_vals)))
            scored.append((person_id, max(0.0, hybrid)))

        scored.sort(key=lambda t: t[1], reverse=True)
        return scored[:top_n]

    def compute_suggestions(
        self,
        candidate_face_ids: Sequence[int],
        candidate_embeddings: np.ndarray,
        confirmed_by_person: Dict[int, np.ndarray],
        rejections: Set[Tuple[int, int]],
        threshold: float = 0.55,
    ) -> Dict[int, Tuple[int, float]]:
        """
        Compute the best suggested person for each unassigned face above threshold.

        Returns {face_id: (best_person_id, hybrid_score)}.
        """
        n_candidates = len(candidate_face_ids)
        if n_candidates == 0 or not confirmed_by_person:
            return {}

        # Ensure L2 normalization for exact cosine similarity via dot product
        cand_norms = np.linalg.norm(candidate_embeddings, axis=1, keepdims=True)
        cand_norms = np.where(cand_norms > 1e-12, cand_norms, 1.0)
        U = (candidate_embeddings / cand_norms).astype(np.float32, copy=False)

        best_person = np.full(n_candidates, -1, dtype=np.int64)
        best_score = np.full(n_candidates, -1.0, dtype=np.float32)

        # Build fast lookup from face_id -> candidate index for rejection masking
        id_to_idx: Dict[int, int] = {fid: idx for idx, fid in enumerate(candidate_face_ids)}
        rejected_by_person: Dict[int, List[int]] = {}
        for fid, pid in rejections:
            idx = id_to_idx.get(fid)
            if idx is not None:
                rejected_by_person.setdefault(pid, []).append(idx)

        # Pre-normalize each person's reference matrix once
        prepared_people: List[Tuple[int, np.ndarray, int]] = []
        for person_id, conf_mat in confirmed_by_person.items():
            if conf_mat.size == 0:
                continue
            p_norms = np.linalg.norm(conf_mat, axis=1, keepdims=True)
            p_norms = np.where(p_norms > 1e-12, p_norms, 1.0)
            C = (conf_mat / p_norms).astype(np.float32, copy=False)
            prepared_people.append((person_id, C.T, C.shape[0]))

        # Candidate batch outer loop keeps U_batch hot in L2/L3 cache and
        # prevents multi-GB allocations on 100k+ face libraries.
        batch_size = 2048
        for start in range(0, n_candidates, batch_size):
            end = min(n_candidates, start + batch_size)
            U_batch = U[start:end]
            b_score = best_score[start:end]
            b_person = best_person[start:end]

            for person_id, C_T, m in prepared_people:
                sim_batch = U_batch @ C_T
                max_sim = np.max(sim_batch, axis=1)
                if m == 1:
                    hybrid = max_sim
                elif m >= 5:
                    # Outlier-resistant scoring for well-known people (top-5 consensus)
                    top5_vals = np.partition(sim_batch, m - 5, axis=1)[:, -5:]
                    hybrid = (0.30 * max_sim + 0.70 * np.mean(top5_vals, axis=1)).astype(
                        np.float32, copy=False
                    )
                elif m <= self.top_k:
                    hybrid = (
                        self.max_weight * max_sim + self.topk_weight * np.mean(sim_batch, axis=1)
                    ).astype(np.float32, copy=False)
                else:
                    top_k_vals = np.partition(sim_batch, m - self.top_k, axis=1)[:, -self.top_k :]
                    hybrid = (
                        self.max_weight * max_sim + self.topk_weight * np.mean(top_k_vals, axis=1)
                    ).astype(np.float32, copy=False)

                rej_indices = rejected_by_person.get(person_id)
                if rej_indices:
                    local_rej = [r - start for r in rej_indices if start <= r < end]
                    if local_rej:
                        hybrid = hybrid.copy()
                        hybrid[local_rej] = -2.0

                better = (hybrid >= threshold) & (hybrid > b_score)
                if np.any(better):
                    b_score[better] = hybrid[better]
                    b_person[better] = person_id

        matched_indices = np.flatnonzero(best_person >= 0)
        return {
            int(candidate_face_ids[idx]): (int(best_person[idx]), float(best_score[idx]))
            for idx in matched_indices
        }


class ClusteringEngine:
    """
    Clusters unassigned face embeddings into similar-looking groups using
    scikit-learn AgglomerativeClustering (or DBSCAN) with cosine distance.
    """

    def cluster_faces(
        self,
        face_ids: Sequence[int],
        embeddings: np.ndarray,
        distance_threshold: float = 0.45,
        method: str = "agglomerative",
    ) -> Dict[int, int]:
        """
        Group face_ids by cosine distance.
        Returns {face_id: cluster_id} where multi-face clusters have cluster_id >= 0
        and singletons get unique negative IDs or their own cluster ID.
        """
        n = len(face_ids)
        if n == 0:
            return {}
        if n == 1:
            return {int(face_ids[0]): 0}

        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        norms = np.where(norms > 1e-12, norms, 1.0)
        X = (embeddings / norms).astype(np.float32, copy=False)

        # For huge unassigned libraries (>12,000), AgglomerativeClustering's O(N^2)
        # distance matrix would use too much RAM, and brute-force DBSCAN chains
        # distinct people together. Use our fast preallocated centroid clusterer.
        if n > 12000 and method == "agglomerative":
            labels = self._numpy_greedy_cluster(X, distance_threshold=distance_threshold)
            return {int(fid): int(lbl) for fid, lbl in zip(face_ids, labels)}

        try:
            if method == "dbscan":
                from sklearn.cluster import DBSCAN

                model = DBSCAN(eps=distance_threshold, min_samples=2, metric="cosine")
                labels = model.fit_predict(X)
            else:
                from sklearn.cluster import AgglomerativeClustering

                try:
                    model = AgglomerativeClustering(
                        n_clusters=None,
                        metric="cosine",
                        linkage="average",
                        distance_threshold=distance_threshold,
                    )
                except TypeError:
                    # Compatibility with scikit-learn < 1.2
                    model = AgglomerativeClustering(
                        n_clusters=None,
                        affinity="cosine",
                        linkage="average",
                        distance_threshold=distance_threshold,
                    )
                labels = model.fit_predict(X)
        except ImportError:
            logger.warning(
                "scikit-learn not installed; using built-in NumPy cosine clustering fallback."
            )
            labels = self._numpy_greedy_cluster(X, distance_threshold=distance_threshold)

        return {int(fid): int(lbl) for fid, lbl in zip(face_ids, labels)}

    @staticmethod
    def _numpy_greedy_cluster(X: np.ndarray, distance_threshold: float) -> np.ndarray:
        """
        Fast preallocated centroid-based cosine clustering.
        Uses a contiguous growing float32 buffer to avoid O(N^2) np.vstack copies.
        """
        sim_threshold = 1.0 - distance_threshold
        n, dim = X.shape
        cap = min(max(256, n // 8), n)
        c_mat = np.empty((cap, dim), dtype=np.float32)
        counts = np.zeros(cap, dtype=np.int32)
        n_clusters = 0
        labels = np.empty(n, dtype=np.int32)

        for i in range(n):
            vec = X[i]
            if n_clusters == 0:
                c_mat[0] = vec
                counts[0] = 1
                labels[i] = 0
                n_clusters = 1
                continue

            sims = c_mat[:n_clusters] @ vec
            best_c = int(np.argmax(sims))
            if float(sims[best_c]) >= sim_threshold:
                labels[i] = best_c
                cnt = int(counts[best_c])
                new_c = (c_mat[best_c] * cnt + vec) / (cnt + 1)
                norm = float(np.linalg.norm(new_c))
                c_mat[best_c] = new_c / norm if norm > 1e-12 else new_c
                counts[best_c] = cnt + 1
            else:
                if n_clusters >= cap:
                    new_cap = min(n, cap * 2)
                    new_mat = np.empty((new_cap, dim), dtype=np.float32)
                    new_mat[:n_clusters] = c_mat[:n_clusters]
                    new_counts = np.zeros(new_cap, dtype=np.int32)
                    new_counts[:n_clusters] = counts[:n_clusters]
                    c_mat = new_mat
                    counts = new_counts
                    cap = new_cap
                c_mat[n_clusters] = vec
                counts[n_clusters] = 1
                labels[i] = n_clusters
                n_clusters += 1

        return labels
