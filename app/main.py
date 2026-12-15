"""
Main entry point, QThread background workers, and MainWindow controller
for the Picasa-style AI Face Tagger desktop application.
"""

from __future__ import annotations

import argparse
import faulthandler
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import List, Optional, Sequence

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

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QDragEnterEvent, QDropEvent, QIcon
from PyQt6.QtWidgets import (
    QApplication,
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
    FaceEngine,
    SuggestionEngine,
    encode_face_thumbnail_jpeg,
    load_image_bgr_with_exif,
    make_face_thumbnail_key,
    match_existing_regions_to_faces,
)
from metadata_writer import (
    BatchWriteResult,
    PhotoWriteTask,
    find_exiftool,
    read_existing_metadata_batch,
    write_metadata_batch,
)
from ui_widgets import (
    APP_STYLESHEET,
    AssignPersonDialog,
    FaceGridView,
    FoldersDialog,
    MergePeopleDialog,
    PeopleSidebarWidget,
    PersonDetailWidget,
    PhotoPreviewDialog,
    PhotosBrowserWidget,
    ThumbnailCache,
    UnnamedClustersWidget,
)

APP_VERSION = "1.1"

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

            def _consider_file(raw_path: str) -> None:
                nonlocal skipped
                ext = os.path.splitext(raw_path)[1].lower()
                if ext not in SUPPORTED_EXTENSIONS:
                    return
                full_path = os.path.normpath(os.path.abspath(raw_path))
                if full_path in seen_paths or not os.path.isfile(full_path):
                    return
                if self.exclude_patterns and path_matches_exclude(full_path, self.exclude_patterns):
                    return
                seen_paths.add(full_path)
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

            # Read existing metadata (MWG regions + keywords) in batches via ExifTool
            self.progress.emit(0, total, f"Reading existing metadata from {total} photos...")
            existing_meta = read_existing_metadata_batch([p for p, _, _ in to_scan], chunk_size=150)

            scanned_count = 0
            total_faces_found = 0
            errors = 0

            for idx, (photo_path, file_size, mtime) in enumerate(to_scan):
                if self.is_cancelled():
                    break

                self.progress.emit(
                    idx + 1,
                    total,
                    f"Scanning ({idx + 1}/{total}): {os.path.basename(photo_path)}",
                )
                try:
                    img_bgr, width, height = load_image_bgr_with_exif(photo_path)
                    detected = self.face_engine.detect_faces(img_bgr)

                    meta = existing_meta.get(photo_path)
                    matched_names = {}
                    existing_kw: List[str] = []
                    existing_ppl: List[str] = []
                    if meta is not None:
                        existing_kw = meta.keywords
                        existing_ppl = meta.people
                        if meta.regions and detected:
                            matched_names = match_existing_regions_to_faces(
                                detected, meta.regions, width, height
                            )

                    faces_payload = []
                    thumbs_batch = []
                    for f_idx, det in enumerate(detected):
                        thumb_key = make_face_thumbnail_key(photo_path, f_idx)
                        jpeg_bytes = encode_face_thumbnail_jpeg(img_bgr, det.bbox)
                        if jpeg_bytes:
                            thumbs_batch.append((thumb_key, jpeg_bytes))
                        faces_payload.append(
                            {
                                "bbox": det.bbox,
                                "det_score": det.det_score,
                                "thumbnail_path": thumb_key,
                                "embedding": det.embedding,
                                "person_name": matched_names.get(f_idx),
                            }
                        )

                    if thumbs_batch:
                        self.thumb_db.put_many(thumbs_batch)

                    self.db.upsert_photo_with_faces(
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
                    scanned_count += 1
                    total_faces_found += len(faces_payload)
                except Exception as exc:
                    errors += 1
                    logger.warning("Failed to scan %s: %s", photo_path, exc)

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
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.exiftool_path = exiftool_path
        self.chunk_size = chunk_size
        self.photos_to_write = list(photos_to_write) if photos_to_write is not None else None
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
                confirmed = self.db.get_confirmed_faces_for_photo(photo.id)
                tasks.append(PhotoWriteTask(photo=photo, confirmed_faces=confirmed))

            result: BatchWriteResult = write_metadata_batch(
                tasks,
                exiftool_path=self.exiftool_path,
                chunk_size=self.chunk_size,
                progress_cb=lambda cur, tot, msg: self.progress.emit(cur, tot, msg),
                cancel_check=self._cancel_event.is_set,
            )

            if result.succeeded:
                self.db.mark_photos_clean(result.succeeded)

            self.finished_result.emit(result)
        except Exception as exc:
            logger.exception("MetadataWriteWorker failed")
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


def _run_clustering_sync(db: FaceDatabase, distance_threshold: float) -> int:
    cand_ids, cand_mat = db.get_candidate_unassigned_embeddings()
    engine = ClusteringEngine()
    cluster_map = engine.cluster_faces(
        face_ids=cand_ids,
        embeddings=cand_mat,
        distance_threshold=distance_threshold,
    )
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
        self._current_view: str = "clusters"  # "clusters", "person", "unassigned", "ignored"
        self._selected_person_id: Optional[int] = None

        # Persisted settings
        self.confidence_threshold = float(self.db.get_setting("confidence_threshold", "0.55"))
        self.cluster_distance = float(self.db.get_setting("cluster_distance", "0.45"))
        self.people_sort_mode = self.db.get_setting("people_sort_mode", "suggested_desc")
        self.cluster_sort_mode = self.db.get_setting("cluster_sort_mode", "guess_desc")
        self.unnamed_thumb_size = int(self.db.get_setting("unnamed_thumb_size", "110"))
        self.exclude_patterns_raw = self.db.get_setting(
            "exclude_patterns", DEFAULT_EXCLUDE_PATTERNS
        )

        self._threshold_debounce = QTimer(self)
        self._threshold_debounce.setSingleShot(True)
        self._threshold_debounce.setInterval(250)
        self._threshold_debounce.timeout.connect(self._trigger_recalculate)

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

        thresh_title = QLabel("  Suggestion Threshold: ")
        toolbar.addWidget(thresh_title)

        self.thresh_slider = QSlider(Qt.Orientation.Horizontal)
        self.thresh_slider.setRange(35, 85)  # 0.35 .. 0.85
        self.thresh_slider.setValue(int(round(self.confidence_threshold * 100)))
        self.thresh_slider.setFixedWidth(140)
        self.thresh_slider.valueChanged.connect(self._on_threshold_changed)
        toolbar.addWidget(self.thresh_slider)

        self.thresh_label = QLabel(f" {self.confidence_threshold:.2f} ")
        self.thresh_label.setFixedWidth(44)
        self.thresh_label.setStyleSheet("font-weight: 600; color: #7FB0FF;")
        toolbar.addWidget(self.thresh_label)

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
        self.clusters_view.dist_slider.setValue(int(round(self.cluster_distance * 100)))
        self.clusters_view.set_thumb_size(self.unnamed_thumb_size, rebuild=False)
        self.clusters_view.set_sort_mode(self.cluster_sort_mode)
        self.clusters_view.recluster_requested.connect(self._on_recluster_requested)
        self.clusters_view.tag_cluster_requested.connect(self._on_tag_faces_by_name)
        self.clusters_view.ignore_cluster_requested.connect(self._on_ignore_faces)
        self.clusters_view.preview_face_requested.connect(self._open_photo_preview)
        self.clusters_view.assign_single_requested.connect(self._prompt_assign_faces)
        self.clusters_view.sort_mode_changed.connect(self._on_cluster_sort_changed)
        self.clusters_view.inspect_grid.face_assign_requested.connect(self._prompt_assign_faces)
        self.clusters_view.inspect_grid.face_ignore_requested.connect(self._on_ignore_faces)
        self.stack.addWidget(self.clusters_view)

        # Page 1: Person Detail View
        self.person_view = PersonDetailWidget(self.thumb_cache)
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

        # Wire suggestions grid signals
        sg = self.person_view.suggestions_grid
        sg.face_preview_requested.connect(self._open_photo_preview)
        sg.face_confirm_requested.connect(self._on_confirm_suggested_faces)
        sg.face_reject_requested.connect(self._on_reject_suggested_faces)
        sg.face_assign_requested.connect(self._prompt_assign_faces)
        sg.face_ignore_requested.connect(self._on_ignore_faces)
        self.stack.addWidget(self.person_view)

        # Page 2: All Unassigned Faces
        unassigned_page = QWidget()
        ul = QVBoxLayout(unassigned_page)
        ul.setContentsMargins(16, 14, 16, 10)
        u_bar = QHBoxLayout()
        u_title = QLabel("All Unassigned Faces")
        u_title.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF;")
        u_bar.addWidget(u_title)
        u_bar.addStretch(1)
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

        self.unassigned_grid = FaceGridView(self.thumb_cache)
        self.unassigned_grid.set_thumb_size(self.unnamed_thumb_size)
        self.unassigned_grid.face_preview_requested.connect(self._open_photo_preview)
        self.unassigned_grid.face_assign_requested.connect(self._prompt_assign_faces)
        self.unassigned_grid.face_ignore_requested.connect(self._on_ignore_faces)
        ul.addWidget(self.unassigned_grid, 1)
        self.stack.addWidget(unassigned_page)

        # Page 3: Ignored Faces
        ignored_page = QWidget()
        il = QVBoxLayout(ignored_page)
        il.setContentsMargins(16, 14, 16, 10)
        i_bar = QHBoxLayout()
        i_title = QLabel("Ignored Faces")
        i_title.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF;")
        i_bar.addWidget(i_title)
        i_bar.addStretch(1)
        btn_i_restore = QPushButton("Restore Selected to Unassigned")
        btn_i_restore.setProperty("accent", "primary")
        btn_i_restore.clicked.connect(
            lambda: self._on_restore_ignored(self.ignored_grid.selected_face_ids())
        )
        i_bar.addWidget(btn_i_restore)
        il.addLayout(i_bar)

        self.ignored_grid = FaceGridView(self.thumb_cache, ignored_mode=True)
        self.ignored_grid.set_thumb_size(self.unnamed_thumb_size)
        self.ignored_grid.face_preview_requested.connect(self._open_photo_preview)
        self.ignored_grid.face_assign_requested.connect(self._prompt_assign_faces)
        self.ignored_grid.face_restore_requested.connect(self._on_restore_ignored)
        il.addWidget(self.ignored_grid, 1)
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

        exif_ok = "ExifTool: Ready" if find_exiftool() else "ExifTool: Missing"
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
        self._refresh_sidebar()
        self._refresh_status_stats()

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
        elif self._current_view == "clusters":
            clusters = self.db.get_unnamed_clusters()
            all_cluster_faces = [f for _, flist in clusters for f in flist]
            self._attach_best_guesses(all_cluster_faces)
            names = [p.name for p in self.db.get_people_summary()]
            self.clusters_view.set_clusters(clusters, names)
            self.stack.setCurrentIndex(0)
        elif self._current_view == "unassigned":
            unassigned_faces = self.db.get_unassigned_faces(include_suggested=True)
            self._attach_best_guesses(unassigned_faces)
            self.unassigned_grid.set_faces(unassigned_faces)
            self.stack.setCurrentIndex(2)
        elif self._current_view == "ignored":
            self.ignored_grid.set_faces(self.db.get_ignored_faces())
            self.stack.setCurrentIndex(3)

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

    def _refresh_sidebar(self, search_text: Optional[str] = None) -> None:
        query = self.sidebar.search_input.text() if search_text is None else search_text
        people = self.db.get_people_summary(query, sort_by=self.people_sort_mode)
        stats = self.db.get_library_stats()
        self.sidebar.update_counts(stats["unassigned"], stats["ignored"], stats["photos"])
        self.sidebar.set_people(people, self._selected_person_id)

    def _on_people_sort_changed(self, sort_mode: str) -> None:
        self.people_sort_mode = sort_mode
        self.db.set_setting("people_sort_mode", sort_mode)
        self._refresh_sidebar()

    def _on_cluster_sort_changed(self, sort_mode: str) -> None:
        self.cluster_sort_mode = sort_mode
        self.db.set_setting("cluster_sort_mode", sort_mode)

    def _on_global_thumb_slider_moved(self, size_px: int) -> None:
        self.unnamed_thumb_size = size_px
        self.global_thumb_label.setText(f" {size_px}px ")
        # Update all virtualized QListView grids immediately while dragging
        self.photos_view.set_thumb_size(size_px)
        self.person_view.set_thumb_size(size_px)
        self.unassigned_grid.set_thumb_size(size_px)
        self.ignored_grid.set_thumb_size(size_px)
        if not self.global_thumb_slider.isSliderDown():
            self.db.set_setting("unnamed_thumb_size", str(size_px))
            self.clusters_view.set_thumb_size(size_px, rebuild=True)

    def _on_global_thumb_slider_released(self) -> None:
        size_px = self.global_thumb_slider.value()
        self.unnamed_thumb_size = size_px
        self.db.set_setting("unnamed_thumb_size", str(size_px))
        self.clusters_view.set_thumb_size(size_px, rebuild=True)

    def _refresh_status_stats(self) -> None:
        stats = self.db.get_library_stats()
        self.stats_label.setText(
            f"Photos: {stats['photos']}  |  People: {stats['people']}  |  "
            f"Confirmed: {stats['confirmed']}  |  Suggestions: {stats['suggested']}"
        )
        dirty = stats["dirty"]
        self.btn_save_tags.setText(f"Save Pending Tags to Photos ({dirty})")
        self.btn_save_tags.setEnabled(dirty > 0 and self._active_worker is None)

    def _show_all_photos(self) -> None:
        self._current_view = "photos"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_unnamed_clusters(self) -> None:
        self._current_view = "clusters"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_all_unassigned(self) -> None:
        self._current_view = "unassigned"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_ignored_faces(self) -> None:
        self._current_view = "ignored"
        self._selected_person_id = None
        self._refresh_all_views()

    def _show_person(self, person_id: int) -> None:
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
            folders = self.db.get_folders()
            if not folders:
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
        exif_ok = "ExifTool: Ready" if find_exiftool() else "ExifTool: Missing"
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

    def _on_threshold_changed(self, slider_val: int) -> None:
        self.confidence_threshold = slider_val / 100.0
        self.thresh_label.setText(f" {self.confidence_threshold:.2f} ")
        self.db.set_setting("confidence_threshold", f"{self.confidence_threshold:.4f}")
        self._threshold_debounce.start()

    def _on_recluster_requested(self, distance: float) -> None:
        self.cluster_distance = distance
        self.db.set_setting("cluster_distance", f"{distance:.4f}")
        self._trigger_recalculate(also_cluster=True)

    def _trigger_recalculate(self, also_cluster: bool = False) -> None:
        if self._recalc_worker is not None and self._recalc_worker.isRunning():
            self._recalc_pending = True
            return
        self._recalc_pending = False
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
        self._recalc_worker = worker
        worker.start()

    def _on_recalc_finished(self, suggestion_count: int) -> None:
        self._refresh_all_views()
        self.status_msg.setText(
            f"Suggestions updated ({suggestion_count} pending above {int(round(self.confidence_threshold * 100))}%)."
        )
        if self._recalc_pending:
            self._trigger_recalculate(also_cluster=False)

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

    def _on_tag_faces_by_name(self, face_ids: List[int], person_name: str) -> None:
        clean = person_name.strip()
        if not face_ids or not clean:
            return
        person_id = self.db.get_or_create_person(clean)
        self.db.confirm_faces(face_ids, person_id)
        self._refresh_all_views()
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
        self.db.ignore_faces(face_ids)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=False)

    def _on_restore_ignored(self, face_ids: List[int]) -> None:
        if not face_ids:
            return
        self.db.restore_ignored_faces(face_ids)
        self._refresh_all_views()
        self._trigger_recalculate(also_cluster=True)

    def _on_set_person_avatar(self, face_id: int) -> None:
        if self._selected_person_id is not None:
            self.db.set_person_cover(self._selected_person_id, face_id)
            self._refresh_all_views()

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

    def _open_photo_browser_dialog(
        self,
        photo_list: list,
        start_index: int,
        active_face_id: Optional[int] = None,
    ) -> None:
        if not photo_list:
            return
        dlg = PhotoPreviewDialog(
            photo_list=photo_list,
            start_index=start_index,
            get_faces_cb=self._get_photo_faces_with_best_guesses,
            get_people_names_cb=lambda: [p.name for p in self.db.get_people_summary()],
            active_face_id=active_face_id,
            add_manual_face_cb=self._create_manual_face,
            get_ranked_candidates_cb=self._get_ranked_candidates_for_face,
            thumb_cache=self.thumb_cache,
            parent=self,
        )
        dlg.assign_face_requested.connect(
            lambda fid, pname: self._on_tag_faces_by_name([fid], pname)
        )
        dlg.unassign_face_requested.connect(lambda fid: self._on_unassign_faces([fid]))
        dlg.ignore_face_requested.connect(lambda fid: self._on_ignore_faces([fid]))
        dlg.delete_face_requested.connect(self._on_delete_face)
        dlg.exec()

    # ------------------------------------------------------------------
    # Safe Metadata Export via ExifTool
    # ------------------------------------------------------------------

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

    def _run_scoped_metadata_write(self, photos: Sequence, scope_desc: str) -> None:
        if self._active_worker is not None:
            QMessageBox.information(self, "Busy", "Another background task is currently running.")
            return

        exe = find_exiftool()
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

        ans = QMessageBox.question(
            self,
            "Save Tags to Photos",
            f"Write Picasa/MWG Face Regions, Windows People Regions (XMP-MP), and person keywords "
            f"to {count} photo(s) ({scope_desc})?\n\n"
            "Existing non-person keywords and original file modification timestamps "
            "will be strictly preserved.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        worker = MetadataWriteWorker(
            self.db,
            exiftool_path=exe,
            chunk_size=150,
            photos_to_write=photos,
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
        exif_ok = "ExifTool: Ready" if find_exiftool() else "ExifTool: Missing"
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
            sample = "\n".join(f"• {os.path.basename(p)}: {e}" for p, e in result.failed[:8])
            QMessageBox.warning(
                self,
                "Metadata Save Completed with Errors",
                f"Updated {ok_cnt} photo(s), but {err_cnt} failed:\n\n{sample}",
            )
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
        self.btn_save_tags.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)
        self.btn_cancel.setVisible(True)
        self.status_msg.setText(initial_msg)
        worker.start()

    def _end_busy_worker(self) -> None:
        self._active_worker = None
        self.btn_scan.setEnabled(True)
        self.btn_quick_scan.setEnabled(True)
        self.btn_folders.setEnabled(True)
        self.progress_bar.setVisible(False)
        self.btn_cancel.setVisible(False)
        self._refresh_status_stats()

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
    data_dir.mkdir(parents=True, exist_ok=True)
    try:
        _crash_fh = open(data_dir / "crash.log", "w", encoding="utf-8")
        faulthandler.enable(file=_crash_fh, all_threads=True)
    except OSError:
        pass

    app = QApplication([sys.argv[0], *qt_args])
    app.setStyle("Fusion")
    app.setStyleSheet(APP_STYLESHEET)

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
