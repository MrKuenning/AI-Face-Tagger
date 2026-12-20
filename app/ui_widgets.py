"""
Picasa-style PyQt6 UI widgets, virtualized thumbnail grid, delegates,
photo preview overlay, unnamed cluster tagging view, and management dialogs.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageOps
from PyQt6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QObject,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from database import FaceRecord, PersonSummary, PhotoSummary, ThumbDatabase


APP_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #16181E;
    color: #E6E9F0;
    font-family: "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
}
QWidget {
    color: #E6E9F0;
}
QToolBar {
    background-color: #1D2029;
    border-bottom: 1px solid #2B303D;
    spacing: 8px;
    padding: 6px 10px;
}
QStatusBar {
    background-color: #1D2029;
    border-top: 1px solid #2B303D;
    color: #A6AEBF;
}
QLineEdit, QComboBox {
    background-color: #242834;
    border: 1px solid #353B4B;
    border-radius: 6px;
    padding: 6px 10px;
    color: #EEF1F7;
    selection-background-color: #4F8CFF;
}
QLineEdit:focus, QComboBox:focus {
    border: 1px solid #4F8CFF;
}
QComboBox {
    padding-right: 26px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid #353B4B;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
    background-color: #2B303E;
}
QComboBox::drop-down:hover {
    background-color: #353C4E;
}
QComboBox::down-arrow {
    image: url("__CHEVRON_DOWN_URL__");
    width: 12px;
    height: 12px;
}
QComboBox QAbstractItemView {
    background-color: #242834;
    border: 1px solid #3A4256;
    selection-background-color: #365999;
    color: #EEF1F7;
}
QPushButton {
    background-color: #272C3A;
    border: 1px solid #383F52;
    border-radius: 6px;
    padding: 6px 12px;
    color: #EEF1F7;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #31384A;
    border-color: #4B556F;
}
QPushButton:pressed {
    background-color: #202430;
}
QPushButton:disabled {
    background-color: #1E212B;
    color: #656D80;
    border-color: #292D3A;
}
QPushButton[accent="primary"] {
    background-color: #3B7BFF;
    border: 1px solid #528CFF;
    color: #FFFFFF;
}
QPushButton[accent="primary"]:hover {
    background-color: #4D88FF;
}
QPushButton[accent="success"] {
    background-color: #259B59;
    border: 1px solid #2EB86B;
    color: #FFFFFF;
}
QPushButton[accent="success"]:hover {
    background-color: #2BB066;
}
QPushButton[accent="warning"] {
    background-color: #D97706;
    border: 1px solid #F59E0B;
    color: #FFFFFF;
}
QPushButton[accent="warning"]:hover {
    background-color: #EA8715;
}
QPushButton[accent="danger"] {
    background-color: #B83232;
    border: 1px solid #D14343;
    color: #FFFFFF;
}
QPushButton[accent="danger"]:hover {
    background-color: #CF3B3B;
}
QPushButton[nav="true"] {
    text-align: left;
    padding: 8px 12px;
    border: 1px solid transparent;
    background-color: transparent;
    border-radius: 8px;
}
QPushButton[nav="true"]:hover {
    background-color: #242936;
}
QPushButton[nav="true"][active="true"] {
    background-color: #2B3B5C;
    border: 1px solid #4568AD;
    color: #FFFFFF;
}
QTabWidget::pane {
    border: none;
    background-color: #16181E;
}
QTabBar::tab {
    background-color: #1F232D;
    color: #A6AEBF;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 500;
}
QTabBar::tab:selected {
    background-color: #2B3242;
    color: #FFFFFF;
    border-bottom: 2px solid #4F8CFF;
}
QTabBar::tab:hover:!selected {
    background-color: #252A36;
}
QListView, QListWidget {
    background-color: #16181E;
    border: none;
    outline: none;
}
QScrollArea {
    background-color: #16181E;
    border: none;
}
QScrollBar:vertical {
    background: #16181E;
    width: 10px;
    margin: 0px;
}
QScrollBar::handle:vertical {
    background: #343A4A;
    min-height: 30px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #4A5268;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QProgressBar {
    background-color: #242834;
    border: 1px solid #353B4B;
    border-radius: 5px;
    text-align: center;
    color: #FFFFFF;
    height: 16px;
}
QProgressBar::chunk {
    background-color: #3B7BFF;
    border-radius: 4px;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #2E3443;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #4F8CFF;
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}
QMenu {
    background-color: #222632;
    border: 1px solid #383F52;
    padding: 4px;
}
QMenu::item {
    padding: 6px 20px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #34548F;
}
"""


def build_app_stylesheet(chevron_down_path: Optional[Path] = None) -> str:
    """Return APP_STYLESHEET with the resolved chevron_down.png URL for QComboBox arrows."""
    if chevron_down_path is not None and Path(chevron_down_path).is_file():
        url = Path(chevron_down_path).resolve().as_posix()
        return APP_STYLESHEET.replace("__CHEVRON_DOWN_URL__", url)
    return APP_STYLESHEET.replace('image: url("__CHEVRON_DOWN_URL__");', "")


# ----------------------------------------------------------------------
# Thumbnail LRU Cache
# ----------------------------------------------------------------------


class ThumbnailCache:
    """Bounded LRU QPixmap cache reading face thumbnails from thumbs.db (or legacy disk files)."""

    def __init__(self, max_items: int = 1600, thumb_db: Optional[ThumbDatabase] = None) -> None:
        self._max_items = max_items
        self._thumb_db = thumb_db
        self._cache: OrderedDict[Tuple[str, int, bool], QPixmap] = OrderedDict()

    def clear(self) -> None:
        self._cache.clear()

    def get(self, path: Optional[str], size: int, circular: bool = False) -> QPixmap:
        key = (path or "", size, circular)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]

        pix = self._load_pixmap(path, size, circular)
        self._cache[key] = pix
        if len(self._cache) > self._max_items:
            self._cache.popitem(last=False)
        return pix

    def _load_pixmap(self, path: Optional[str], size: int, circular: bool) -> QPixmap:
        src = QPixmap()
        if path:
            if path.startswith("db:") and self._thumb_db is not None:
                data = self._thumb_db.get(path)
                if data:
                    src.loadFromData(data, "JPG")
            elif os.path.isfile(path):
                src = QPixmap(path)
        if src.isNull():
            # Render clean placeholder
            out = QPixmap(size, size)
            out.fill(Qt.GlobalColor.transparent)
            painter = QPainter(out)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor("#2A303E"))
            painter.setPen(Qt.PenStyle.NoPen)
            if circular:
                painter.drawEllipse(0, 0, size, size)
            else:
                painter.drawRoundedRect(0, 0, size, size, 8, 8)
            painter.setPen(QColor("#6C768F"))
            font = QFont("Segoe UI", max(10, size // 3), QFont.Weight.Bold)
            painter.setFont(font)
            painter.drawText(QRect(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "?")
            painter.end()
            return out

        scaled = src.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        # Center crop to exact square
        if scaled.width() != size or scaled.height() != size:
            x = max(0, (scaled.width() - size) // 2)
            y = max(0, (scaled.height() - size) // 2)
            scaled = scaled.copy(x, y, size, size)

        if not circular:
            out = QPixmap(size, size)
            out.fill(Qt.GlobalColor.transparent)
            painter = QPainter(out)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(0, 0, size, size, 8, 8)
            painter.setClipPath(clip)
            painter.drawPixmap(0, 0, scaled)
            painter.end()
            return out

        out = QPixmap(size, size)
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addEllipse(0, 0, size, size)
        painter.setClipPath(clip)
        painter.drawPixmap(0, 0, scaled)
        painter.end()
        return out


# ----------------------------------------------------------------------
# Virtualized Face Grid (Model + Delegate + View)
# ----------------------------------------------------------------------


FACE_ROLE = Qt.ItemDataRole.UserRole + 1


class FaceListModel(QAbstractListModel):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._faces: List[FaceRecord] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._faces)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._faces)):
            return None
        face = self._faces[index.row()]
        if role == FACE_ROLE:
            return face
        if role == Qt.ItemDataRole.ToolTipRole:
            parts = [Path(face.photo_path).name]
            if face.person_name:
                parts.append(f"Person: {face.person_name}")
            elif face.suggested_person_name:
                parts.append(
                    f"Suggested: {face.suggested_person_name} ({face.suggestion_score * 100:.0f}%)"
                )
            parts.append("Double-click to view full photo")
            return "\n".join(parts)
        return None

    def set_faces(self, faces: List[FaceRecord]) -> None:
        self.beginResetModel()
        self._faces = list(faces)
        self.endResetModel()

    def get_face(self, row: int) -> Optional[FaceRecord]:
        if 0 <= row < len(self._faces):
            return self._faces[row]
        return None

    def remove_face_ids(self, face_ids: Sequence[int]) -> None:
        id_set = {int(fid) for fid in face_ids}
        if not id_set:
            return
        rows = [i for i, f in enumerate(self._faces) if f.id in id_set]
        if not rows:
            return
        if len(rows) > 200:
            self.beginResetModel()
            self._faces = [f for f in self._faces if f.id not in id_set]
            self.endResetModel()
            return
        # Remove contiguous row ranges from bottom to top so the view keeps
        # its exact scroll position without resetting batched layout.
        runs: List[Tuple[int, int]] = []
        start = end = rows[-1]
        for r in reversed(rows[:-1]):
            if r == start - 1:
                start = r
            else:
                runs.append((start, end))
                start = end = r
        runs.append((start, end))
        for r_start, r_end in runs:
            self.beginRemoveRows(QModelIndex(), r_start, r_end)
            del self._faces[r_start : r_end + 1]
            self.endRemoveRows()


class FaceCardDelegate(QStyledItemDelegate):
    """
    Renders a single face card inside the virtualized QListView.
    In 'suggestion' mode, draws clickable Confirm (✓) and Reject (✗) buttons.
    """

    confirm_clicked = pyqtSignal(int)  # face_id
    reject_clicked = pyqtSignal(int)   # face_id
    preview_clicked = pyqtSignal(int)  # face_id

    CARD_W = 160
    CARD_H_NORMAL = 188
    CARD_H_SUGGESTION = 212
    THUMB_SIZE = 140

    def __init__(
        self,
        thumb_cache: ThumbnailCache,
        suggestion_mode: bool = False,
        cluster_inspect_mode: bool = False,
        thumb_size: int = 140,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cache = thumb_cache
        self.suggestion_mode = suggestion_mode
        self.cluster_inspect_mode = cluster_inspect_mode
        self.cluster_has_confirm = True
        self.set_thumb_size(thumb_size)

    def set_thumb_size(self, thumb_size: int) -> None:
        self.THUMB_SIZE = max(64, min(260, int(thumb_size)))
        self.CARD_W = self.THUMB_SIZE + 20
        self.CARD_H_NORMAL = self.THUMB_SIZE + 48
        self.CARD_H_SUGGESTION = self.THUMB_SIZE + 72

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        h = (
            self.CARD_H_SUGGESTION
            if (self.suggestion_mode or self.cluster_inspect_mode)
            else self.CARD_H_NORMAL
        )
        return QSize(self.CARD_W, h)

    def _button_rects(self, rect: QRect) -> Tuple[QRect, QRect, QRect]:
        """Return (confirm_rect, reject_rect, preview_rect) inside card rect."""
        pad = 10
        btn_h = 26
        btn_y = rect.bottom() - pad - btn_h + 2
        preview_rect = QRect(rect.right() - pad - 24, rect.top() + pad + 4, 22, 22)
        if self.cluster_inspect_mode and not self.cluster_has_confirm:
            full_w = rect.width() - 2 * pad
            return QRect(), QRect(rect.left() + pad, btn_y, full_w, btn_h), preview_rect
        half_w = (rect.width() - 2 * pad - 6) // 2
        confirm_rect = QRect(rect.left() + pad, btn_y, half_w, btn_h)
        reject_rect = QRect(confirm_rect.right() + 6, btn_y, half_w, btn_h)
        return confirm_rect, reject_rect, preview_rect

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        face: Optional[FaceRecord] = index.data(FACE_ROLE)
        if face is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        card = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        bg_color = QColor("#252C3D") if selected else (QColor("#222632") if hovered else QColor("#1C1F28"))
        border_color = QColor("#4F8CFF") if selected else (QColor("#3E465B") if hovered else QColor("#282D3A"))

        painter.setBrush(bg_color)
        painter.setPen(QPen(border_color, 1.5 if selected else 1.0))
        painter.drawRoundedRect(card, 10, 10)

        # Face thumbnail
        thumb_x = card.left() + (card.width() - self.THUMB_SIZE) // 2
        thumb_y = card.top() + 8
        pix = self._cache.get(face.thumbnail_path, self.THUMB_SIZE, circular=False)
        painter.drawPixmap(thumb_x, thumb_y, pix)

        # Score badge in suggestion mode
        if self.suggestion_mode and face.suggestion_score > 0.0:
            pct = int(round(face.suggestion_score * 100))
            badge_rect = QRect(thumb_x + 6, thumb_y + 6, 46, 20)
            badge_color = (
                QColor(34, 153, 84, 225)
                if pct >= 70
                else (QColor(217, 119, 6, 225) if pct >= 55 else QColor(120, 128, 148, 225))
            )
            painter.setBrush(badge_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge_rect, 9, 9)
            painter.setPen(QColor("#FFFFFF"))
            font_b = QFont("Segoe UI", 8, QFont.Weight.Bold)
            painter.setFont(font_b)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, f"{pct}%")

        # Hover preview icon (top right of thumbnail)
        confirm_rect, reject_rect, preview_rect = self._button_rects(option.rect)
        if hovered:
            painter.setBrush(QColor(20, 24, 34, 200))
            painter.setPen(QPen(QColor("#5C6680"), 1.0))
            painter.drawRoundedRect(preview_rect, 5, 5)
            painter.setPen(QColor("#EEF1F7"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(preview_rect, Qt.AlignmentFlag.AlignCenter, "⤢")

        # Filename / label below thumbnail
        label_y = thumb_y + self.THUMB_SIZE + 5
        label_rect = QRect(card.left() + 8, label_y, card.width() - 16, 18)
        painter.setPen(QColor("#C6CEDE"))
        label_font = QFont("Segoe UI", 8)
        painter.setFont(label_font)
        fm = QFontMetrics(label_font)
        caption = Path(face.photo_path).name
        if not self.suggestion_mode and face.suggested_person_name and not face.person_name:
            caption = f"? {face.suggested_person_name} ({int(face.suggestion_score * 100)}%)"
        elided = fm.elidedText(caption, Qt.TextElideMode.ElideMiddle, label_rect.width())
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, elided)

        # Inline Confirm / Reject buttons for suggestion mode or cluster inspect mode
        if self.suggestion_mode or self.cluster_inspect_mode:
            has_confirm = self.suggestion_mode or self.cluster_has_confirm
            if has_confirm and not confirm_rect.isEmpty():
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#228B4E"))
                painter.drawRoundedRect(confirm_rect, 6, 6)
                painter.setPen(QColor("#FFFFFF"))
                painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
                painter.drawText(confirm_rect, Qt.AlignmentFlag.AlignCenter, "✓")

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#A93232"))
            painter.drawRoundedRect(reject_rect, 6, 6)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(QFont("Segoe UI", 10 if has_confirm else 9, QFont.Weight.Bold))
            painter.drawText(
                reject_rect,
                Qt.AlignmentFlag.AlignCenter,
                "✗" if has_confirm else "✗ Remove",
            )

        painter.restore()

    def editorEvent(
        self,
        event: QEvent,
        model: QAbstractListModel,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> bool:
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and hasattr(event, "position")
            and hasattr(event, "button")
            and event.button() == Qt.MouseButton.LeftButton
        ):
            pos = event.position().toPoint()
            face: Optional[FaceRecord] = index.data(FACE_ROLE)
            if face is not None:
                confirm_rect, reject_rect, preview_rect = self._button_rects(option.rect)
                if preview_rect.contains(pos):
                    self.preview_clicked.emit(face.id)
                    return True
                if self.suggestion_mode or self.cluster_inspect_mode:
                    if not confirm_rect.isEmpty() and confirm_rect.contains(pos):
                        self.confirm_clicked.emit(face.id)
                        return True
                    if reject_rect.contains(pos):
                        self.reject_clicked.emit(face.id)
                        return True
        return super().editorEvent(event, model, option, index)


class FaceGridView(QListView):
    """High-performance virtualized thumbnail grid for face crops."""

    face_preview_requested = pyqtSignal(object)  # FaceRecord
    face_confirm_requested = pyqtSignal(list)    # List[int] face_ids
    face_reject_requested = pyqtSignal(list)     # List[int] face_ids
    face_assign_requested = pyqtSignal(list)     # List[int] face_ids
    face_unassign_requested = pyqtSignal(list)   # List[int] face_ids
    face_ignore_requested = pyqtSignal(list)     # List[int] face_ids
    face_restore_requested = pyqtSignal(list)    # List[int] face_ids
    face_set_avatar_requested = pyqtSignal(int)  # face_id
    face_training_excluded_requested = pyqtSignal(list, bool)  # List[int] face_ids, excluded

    def __init__(
        self,
        thumb_cache: ThumbnailCache,
        suggestion_mode: bool = False,
        ignored_mode: bool = False,
        confirmed_mode: bool = False,
        cluster_inspect_mode: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.suggestion_mode = suggestion_mode
        self.ignored_mode = ignored_mode
        self.confirmed_mode = confirmed_mode
        self.cluster_inspect_mode = cluster_inspect_mode

        self.face_model = FaceListModel(self)
        self.face_delegate = FaceCardDelegate(
            thumb_cache,
            suggestion_mode=suggestion_mode,
            cluster_inspect_mode=cluster_inspect_mode,
            parent=self,
        )

        self.setModel(self.face_model)
        self.setItemDelegate(self.face_delegate)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setLayoutMode(QListView.LayoutMode.Batched)
        self.setBatchSize(80)
        self.setUniformItemSizes(True)
        self.setMovement(QListView.Movement.Static)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSpacing(6)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        self.doubleClicked.connect(self._on_double_click)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.face_delegate.confirm_clicked.connect(lambda fid: self.face_confirm_requested.emit([fid]))
        self.face_delegate.reject_clicked.connect(lambda fid: self.face_reject_requested.emit([fid]))
        self.face_delegate.preview_clicked.connect(self._emit_preview_by_id)

    def set_faces(self, faces: List[FaceRecord], preserve_scroll: bool = False) -> None:
        if not preserve_scroll or not self.face_model._faces:
            self.face_model.set_faces(faces)
            return

        old_faces = self.face_model._faces
        old_ids = [f.id for f in old_faces]
        new_ids = [f.id for f in faces]

        # Fast path 1: exact same face order — refresh records in place without resetting scroll
        if old_ids == new_ids:
            self.face_model._faces = list(faces)
            if faces:
                top_left = self.face_model.index(0, 0)
                bot_right = self.face_model.index(len(faces) - 1, 0)
                self.face_model.dataChanged.emit(top_left, bot_right)
            return

        # Fast path 2: pure removal (new_ids is an ordered subsequence of old_ids)
        if len(new_ids) < len(old_ids) and (len(old_ids) - len(new_ids)) <= 200:
            it = iter(old_ids)
            if all(nid in it for nid in new_ids):
                new_set = set(new_ids)
                removed = [oid for oid in old_ids if oid not in new_set]
                self.face_model.remove_face_ids(removed)
                # Keep underlying FaceRecord fields up to date
                if len(self.face_model._faces) == len(faces):
                    self.face_model._faces = list(faces)
                return

        # General path: capture top visible item so batched QListView restores to the same spot
        sb = self.verticalScrollBar()
        saved_scroll = sb.value() if sb is not None else 0
        top_idx = self.indexAt(QPoint(20, 20))
        if not top_idx.isValid():
            top_idx = self.indexAt(QPoint(self.viewport().width() // 2, 20))
        anchor_row = top_idx.row() if top_idx.isValid() else 0
        anchor_face = self.face_model.get_face(anchor_row) if top_idx.isValid() else None
        anchor_fid = anchor_face.id if anchor_face is not None else None

        self.face_model.set_faces(faces)
        if not faces or saved_scroll <= 0:
            return

        target_row = min(anchor_row, len(faces) - 1)
        if anchor_fid is not None:
            for idx_r, f in enumerate(faces):
                if f.id == anchor_fid:
                    target_row = idx_r
                    break

        def _restore() -> None:
            if target_row < self.face_model.rowCount():
                self.scrollTo(
                    self.face_model.index(target_row, 0),
                    QAbstractItemView.ScrollHint.PositionAtTop,
                )
            elif sb is not None:
                sb.setValue(min(saved_scroll, sb.maximum()))

        _restore()
        QTimer.singleShot(0, _restore)

    def set_thumb_size(self, thumb_size: int) -> None:
        self.face_delegate.set_thumb_size(thumb_size)
        self.scheduleDelayedItemsLayout()
        self.viewport().update()

    def set_cluster_has_confirm(self, has_confirm: bool) -> None:
        if self.face_delegate.cluster_has_confirm != bool(has_confirm):
            self.face_delegate.cluster_has_confirm = bool(has_confirm)
            self.viewport().update()

    def selected_faces(self) -> List[FaceRecord]:
        out: List[FaceRecord] = []
        for idx in self.selectionModel().selectedIndexes():
            f = self.face_model.get_face(idx.row())
            if f is not None:
                out.append(f)
        return out

    def selected_face_ids(self) -> List[int]:
        return [f.id for f in self.selected_faces()]

    def _on_double_click(self, index: QModelIndex) -> None:
        face = self.face_model.get_face(index.row())
        if face is not None:
            self.face_preview_requested.emit(face)

    def _emit_preview_by_id(self, face_id: int) -> None:
        for row in range(self.face_model.rowCount()):
            f = self.face_model.get_face(row)
            if f is not None and f.id == face_id:
                self.face_preview_requested.emit(f)
                return

    def _show_context_menu(self, pos: QPoint) -> None:
        idx = self.indexAt(pos)
        if idx.isValid() and not self.selectionModel().isSelected(idx):
            self.selectionModel().clearSelection()
            self.selectionModel().select(idx, self.selectionModel().SelectionFlag.Select)

        faces = self.selected_faces()
        if not faces:
            return
        ids = [f.id for f in faces]
        menu = QMenu(self)

        if len(faces) == 1:
            act_prev = QAction("Preview Full Photo", self)
            act_prev.triggered.connect(lambda: self.face_preview_requested.emit(faces[0]))
            menu.addAction(act_prev)

            act_open = QAction("Open Containing Folder", self)
            act_open.triggered.connect(lambda: reveal_in_file_manager(faces[0].photo_path))
            menu.addAction(act_open)
            menu.addSeparator()

        if self.suggestion_mode:
            act_conf = QAction(f"Confirm Suggestion ({len(ids)})", self)
            act_conf.triggered.connect(lambda: self.face_confirm_requested.emit(ids))
            menu.addAction(act_conf)

            act_rej = QAction(f"Reject Suggestion ({len(ids)})", self)
            act_rej.triggered.connect(lambda: self.face_reject_requested.emit(ids))
            menu.addAction(act_rej)
            menu.addSeparator()
        elif self.cluster_inspect_mode:
            if self.face_delegate.cluster_has_confirm:
                act_conf = QAction(f"Tag as Cluster Person ({len(ids)})", self)
                act_conf.triggered.connect(lambda: self.face_confirm_requested.emit(ids))
                menu.addAction(act_conf)

            act_rem = QAction(f"Remove from Cluster ({len(ids)})", self)
            act_rem.triggered.connect(lambda: self.face_reject_requested.emit(ids))
            menu.addAction(act_rem)
            menu.addSeparator()

        assign_label = (
            f"Reclassify as Different Person... ({len(ids)})"
            if (self.confirmed_mode or self.suggestion_mode)
            else f"Assign to Person... ({len(ids)})"
        )
        act_assign = QAction(assign_label, self)
        act_assign.triggered.connect(lambda: self.face_assign_requested.emit(ids))
        menu.addAction(act_assign)

        if self.confirmed_mode:
            if len(faces) == 1:
                act_avatar = QAction("Set as Person Avatar", self)
                act_avatar.triggered.connect(lambda: self.face_set_avatar_requested.emit(faces[0].id))
                menu.addAction(act_avatar)
            all_excluded = all(f.exclude_from_training for f in faces)
            if all_excluded:
                act_train = QAction(f"Include in AI Training ({len(ids)})", self)
                act_train.triggered.connect(
                    lambda: self.face_training_excluded_requested.emit(ids, False)
                )
            else:
                act_train = QAction(f"Exclude from AI Training ({len(ids)})", self)
                act_train.triggered.connect(
                    lambda: self.face_training_excluded_requested.emit(ids, True)
                )
            menu.addAction(act_train)
            act_unassign = QAction(f"Remove from Person ({len(ids)})", self)
            act_unassign.triggered.connect(lambda: self.face_unassign_requested.emit(ids))
            menu.addAction(act_unassign)

        if self.ignored_mode:
            act_restore = QAction(f"Restore to Unassigned ({len(ids)})", self)
            act_restore.triggered.connect(lambda: self.face_restore_requested.emit(ids))
            menu.addAction(act_restore)
        else:
            act_ignore = QAction(f"Ignore Face ({len(ids)})", self)
            act_ignore.triggered.connect(lambda: self.face_ignore_requested.emit(ids))
            menu.addAction(act_ignore)

        menu.exec(self.viewport().mapToGlobal(pos))


def reveal_in_file_manager(file_path: str) -> None:
    if not file_path:
        return
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(file_path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", file_path])
        else:
            subprocess.Popen(["xdg-open", str(Path(file_path).parent)])
    except Exception:
        pass


# ----------------------------------------------------------------------
# Left Sidebar: People List & Special Views
# ----------------------------------------------------------------------


PERSON_ROLE = Qt.ItemDataRole.UserRole + 2


class PersonRowDelegate(QStyledItemDelegate):
    def __init__(self, thumb_cache: ThumbnailCache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cache = thumb_cache

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(230, 58)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        person: Optional[PersonSummary] = index.data(PERSON_ROLE)
        if person is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        r = option.rect.adjusted(6, 2, -6, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if selected:
            painter.setBrush(QColor("#2B3B5C"))
            painter.setPen(QPen(QColor("#4568AD"), 1.0))
            painter.drawRoundedRect(r, 8, 8)
        elif hovered:
            painter.setBrush(QColor("#232734"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(r, 8, 8)

        inactive = (person.confirmed_count == 0 and person.suggested_count == 0)

        # Circular avatar (dimmed when no currently loaded photos match this person)
        avatar_size = 42
        ax = r.left() + 8
        ay = r.top() + (r.height() - avatar_size) // 2
        pix = self._cache.get(person.cover_thumbnail, avatar_size, circular=True)
        if inactive:
            painter.save()
            painter.setOpacity(0.38)
            painter.drawPixmap(ax, ay, pix)
            painter.restore()
        else:
            painter.drawPixmap(ax, ay, pix)

        # Suggestion badge on the right
        right_edge = r.right() - 10
        if person.suggested_count > 0:
            badge_text = f"+{person.suggested_count}"
            badge_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
            fm_b = QFontMetrics(badge_font)
            bw = max(28, fm_b.horizontalAdvance(badge_text) + 14)
            bh = 20
            bx = right_edge - bw
            by = r.top() + (r.height() - bh) // 2
            painter.setBrush(QColor("#D97706"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRect(bx, by, bw, bh), 10, 10)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(badge_font)
            painter.drawText(QRect(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, badge_text)
            right_edge = bx - 8

        # Person name & confirmed count
        tx = ax + avatar_size + 10
        tw = max(40, right_edge - tx)

        name_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        painter.setFont(name_font)
        painter.setPen(QColor("#6E778D") if inactive else QColor("#F0F3F9"))
        fm_n = QFontMetrics(name_font)
        name_elided = fm_n.elidedText(person.name, Qt.TextElideMode.ElideRight, tw)
        painter.drawText(QRect(tx, r.top() + 8, tw, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name_elided)

        sub_font = QFont("Segoe UI", 8)
        painter.setFont(sub_font)
        painter.setPen(QColor("#596175") if inactive else QColor("#929CB2"))
        sub_text = "No loaded photos (learned)" if inactive else f"{person.confirmed_count} confirmed"
        painter.drawText(QRect(tx, r.top() + 29, tw, 16), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, sub_text)

        painter.restore()


class PeopleSidebarWidget(QWidget):
    """Left sidebar with search, All Photos, All People, Unnamed/Unassigned/Ignored shortcuts, and People list."""

    view_all_photos = pyqtSignal()
    view_all_people = pyqtSignal()
    view_unnamed_clusters = pyqtSignal()
    view_all_unassigned = pyqtSignal()
    view_ignored_faces = pyqtSignal()
    person_selected = pyqtSignal(int)      # person_id
    person_rename_requested = pyqtSignal(int)
    person_merge_requested = pyqtSignal(int)
    person_delete_requested = pyqtSignal(int)
    search_changed = pyqtSignal(str)
    sort_changed = pyqtSignal(str)  # 'suggested_desc', 'confirmed_desc', 'first_name', 'last_name'

    def __init__(self, thumb_cache: ThumbnailCache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(250)
        self.setMaximumWidth(330)
        self.setStyleSheet("background-color: #1B1E26; border-right: 1px solid #2A2F3D;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        title = QLabel("Library")
        title.setStyleSheet("font-size: 15px; font-weight: 700; color: #FFFFFF; border: none; padding: 2px 4px;")
        layout.addWidget(title)

        # Navigation buttons for Photos, People Grid, and unnamed/unassigned/ignored faces
        self.btn_photos = QPushButton("All Photos (0)")
        self.btn_photos.setProperty("nav", "true")
        self.btn_photos.clicked.connect(self._on_photos_clicked)
        layout.addWidget(self.btn_photos)

        self.btn_all_people = QPushButton("All People (0)")
        self.btn_all_people.setProperty("nav", "true")
        self.btn_all_people.clicked.connect(self._on_all_people_clicked)
        layout.addWidget(self.btn_all_people)

        self.btn_clusters = QPushButton("Unnamed Clusters (0)")
        self.btn_clusters.setProperty("nav", "true")
        self.btn_clusters.clicked.connect(self._on_clusters_clicked)
        layout.addWidget(self.btn_clusters)

        self.btn_unassigned = QPushButton("All Unassigned Faces (0)")
        self.btn_unassigned.setProperty("nav", "true")
        self.btn_unassigned.clicked.connect(self._on_unassigned_clicked)
        layout.addWidget(self.btn_unassigned)

        self.btn_ignored = QPushButton("Ignored Faces (0)")
        self.btn_ignored.setProperty("nav", "true")
        self.btn_ignored.clicked.connect(self._on_ignored_clicked)
        layout.addWidget(self.btn_ignored)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: #2A2F3D; max-height: 1px; border: none; margin: 6px 0 4px 0;")
        layout.addWidget(sep)

        people_hdr = QHBoxLayout()
        people_hdr.setContentsMargins(0, 0, 0, 0)
        people_hdr.setSpacing(6)
        self.people_title = QLabel("People (0)")
        self.people_title.setStyleSheet(
            "font-size: 15px; font-weight: 700; color: #FFFFFF; border: none; padding: 2px 4px;"
        )
        people_hdr.addWidget(self.people_title)
        people_hdr.addStretch(1)
        self.tagged_count_lbl = QLabel("0 tagged")
        self.tagged_count_lbl.setStyleSheet(
            "font-size: 12px; font-weight: 600; color: #2ECC71; border: none; padding: 2px 4px;"
        )
        people_hdr.addWidget(self.tagged_count_lbl)
        layout.addLayout(people_hdr)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(180)
        self._search_timer.timeout.connect(
            lambda: self.search_changed.emit(self.search_input.text())
        )

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search people...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(lambda _: self._search_timer.start())
        layout.addWidget(self.search_input)

        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Sort: Pending Suggestions", "suggested_desc")
        self.sort_combo.addItem("Sort: # Tagged (Most First)", "confirmed_desc")
        self.sort_combo.addItem("Sort: First Name (A–Z)", "first_name")
        self.sort_combo.addItem("Sort: Last Name (A–Z)", "last_name")
        self.sort_combo.currentIndexChanged.connect(
            lambda: self.sort_changed.emit(self.current_sort_mode())
        )
        layout.addWidget(self.sort_combo)

        self.people_list = QListWidget()
        self.people_list.setStyleSheet("background-color: #1B1E26; border: none;")
        self.people_list.setItemDelegate(PersonRowDelegate(thumb_cache, self.people_list))
        self.people_list.setMouseTracking(True)
        self.people_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.people_list.itemClicked.connect(self._on_person_clicked)
        self.people_list.customContextMenuRequested.connect(self._show_person_menu)
        layout.addWidget(self.people_list, 1)

    def current_sort_mode(self) -> str:
        return str(self.sort_combo.currentData() or "suggested_desc")

    def set_sort_mode(self, mode: str) -> None:
        self.sort_combo.blockSignals(True)
        for i in range(self.sort_combo.count()):
            if self.sort_combo.itemData(i) == mode:
                self.sort_combo.setCurrentIndex(i)
                break
        self.sort_combo.blockSignals(False)

    def set_active_nav(self, nav_name: Optional[str]) -> None:
        for btn, name in (
            (self.btn_photos, "photos"),
            (self.btn_all_people, "people_grid"),
            (self.btn_clusters, "clusters"),
            (self.btn_unassigned, "unassigned"),
            (self.btn_ignored, "ignored"),
        ):
            btn.setProperty("active", "true" if nav_name == name else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if nav_name is not None:
            self.people_list.clearSelection()

    def update_counts(
        self,
        clusters_count: int,
        unassigned_count: int,
        ignored_count: int,
        photos_count: int = 0,
        people_count: int = 0,
        confirmed_count: int = 0,
    ) -> None:
        self.btn_photos.setText(f"All Photos ({photos_count:,})")
        self.btn_all_people.setText(f"All People ({people_count:,})")
        self.btn_clusters.setText(f"Unnamed Clusters ({clusters_count:,})")
        self.btn_unassigned.setText(f"All Unassigned Faces ({unassigned_count:,})")
        self.btn_ignored.setText(f"Ignored Faces ({ignored_count:,})")
        self.people_title.setText(f"People ({people_count:,})")
        self.tagged_count_lbl.setText(f"{confirmed_count:,} tagged")

    def set_people(self, people: Sequence[PersonSummary], selected_person_id: Optional[int] = None) -> None:
        self.people_list.blockSignals(True)
        self.people_list.clear()
        for p in people:
            item = QListWidgetItem()
            item.setData(PERSON_ROLE, p)
            self.people_list.addItem(item)
            if selected_person_id is not None and p.id == selected_person_id:
                item.setSelected(True)
                self.people_list.setCurrentItem(item)
        self.people_list.blockSignals(False)

    def _on_photos_clicked(self) -> None:
        self.set_active_nav("photos")
        self.view_all_photos.emit()

    def _on_all_people_clicked(self) -> None:
        self.set_active_nav("people_grid")
        self.view_all_people.emit()

    def _on_clusters_clicked(self) -> None:
        self.set_active_nav("clusters")
        self.view_unnamed_clusters.emit()

    def _on_unassigned_clicked(self) -> None:
        self.set_active_nav("unassigned")
        self.view_all_unassigned.emit()

    def _on_ignored_clicked(self) -> None:
        self.set_active_nav("ignored")
        self.view_ignored_faces.emit()

    def _on_person_clicked(self, item: QListWidgetItem) -> None:
        person: Optional[PersonSummary] = item.data(PERSON_ROLE)
        if person is not None:
            self.set_active_nav(None)
            self.person_selected.emit(person.id)

    def _show_person_menu(self, pos: QPoint) -> None:
        item = self.people_list.itemAt(pos)
        if item is None:
            return
        person: Optional[PersonSummary] = item.data(PERSON_ROLE)
        if person is None:
            return
        menu = QMenu(self)
        act_rename = QAction("Rename Person...", self)
        act_rename.triggered.connect(lambda: self.person_rename_requested.emit(person.id))
        menu.addAction(act_rename)

        act_merge = QAction("Merge Into Another Person...", self)
        act_merge.triggered.connect(lambda: self.person_merge_requested.emit(person.id))
        menu.addAction(act_merge)

        menu.addSeparator()
        act_del = QAction("Delete Person", self)
        act_del.triggered.connect(lambda: self.person_delete_requested.emit(person.id))
        menu.addAction(act_del)
        menu.exec(self.people_list.viewport().mapToGlobal(pos))


# ----------------------------------------------------------------------
# All People Grid View (Browse All People as Cards with Sorting)
# ----------------------------------------------------------------------


class PersonGridModel(QAbstractListModel):
    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._people: List[PersonSummary] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._people)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._people)):
            return None
        person = self._people[index.row()]
        if role == PERSON_ROLE:
            return person
        if role == Qt.ItemDataRole.ToolTipRole:
            sugg = f"\n{person.suggested_count:,} pending suggestions" if person.suggested_count else ""
            return f"{person.name}\n{person.confirmed_count:,} confirmed faces{sugg}\nClick to open"
        return None

    def set_people(self, people: List[PersonSummary]) -> None:
        self.beginResetModel()
        self._people = list(people)
        self.endResetModel()

    def get_person(self, row: int) -> Optional[PersonSummary]:
        if 0 <= row < len(self._people):
            return self._people[row]
        return None


class PersonCardDelegate(QStyledItemDelegate):
    """Renders a person card (avatar, name, confirmed count, pending suggestion pill)."""

    def __init__(
        self,
        thumb_cache: ThumbnailCache,
        thumb_size: int = 120,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cache = thumb_cache
        self.THUMB_SIZE = 120
        self.CARD_W = 148
        self.CARD_H = 186
        self.set_thumb_size(thumb_size)

    def set_thumb_size(self, thumb_size: int) -> None:
        sz = max(72, min(260, int(thumb_size)))
        self.THUMB_SIZE = sz
        self.CARD_W = sz + 28
        self.CARD_H = sz + 64

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(self.CARD_W, self.CARD_H)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        person: Optional[PersonSummary] = index.data(PERSON_ROLE)
        if person is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        card = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        inactive = person.confirmed_count == 0 and person.suggested_count == 0

        bg = QColor("#252C3D") if selected else (QColor("#222632") if hovered else QColor("#1C1F28"))
        border = QColor("#4F8CFF") if selected else (QColor("#3E465B") if hovered else QColor("#282D3A"))
        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.5 if selected else 1.0))
        painter.drawRoundedRect(card, 12, 12)

        # Avatar
        av_x = card.left() + (card.width() - self.THUMB_SIZE) // 2
        av_y = card.top() + 10
        pix = self._cache.get(person.cover_thumbnail, self.THUMB_SIZE, circular=True)
        if inactive:
            painter.setOpacity(0.45)
        painter.drawPixmap(av_x, av_y, pix)
        painter.setOpacity(1.0)

        # Pending suggestions badge (top-right)
        if person.suggested_count > 0:
            b_text = f"+{person.suggested_count}"
            b_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
            fm_b = QFontMetrics(b_font)
            bw = max(26, fm_b.horizontalAdvance(b_text) + 12)
            bh = 20
            bx = card.right() - bw - 8
            by = card.top() + 8
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#D97706"))
            painter.drawRoundedRect(QRect(bx, by, bw, bh), 10, 10)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(b_font)
            painter.drawText(QRect(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, b_text)

        # Name
        name_y = av_y + self.THUMB_SIZE + 6
        name_rect = QRect(card.left() + 8, name_y, card.width() - 16, 20)
        n_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        painter.setFont(n_font)
        painter.setPen(QColor("#6E778D") if inactive else QColor("#F0F3F9"))
        fm_n = QFontMetrics(n_font)
        elided = fm_n.elidedText(person.name, Qt.TextElideMode.ElideRight, name_rect.width())
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignCenter, elided)

        # Subtitle
        sub_rect = QRect(card.left() + 8, name_y + 20, card.width() - 16, 16)
        s_font = QFont("Segoe UI", 8)
        painter.setFont(s_font)
        painter.setPen(QColor("#596175") if inactive else QColor("#929CB2"))
        sub_txt = (
            "No loaded photos"
            if inactive
            else f"{person.confirmed_count:,} photo{'s' if person.confirmed_count != 1 else ''}"
        )
        painter.drawText(sub_rect, Qt.AlignmentFlag.AlignCenter, sub_txt)

        painter.restore()


class PeopleGridWidget(QWidget):
    """Full-page grid showing all people with search, sorting, and right-click management."""

    person_selected = pyqtSignal(int)
    person_rename_requested = pyqtSignal(int)
    person_merge_requested = pyqtSignal(int)
    person_delete_requested = pyqtSignal(int)

    def __init__(self, thumb_cache: ThumbnailCache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cache = thumb_cache
        self._raw_people: List[PersonSummary] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 10)
        layout.setSpacing(10)

        top = QHBoxLayout()
        title = QLabel("All People")
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF;")
        top.addWidget(title)

        self.summary_lbl = QLabel("")
        self.summary_lbl.setStyleSheet("color: #9CA6BC; margin-left: 8px;")
        top.addWidget(self.summary_lbl)
        top.addStretch(1)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter people...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setFixedWidth(220)
        self.search_input.textChanged.connect(self._apply_filter_and_sort)
        top.addWidget(self.search_input)

        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Sort: Most Faces", "confirmed_desc")
        self.sort_combo.addItem("Sort: Fewest Faces", "confirmed_asc")
        self.sort_combo.addItem("Sort: Most Pending Suggestions", "suggested_desc")
        self.sort_combo.addItem("Sort: First Name (A–Z)", "first_name")
        self.sort_combo.addItem("Sort: Last Name (A–Z)", "last_name")
        self.sort_combo.addItem("Sort: Name (Z–A)", "name_desc")
        self.sort_combo.currentIndexChanged.connect(self._apply_filter_and_sort)
        top.addWidget(self.sort_combo)
        layout.addLayout(top)

        self.model = PersonGridModel(self)
        self.delegate = PersonCardDelegate(thumb_cache, thumb_size=120, parent=self)

        self.grid = QListView()
        self.grid.setModel(self.model)
        self.grid.setItemDelegate(self.delegate)
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setLayoutMode(QListView.LayoutMode.Batched)
        self.grid.setBatchSize(80)
        self.grid.setUniformItemSizes(True)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setSpacing(10)
        self.grid.setMouseTracking(True)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.clicked.connect(self._on_item_clicked)
        self.grid.customContextMenuRequested.connect(self._show_menu)
        layout.addWidget(self.grid, 1)

    def set_thumb_size(self, thumb_size: int) -> None:
        self.delegate.set_thumb_size(thumb_size)
        self.grid.scheduleDelayedItemsLayout()
        self.grid.viewport().update()

    def set_people(self, people: Sequence[PersonSummary]) -> None:
        self._raw_people = list(people)
        self._apply_filter_and_sort()

    def _apply_filter_and_sort(self) -> None:
        q = self.search_input.text().strip().lower()
        items = [p for p in self._raw_people if (not q or q in p.name.lower())]
        mode = str(self.sort_combo.currentData() or "confirmed_desc")

        if mode == "confirmed_desc":
            items.sort(key=lambda p: (-p.confirmed_count, -p.suggested_count, p.name.lower()))
        elif mode == "confirmed_asc":
            items.sort(key=lambda p: (p.confirmed_count, p.name.lower()))
        elif mode == "suggested_desc":
            items.sort(key=lambda p: (-p.suggested_count, -p.confirmed_count, p.name.lower()))
        elif mode == "first_name":
            items.sort(key=lambda p: (p.name.lower(), -p.confirmed_count))
        elif mode == "last_name":
            def _last_key(p: PersonSummary):
                parts = p.name.strip().split()
                last = parts[-1].lower() if parts else ""
                first = " ".join(parts[:-1]).lower() if len(parts) > 1 else ""
                return (last, first, p.name.lower())
            items.sort(key=_last_key)
        elif mode == "name_desc":
            items.sort(key=lambda p: p.name.lower(), reverse=True)

        self.model.set_people(items)
        total_conf = sum(p.confirmed_count for p in items)
        total_sugg = sum(p.suggested_count for p in items)
        sugg_part = f"  •  {total_sugg:,} pending suggestions" if total_sugg else ""
        self.summary_lbl.setText(
            f"{len(items):,} people  •  {total_conf:,} tagged faces{sugg_part}"
        )

    def _on_item_clicked(self, index: QModelIndex) -> None:
        person = self.model.get_person(index.row())
        if person is not None:
            self.person_selected.emit(person.id)

    def _show_menu(self, pos: QPoint) -> None:
        idx = self.grid.indexAt(pos)
        if not idx.isValid():
            return
        person = self.model.get_person(idx.row())
        if person is None:
            return
        menu = QMenu(self)
        act_open = QAction(f"Open {person.name}", self)
        act_open.triggered.connect(lambda: self.person_selected.emit(person.id))
        menu.addAction(act_open)
        menu.addSeparator()

        act_rename = QAction("Rename Person...", self)
        act_rename.triggered.connect(lambda: self.person_rename_requested.emit(person.id))
        menu.addAction(act_rename)

        act_merge = QAction("Merge Into Another Person...", self)
        act_merge.triggered.connect(lambda: self.person_merge_requested.emit(person.id))
        menu.addAction(act_merge)

        menu.addSeparator()
        act_del = QAction("Delete Person", self)
        act_del.triggered.connect(lambda: self.person_delete_requested.emit(person.id))
        menu.addAction(act_del)
        menu.exec(self.grid.viewport().mapToGlobal(pos))


# ----------------------------------------------------------------------
# Person Detail View (Confirmed + Suggestions + Rename/Merge)
# ----------------------------------------------------------------------


class PersonDetailWidget(QWidget):
    rename_clicked = pyqtSignal(int)
    merge_clicked = pyqtSignal(int)
    delete_clicked = pyqtSignal(int)
    save_person_tags_clicked = pyqtSignal(int)     # person_id
    confirm_all_above_threshold = pyqtSignal(int)  # person_id

    def __init__(self, thumb_cache: ThumbnailCache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cache = thumb_cache
        self.current_person_id: Optional[int] = None
        self._raw_confirmed_faces: List[FaceRecord] = []
        self._raw_suggested_faces: List[FaceRecord] = []
        self._confirmed_sort_cb: Optional[
            Callable[[int, List[FaceRecord], str], List[FaceRecord]]
        ] = None
        self._suggested_sort_cb: Optional[
            Callable[[int, List[FaceRecord], str], List[FaceRecord]]
        ] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 10)
        layout.setSpacing(10)

        # Header
        header = QHBoxLayout()
        header.setSpacing(14)

        self.avatar_label = QLabel()
        self.avatar_label.setFixedSize(64, 64)
        header.addWidget(self.avatar_label)

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        self.name_label = QLabel("Person Name")
        self.name_label.setStyleSheet("font-size: 20px; font-weight: 700; color: #FFFFFF;")
        self.stats_label = QLabel("")
        self.stats_label.setStyleSheet("color: #9CA6BC; font-size: 13px;")
        info_col.addWidget(self.name_label)
        info_col.addWidget(self.stats_label)
        header.addLayout(info_col, 1)

        self.btn_save_person = QPushButton("Save Pending (0)")
        self.btn_save_person.setProperty("accent", "warning")
        self.btn_save_person.setEnabled(False)
        self.btn_save_person.setToolTip("Write metadata only to unsaved photos containing this person")
        self.btn_save_person.clicked.connect(self._on_save_person)

        self.btn_rename = QPushButton("Rename")
        self.btn_rename.clicked.connect(self._on_rename)
        self.btn_merge = QPushButton("Merge...")
        self.btn_merge.clicked.connect(self._on_merge)
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setProperty("accent", "danger")
        self.btn_delete.clicked.connect(self._on_delete)

        header.addWidget(self.btn_save_person)
        header.addWidget(self.btn_rename)
        header.addWidget(self.btn_merge)
        header.addWidget(self.btn_delete)
        layout.addLayout(header)

        # Tabs: Confirmed & Suggestions
        self.tabs = QTabWidget()

        # --- Confirmed Tab ---
        conf_tab = QWidget()
        conf_layout = QVBoxLayout(conf_tab)
        conf_layout.setContentsMargins(0, 8, 0, 0)
        conf_layout.setSpacing(8)

        conf_bar = QHBoxLayout()
        self.btn_reclassify_conf = QPushButton("Reclassify Selected...")
        self.btn_reclassify_conf.setProperty("accent", "primary")
        self.btn_set_avatar = QPushButton("Set Selected as Avatar")
        self.btn_unassign_sel = QPushButton("Remove Selected from Person")
        self.btn_ignore_conf = QPushButton("Ignore Selected")
        self.btn_ignore_conf.setToolTip(
            "Move selected face(s) to Ignored Faces and queue removal of the face tag from the photo"
        )
        conf_bar.addWidget(self.btn_reclassify_conf)
        conf_bar.addWidget(self.btn_set_avatar)
        conf_bar.addWidget(self.btn_unassign_sel)
        conf_bar.addWidget(self.btn_ignore_conf)
        conf_bar.addStretch(1)

        self.conf_sort_combo = QComboBox()
        self.conf_sort_combo.addItem("Sort: Newest Added", "added_desc")
        self.conf_sort_combo.addItem("Sort: Outliers / Least Similar First", "outliers_first")
        self.conf_sort_combo.addItem("Sort: Date (Newest First)", "date_desc")
        self.conf_sort_combo.addItem("Sort: Date (Oldest First)", "date_asc")
        self.conf_sort_combo.addItem("Sort: Visual Groups (Life Stages / Looks)", "visual_groups")
        self.conf_sort_combo.addItem("Sort: Folder & Filename (A–Z)", "folder_az")
        self.conf_sort_combo.setToolTip(
            "Sort confirmed faces to verify tags:\n"
            "• Outliers / Least Similar First: floats potential mistags and unusual shots to the top.\n"
            "• Date: walks chronologically through photos (uses filename dates when present, else file date).\n"
            "• Visual Groups (Life Stages / Looks): groups visually similar eras together in chronological order.\n"
            "• Folder & Filename: keeps event folders grouped together."
        )
        self.conf_sort_combo.currentIndexChanged.connect(
            lambda _: self._apply_confirmed_sort(preserve_scroll=False)
        )
        conf_bar.addWidget(self.conf_sort_combo)
        conf_layout.addLayout(conf_bar)

        self.confirmed_grid = FaceGridView(thumb_cache, confirmed_mode=True)
        conf_layout.addWidget(self.confirmed_grid, 1)

        self.btn_reclassify_conf.clicked.connect(
            lambda: self._emit_if_selected(
                self.confirmed_grid, self.confirmed_grid.face_assign_requested
            )
        )
        self.btn_set_avatar.clicked.connect(self._on_set_avatar_selected)
        self.btn_unassign_sel.clicked.connect(
            lambda: self._emit_if_selected(
                self.confirmed_grid, self.confirmed_grid.face_unassign_requested
            )
        )
        self.btn_ignore_conf.clicked.connect(
            lambda: self._emit_if_selected(
                self.confirmed_grid, self.confirmed_grid.face_ignore_requested
            )
        )

        # --- Suggestions Tab ---
        sugg_tab = QWidget()
        sugg_layout = QVBoxLayout(sugg_tab)
        sugg_layout.setContentsMargins(0, 8, 0, 0)
        sugg_layout.setSpacing(8)

        sugg_bar = QHBoxLayout()
        self.btn_confirm_all = QPushButton("Confirm All Above Threshold")
        self.btn_confirm_all.setProperty("accent", "success")
        self.btn_confirm_all.clicked.connect(self._on_confirm_all)

        self.btn_confirm_sel = QPushButton("Confirm Selected (✓)")
        self.btn_confirm_sel.setProperty("accent", "primary")
        self.btn_confirm_sel.clicked.connect(
            lambda: self._emit_if_selected(
                self.suggestions_grid, self.suggestions_grid.face_confirm_requested
            )
        )

        self.btn_reject_sel = QPushButton("Reject Selected (✗)")
        self.btn_reject_sel.setProperty("accent", "danger")
        self.btn_reject_sel.clicked.connect(
            lambda: self._emit_if_selected(
                self.suggestions_grid, self.suggestions_grid.face_reject_requested
            )
        )

        self.btn_reclassify_sugg = QPushButton("Assign Selected to Different Person...")
        self.btn_reclassify_sugg.clicked.connect(
            lambda: self._emit_if_selected(
                self.suggestions_grid, self.suggestions_grid.face_assign_requested
            )
        )

        self.btn_ignore_sugg = QPushButton("Ignore Selected")
        self.btn_ignore_sugg.setToolTip(
            "Move selected face(s) to Ignored Faces (not someone to tag)"
        )
        self.btn_ignore_sugg.clicked.connect(
            lambda: self._emit_if_selected(
                self.suggestions_grid, self.suggestions_grid.face_ignore_requested
            )
        )

        self.threshold_hint = QLabel("")
        self.threshold_hint.setStyleSheet("color: #9CA6BC;")

        sugg_bar.addWidget(self.btn_confirm_all)
        sugg_bar.addWidget(self.btn_confirm_sel)
        sugg_bar.addWidget(self.btn_reject_sel)
        sugg_bar.addWidget(self.btn_reclassify_sugg)
        sugg_bar.addWidget(self.btn_ignore_sugg)
        sugg_bar.addStretch(1)

        self.sugg_sort_combo = QComboBox()
        self.sugg_sort_combo.addItem("Sort: Highest Match %", "score_desc")
        self.sugg_sort_combo.addItem("Sort: Outliers / Least Similar First", "outliers_first")
        self.sugg_sort_combo.addItem("Sort: Date (Newest First)", "date_desc")
        self.sugg_sort_combo.addItem("Sort: Date (Oldest First)", "date_asc")
        self.sugg_sort_combo.addItem("Sort: Visual Groups (Life Stages / Looks)", "visual_groups")
        self.sugg_sort_combo.addItem("Sort: Folder & Filename (A–Z)", "folder_az")
        self.sugg_sort_combo.setToolTip(
            "Sort pending suggestions:\n"
            "• Highest Match %: strongest matches first (default).\n"
            "• Outliers / Least Similar First: lowest match % and unusual faces first.\n"
            "• Date: chronological order (uses filename dates when present, else file date).\n"
            "• Visual Groups (Life Stages / Looks): groups visually similar looks/eras together.\n"
            "• Folder & Filename: keeps event folders grouped together."
        )
        self.sugg_sort_combo.currentIndexChanged.connect(
            lambda _: self._apply_suggested_sort(preserve_scroll=False)
        )
        sugg_bar.addWidget(self.sugg_sort_combo)
        sugg_bar.addWidget(self.threshold_hint)
        sugg_layout.addLayout(sugg_bar)

        self.suggestions_grid = FaceGridView(thumb_cache, suggestion_mode=True)
        sugg_layout.addWidget(self.suggestions_grid, 1)

        self.tabs.addTab(conf_tab, "Confirmed (0)")
        self.tabs.addTab(sugg_tab, "Suggestions (0)")
        layout.addWidget(self.tabs, 1)

    @staticmethod
    def _emit_if_selected(grid: FaceGridView, signal) -> None:
        ids = grid.selected_face_ids()
        if ids:
            signal.emit(ids)

    def _on_set_avatar_selected(self) -> None:
        ids = self.confirmed_grid.selected_face_ids()
        if ids:
            self.confirmed_grid.face_set_avatar_requested.emit(ids[0])

    def _on_rename(self) -> None:
        if self.current_person_id is not None:
            self.rename_clicked.emit(self.current_person_id)

    def _on_merge(self) -> None:
        if self.current_person_id is not None:
            self.merge_clicked.emit(self.current_person_id)

    def _on_delete(self) -> None:
        if self.current_person_id is not None:
            self.delete_clicked.emit(self.current_person_id)

    def _on_save_person(self) -> None:
        if self.current_person_id is not None:
            self.save_person_tags_clicked.emit(self.current_person_id)

    def _on_confirm_all(self) -> None:
        if self.current_person_id is not None:
            self.confirm_all_above_threshold.emit(self.current_person_id)

    def set_thumb_size(self, thumb_size: int) -> None:
        self.confirmed_grid.set_thumb_size(thumb_size)
        self.suggestions_grid.set_thumb_size(thumb_size)

    def set_confirmed_sort_cb(
        self, cb: Optional[Callable[[int, List[FaceRecord], str], List[FaceRecord]]]
    ) -> None:
        self._confirmed_sort_cb = cb

    def set_suggested_sort_cb(
        self, cb: Optional[Callable[[int, List[FaceRecord], str], List[FaceRecord]]]
    ) -> None:
        self._suggested_sort_cb = cb

    def _apply_confirmed_sort(self, preserve_scroll: bool = False) -> None:
        faces = list(self._raw_confirmed_faces)
        mode = str(self.conf_sort_combo.currentData() or "added_desc")
        if (
            self._confirmed_sort_cb is not None
            and self.current_person_id is not None
            and faces
            and mode != "added_desc"
        ):
            faces = self._confirmed_sort_cb(self.current_person_id, faces, mode)
        self.confirmed_grid.set_faces(faces, preserve_scroll=preserve_scroll)

    def _apply_suggested_sort(self, preserve_scroll: bool = False) -> None:
        faces = list(self._raw_suggested_faces)
        mode = str(self.sugg_sort_combo.currentData() or "score_desc")
        if (
            self._suggested_sort_cb is not None
            and self.current_person_id is not None
            and faces
            and mode != "score_desc"
        ):
            faces = self._suggested_sort_cb(self.current_person_id, faces, mode)
        self.suggestions_grid.set_faces(faces, preserve_scroll=preserve_scroll)

    def load_person(
        self,
        person: PersonSummary,
        confirmed_faces: List[FaceRecord],
        suggested_faces: List[FaceRecord],
        threshold: float,
        dirty_count: int = 0,
    ) -> None:
        same_person = self.current_person_id == person.id
        self.current_person_id = person.id
        self._raw_confirmed_faces = list(confirmed_faces)
        self._raw_suggested_faces = list(suggested_faces)
        self.avatar_label.setPixmap(self._cache.get(person.cover_thumbnail, 64, circular=True))
        self.name_label.setText(person.name)
        self.stats_label.setText(
            f"{len(confirmed_faces)} confirmed  •  {len(suggested_faces)} pending suggestions"
        )
        self.btn_save_person.setText(f"Save Pending ({dirty_count})")
        self.btn_save_person.setEnabled(dirty_count > 0)
        self.threshold_hint.setText(f"Threshold: {int(round(threshold * 100))}% cosine similarity")

        self.tabs.setTabText(0, f"Confirmed ({len(confirmed_faces)})")
        self.tabs.setTabText(1, f"Suggestions ({len(suggested_faces)})")

        self._apply_confirmed_sort(preserve_scroll=same_person)
        self._apply_suggested_sort(preserve_scroll=same_person)
        self.btn_confirm_all.setEnabled(len(suggested_faces) > 0)


# ----------------------------------------------------------------------
# Unnamed Clusters View
# ----------------------------------------------------------------------


class ClickableThumbLabel(QLabel):
    clicked = pyqtSignal(object)          # FaceRecord
    assign_face_requested = pyqtSignal(int)  # face_id
    ignore_face_requested = pyqtSignal(int)  # face_id

    def __init__(self, face: FaceRecord, pixmap: QPixmap, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._face = face
        self.setPixmap(pixmap)
        self.setFixedSize(pixmap.size())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        guess_line = (
            f"\nBest guess: {face.suggested_person_name} ({int(round(face.suggestion_score * 100))}%)"
            if face.suggested_person_name
            else ""
        )
        self.setToolTip(
            f"{Path(face.photo_path).name}{guess_line}\nClick to preview full photo • Right-click for options"
        )
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            face = self._face
            super().mousePressEvent(event)
            self.clicked.emit(face)
            return
        super().mousePressEvent(event)

    def _show_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        act_prev = QAction("Preview Full Photo", self)
        act_prev.triggered.connect(lambda: self.clicked.emit(self._face))
        menu.addAction(act_prev)

        act_assign = QAction("Assign This Face to Person...", self)
        act_assign.triggered.connect(lambda: self.assign_face_requested.emit(self._face.id))
        menu.addAction(act_assign)

        act_ignore = QAction("Ignore This Face", self)
        act_ignore.triggered.connect(lambda: self.ignore_face_requested.emit(self._face.id))
        menu.addAction(act_ignore)
        menu.exec(self.mapToGlobal(pos))


class ClusterRowCard(QFrame):
    tag_cluster = pyqtSignal(list, str)   # face_ids, person_name
    inspect_cluster = pyqtSignal(list)    # List[FaceRecord]
    ignore_cluster = pyqtSignal(list)     # face_ids
    preview_face = pyqtSignal(object)     # FaceRecord
    assign_single_face = pyqtSignal(list) # [face_id]
    ignore_single_face = pyqtSignal(list) # [face_id]

    def __init__(
        self,
        faces: List[FaceRecord],
        existing_people_names: Sequence[str],
        thumb_cache: ThumbnailCache,
        thumb_size: int = 110,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._faces = faces
        self._thumb_size = max(72, min(220, int(thumb_size)))
        self.setStyleSheet(
            """
            ClusterRowCard {
                background-color: #1D202A;
                border: 1px solid #2D3344;
                border-radius: 10px;
            }
            """
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        # Top control row
        top = QHBoxLayout()
        top.setSpacing(8)

        count_lbl = QLabel(f"{len(faces)} similar face{'s' if len(faces) != 1 else ''}")
        count_lbl.setStyleSheet("font-weight: 600; color: #DCE3F2; font-size: 13px;")
        top.addWidget(count_lbl)

        # Best guess for this cluster (highest-scoring face match, even if below threshold)
        best_guess: Optional[Tuple[str, float]] = None
        for f in faces:
            if f.suggested_person_name:
                if best_guess is None or f.suggestion_score > best_guess[1]:
                    best_guess = (f.suggested_person_name, f.suggestion_score)

        if best_guess is not None:
            g_name, g_score = best_guess
            pct = int(round(g_score * 100))
            btn_guess = QPushButton(f"✓ Tag as {g_name} ({pct}%)")
            btn_guess.setToolTip(
                f"One-click: immediately tag all {len(faces)} face(s) in this cluster as '{g_name}'"
            )
            if pct >= 70:
                bg, bg_hov, border = "#1F7A46", "#259656", "#2ECC71"
            elif pct >= 55:
                bg, bg_hov, border = "#8A5409", "#A6650B", "#F59E0B"
            else:
                bg, bg_hov, border = "#2A3244", "#364158", "#64748B"
            btn_guess.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: {bg}; border: 1px solid {border};
                    border-radius: 12px; padding: 5px 12px; color: #FFFFFF;
                    font-size: 12px; font-weight: 700;
                }}
                QPushButton:hover {{ background-color: {bg_hov}; }}
                """
            )
            btn_guess.clicked.connect(lambda _=False, n=g_name: self._tag_as_guess(n))
            top.addWidget(btn_guess)

        self.name_combo = QComboBox()
        self.name_combo.setEditable(True)
        self.name_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.name_combo.setMinimumWidth(220)
        self.name_combo.addItems(list(existing_people_names))
        self.name_combo.setCurrentIndex(-1)
        if best_guess is not None:
            g_name, g_score = best_guess
            self.name_combo.lineEdit().setPlaceholderText(
                f"Or type another name..."
            )
        else:
            self.name_combo.lineEdit().setPlaceholderText("Who is this? Type a name...")
        completer = QCompleter(list(existing_people_names), self.name_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.name_combo.setCompleter(completer)
        self.name_combo.lineEdit().returnPressed.connect(self._on_tag)
        top.addWidget(self.name_combo)

        btn_tag = QPushButton("Tag Cluster")
        btn_tag.setProperty("accent", "primary")
        btn_tag.clicked.connect(self._on_tag)
        top.addWidget(btn_tag)

        btn_inspect = QPushButton("Inspect All")
        btn_inspect.clicked.connect(lambda: self.inspect_cluster.emit(self._faces))
        top.addWidget(btn_inspect)

        btn_ignore = QPushButton("Ignore")
        btn_ignore.clicked.connect(lambda: self.ignore_cluster.emit([f.id for f in self._faces]))
        top.addWidget(btn_ignore)

        top.addStretch(1)
        outer.addLayout(top)

        # Full-width horizontally scrollable strip of faces (fills ultrawide monitors)
        max_inline = 40
        ts = self._thumb_size
        strip_scroll = QScrollArea()
        strip_scroll.setWidgetResizable(True)
        strip_scroll.setFrameShape(QFrame.Shape.NoFrame)
        strip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        strip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        strip_scroll.setFixedHeight(ts + 18)
        strip_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        strip_host = QWidget()
        strip_host.setStyleSheet("background: transparent;")
        strip = QHBoxLayout(strip_host)
        strip.setContentsMargins(0, 2, 0, 2)
        strip.setSpacing(8)
        for face in faces[:max_inline]:
            pix = thumb_cache.get(face.thumbnail_path, ts, circular=False)
            lbl = ClickableThumbLabel(face, pix)
            lbl.clicked.connect(self.preview_face.emit)
            lbl.assign_face_requested.connect(lambda fid: self.assign_single_face.emit([fid]))
            lbl.ignore_face_requested.connect(lambda fid: self.ignore_single_face.emit([fid]))
            strip.addWidget(lbl)
        if len(faces) > max_inline:
            more = QPushButton(f"+{len(faces) - max_inline}\nmore")
            more.setFixedSize(max(76, int(ts * 0.78)), ts)
            more.setCursor(Qt.CursorShape.PointingHandCursor)
            more.setStyleSheet(
                "background-color: #252A38; border: 1px solid #3A4256; border-radius: 8px; "
                "color: #A6B0C6; font-weight: 600;"
            )
            more.clicked.connect(lambda: self.inspect_cluster.emit(self._faces))
            strip.addWidget(more)
        strip.addStretch(1)
        strip_scroll.setWidget(strip_host)
        outer.addWidget(strip_scroll)

    def _tag_as_guess(self, name: str) -> None:
        if name:
            self.tag_cluster.emit([f.id for f in self._faces], name)

    def _on_tag(self) -> None:
        name = self.name_combo.currentText().strip()
        if name:
            self.tag_cluster.emit([f.id for f in self._faces], name)


class FolderFilterPanel(QWidget):
    """
    Reusable hierarchical folder filter tree (All Folders + source folders +
    nested subfolders + Include subfolders checkbox) for filtering face grids
    and unnamed clusters by folder.
    """

    filter_changed = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._selected_folder: Optional[str] = None
        self._selected_norm: Optional[str] = None
        self._selected_pref: Optional[str] = None
        self.setMinimumWidth(190)
        self.setMaximumWidth(340)

        fl = QVBoxLayout(self)
        fl.setContentsMargins(0, 0, 4, 0)
        fl.setSpacing(6)

        hdr = QLabel("Filter by Folder")
        hdr.setStyleSheet("font-weight: 600; color: #C6CEDE; padding: 2px 4px;")
        fl.addWidget(hdr)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setStyleSheet(
            """
            QTreeWidget {
                background-color: #1B1E26;
                border: 1px solid #2B303D;
                border-radius: 8px;
                padding: 4px;
            }
            QTreeWidget::item {
                padding: 4px 6px;
                border-radius: 4px;
            }
            QTreeWidget::item:selected {
                background-color: #2B3B5C;
                color: #FFFFFF;
            }
            QTreeWidget::item:hover:!selected {
                background-color: #232734;
            }
            """
        )
        self.tree.currentItemChanged.connect(self._on_selected)
        fl.addWidget(self.tree, 1)

        self.chk_subfolders = QCheckBox("Include subfolders")
        self.chk_subfolders.setChecked(True)
        self.chk_subfolders.toggled.connect(lambda _: self.filter_changed.emit())
        fl.addWidget(self.chk_subfolders)

    def selected_folder(self) -> Optional[str]:
        return self._selected_folder

    def include_subfolders(self) -> bool:
        return self.chk_subfolders.isChecked()

    def matches_path(self, photo_path: str) -> bool:
        if not self._selected_norm:
            return True
        norm_p = os.path.normcase(os.path.normpath(photo_path))
        if self.chk_subfolders.isChecked():
            return norm_p.startswith(self._selected_pref or "")
        return os.path.normcase(os.path.dirname(norm_p)) == self._selected_norm

    def _set_selected_cache(self, folder: Optional[str]) -> None:
        self._selected_folder = folder
        if folder:
            nf = os.path.normcase(os.path.normpath(folder))
            self._selected_norm = nf
            self._selected_pref = nf if nf.endswith(os.sep) else nf + os.sep
        else:
            self._selected_norm = None
            self._selected_pref = None

    def set_folder_tree(
        self,
        source_folders: Sequence[str],
        indexed_folder_counts: Dict[str, Tuple[int, int]],
    ) -> None:
        prev_selected = self._selected_folder
        self.tree.blockSignals(True)
        self.tree.clear()

        total_photos = sum(c for c, _ in indexed_folder_counts.values())
        root_all = QTreeWidgetItem([f"All Folders ({total_photos:,})"])
        root_all.setData(0, Qt.ItemDataRole.UserRole, None)
        self.tree.addTopLevelItem(root_all)

        norm_sources = [os.path.normpath(os.path.abspath(f)) for f in source_folders]
        anchors: List[str] = list(dict.fromkeys(norm_sources))
        for folder in sorted(indexed_folder_counts.keys()):
            f_low = os.path.normcase(folder)
            matched = False
            for a in anchors:
                a_low = os.path.normcase(a)
                pref = a_low if a_low.endswith(os.sep) else a_low + os.sep
                if f_low == a_low or f_low.startswith(pref):
                    matched = True
                    break
            if not matched:
                anchors.append(folder)

        # O(F * depth) bottom-up accumulation instead of O(F^2) scans
        subtree_totals: Dict[str, int] = {}
        for f, (cnt, _) in indexed_folder_counts.items():
            cur = os.path.normpath(f)
            while True:
                k = os.path.normcase(cur)
                subtree_totals[k] = subtree_totals.get(k, 0) + cnt
                parent_dir = os.path.dirname(cur)
                if parent_dir == cur:
                    break
                cur = parent_dir

        def _subtree_count(dir_path: str) -> int:
            return subtree_totals.get(os.path.normcase(os.path.normpath(dir_path)), 0)

        selected_item: Optional[QTreeWidgetItem] = root_all if prev_selected is None else None
        node_map: Dict[str, QTreeWidgetItem] = {}

        for anchor in anchors:
            tot = _subtree_count(anchor)
            anchor_item = QTreeWidgetItem([f"{anchor} ({tot:,})"])
            anchor_item.setData(0, Qt.ItemDataRole.UserRole, anchor)
            anchor_item.setToolTip(0, anchor)
            self.tree.addTopLevelItem(anchor_item)
            node_map[os.path.normcase(anchor)] = anchor_item
            if prev_selected and os.path.normcase(prev_selected) == os.path.normcase(anchor):
                selected_item = anchor_item

            a_low = os.path.normcase(anchor)
            a_pref = a_low if a_low.endswith(os.sep) else a_low + os.sep
            subfolders = sorted(
                f for f in indexed_folder_counts.keys() if os.path.normcase(f).startswith(a_pref)
            )
            for sub in subfolders:
                rel = os.path.relpath(sub, anchor)
                parts = Path(rel).parts
                cur_path = anchor
                parent_item = anchor_item
                for part in parts:
                    cur_path = os.path.normpath(os.path.join(cur_path, part))
                    cur_key = os.path.normcase(cur_path)
                    if cur_key not in node_map:
                        s_tot = _subtree_count(cur_path)
                        child_item = QTreeWidgetItem([f"{part} ({s_tot:,})"])
                        child_item.setData(0, Qt.ItemDataRole.UserRole, cur_path)
                        child_item.setToolTip(0, cur_path)
                        parent_item.addChild(child_item)
                        node_map[cur_key] = child_item
                        if prev_selected and cur_key == os.path.normcase(prev_selected):
                            selected_item = child_item
                    parent_item = node_map[cur_key]
            anchor_item.setExpanded(True)

        if selected_item is None:
            selected_item = root_all
            self._set_selected_cache(None)
        self.tree.setCurrentItem(selected_item)
        self.tree.blockSignals(False)

    def _on_selected(
        self, current: Optional[QTreeWidgetItem], _prev: Optional[QTreeWidgetItem]
    ) -> None:
        if current is None:
            return
        self._set_selected_cache(current.data(0, Qt.ItemDataRole.UserRole))
        self.filter_changed.emit()


class UnnamedClustersWidget(QWidget):
    """Displays auto-clustered groups of similar unassigned faces with one-shot naming."""

    recluster_requested = pyqtSignal(float)               # distance_threshold
    tag_cluster_requested = pyqtSignal(list, str)         # face_ids, person_name
    ignore_cluster_requested = pyqtSignal(list)           # face_ids
    preview_face_requested = pyqtSignal(object)           # FaceRecord
    preview_cluster_face_requested = pyqtSignal(object, list)  # FaceRecord, List[FaceRecord]
    assign_single_requested = pyqtSignal(list)            # [face_id]
    confirm_inspected_faces_requested = pyqtSignal(list, str)  # face_ids, person_name (stays in inspect view)
    remove_from_cluster_requested = pyqtSignal(list, str)      # face_ids, rejected_person_name (stays in inspect view)
    inspect_back_requested = pyqtSignal(bool)                  # dirty
    thumb_size_changed = pyqtSignal(int)                  # thumb_size px
    sort_mode_changed = pyqtSignal(str)                   # 'guess_desc' or 'size_desc'

    PAGE_SIZE = 60

    def __init__(self, thumb_cache: ThumbnailCache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cache = thumb_cache
        self._attach_guesses_cb: Optional[Callable[[Sequence[FaceRecord]], None]] = None
        self._raw_clusters: List[Tuple[int, List[FaceRecord]]] = []
        self._all_clusters: List[Tuple[int, List[FaceRecord]]] = []
        self._people_names: List[str] = []
        self._inspected_faces: List[FaceRecord] = []
        self._insp_best_guess_name: Optional[str] = None
        self._inspect_dirty: bool = False
        self._shown_count = 0
        self._thumb_size = 110

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 10)
        layout.setSpacing(10)

        # Top bar
        top = QHBoxLayout()
        self.title_lbl = QLabel("Unnamed Face Clusters")
        self.title_lbl.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF;")
        top.addWidget(self.title_lbl)

        self.summary_lbl = QLabel("")
        self.summary_lbl.setStyleSheet("color: #9CA6BC; margin-left: 8px;")
        top.addWidget(self.summary_lbl)
        top.addStretch(1)

        self.btn_folders_toggle = QPushButton("Folders")
        self.btn_folders_toggle.setCheckable(True)
        self.btn_folders_toggle.setChecked(True)
        self.btn_folders_toggle.setToolTip("Show or hide the folder filter sidebar")
        top.addWidget(self.btn_folders_toggle)

        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Sort: Best Guess %", "guess_desc")
        self.sort_combo.addItem("Sort: Cluster Size", "size_desc")
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        top.addWidget(self.sort_combo)

        top.addWidget(QLabel("  Clustering:"))
        lbl_strict = QLabel("Stricter")
        lbl_strict.setStyleSheet("color: #8C96AE; font-size: 11px;")
        lbl_strict.setToolTip("Lower values = purer, smaller clusters (fewer mixed people)")
        top.addWidget(lbl_strict)
        self.dist_slider = QSlider(Qt.Orientation.Horizontal)
        self.dist_slider.setRange(30, 65)  # 0.30 .. 0.65 cosine distance
        self.dist_slider.setValue(45)
        self.dist_slider.setFixedWidth(120)
        self.dist_slider.setToolTip(
            "Left (Stricter / purer clusters)  ←→  Right (Looser / bigger clusters)"
        )
        self.dist_val_lbl = QLabel("0.45")
        self.dist_val_lbl.setFixedWidth(36)
        self.dist_val_lbl.setStyleSheet("font-weight: 600; color: #7FB0FF;")
        self.dist_slider.valueChanged.connect(
            lambda v: self.dist_val_lbl.setText(f"{v / 100.0:.2f}")
        )
        top.addWidget(self.dist_slider)
        lbl_loose = QLabel("Looser")
        lbl_loose.setStyleSheet("color: #8C96AE; font-size: 11px;")
        lbl_loose.setToolTip("Higher values = larger clusters across more angles/ages")
        top.addWidget(lbl_loose)
        top.addWidget(self.dist_val_lbl)

        self.btn_recluster = QPushButton("Re-cluster Faces")
        self.btn_recluster.setProperty("accent", "primary")
        self.btn_recluster.clicked.connect(
            lambda: self.recluster_requested.emit(self.dist_slider.value() / 100.0)
        )
        top.addWidget(self.btn_recluster)
        layout.addLayout(top)

        # Splitter: Left Folder Filter Tree | Right Cluster Stack
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.folder_filter = FolderFilterPanel()
        self.folder_filter.filter_changed.connect(self._apply_folder_filter)
        self.btn_folders_toggle.toggled.connect(self.folder_filter.setVisible)
        self.splitter.addWidget(self.folder_filter)

        # Stacked widget: page 0 = cluster cards list, page 1 = inspect single cluster grid
        self.stack = QStackedWidget()

        # Page 0: Scrollable list of cluster cards
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 6, 0)
        self.cards_layout.setSpacing(10)
        self.cards_layout.addStretch(1)
        self.scroll.setWidget(self.cards_container)
        self.stack.addWidget(self.scroll)

        # Page 1: Single cluster inspection grid
        inspect_page = QWidget()
        insp_layout = QVBoxLayout(inspect_page)
        insp_layout.setContentsMargins(0, 0, 0, 0)
        insp_layout.setSpacing(8)

        insp_bar = QHBoxLayout()
        btn_back = QPushButton("← Back to Clusters")
        btn_back.clicked.connect(self._close_inspect)
        insp_bar.addWidget(btn_back)

        self.insp_label = QLabel("")
        self.insp_label.setStyleSheet("font-weight: 600; font-size: 14px; color: #FFFFFF;")
        insp_bar.addWidget(self.insp_label)

        self.insp_sort_combo = QComboBox()
        self.insp_sort_combo.addItem("Sort: Mismatches & Lowest % First", "suspects_first")
        self.insp_sort_combo.addItem("Sort: Group by Suggested Person", "group_person")
        self.insp_sort_combo.addItem("Sort: Highest % First", "score_desc")
        self.insp_sort_combo.setToolTip(
            "Choose how faces inside this cluster are ordered:\n"
            "• Mismatches & Lowest % First: puts suspected wrong people & weak matches at the top so you can spot and remove them fast.\n"
            "• Group by Suggested Person: groups all faces by their individual suggested name so you can Shift-select a whole subgroup.\n"
            "• Highest % First: strongest matches to the cluster's person at the top."
        )
        self.insp_sort_combo.currentIndexChanged.connect(self._apply_inspect_sort)
        insp_bar.addWidget(self.insp_sort_combo)

        insp_bar.addStretch(1)

        btn_remove_sel = QPushButton("Remove Selected from Cluster")
        btn_remove_sel.setToolTip(
            "Detach selected faces from this cluster (keeps them unassigned so you can tag them later)"
        )
        btn_remove_sel.clicked.connect(self._remove_inspected_selected)
        insp_bar.addWidget(btn_remove_sel)

        btn_assign_sel = QPushButton("Assign Selected...")
        btn_assign_sel.clicked.connect(self._assign_inspected_selected)
        insp_bar.addWidget(btn_assign_sel)

        btn_ignore_sel = QPushButton("Ignore Selected")
        btn_ignore_sel.clicked.connect(self._ignore_inspected_selected)
        insp_bar.addWidget(btn_ignore_sel)
        insp_layout.addLayout(insp_bar)

        # Row 2: Direct cluster naming & best-guess confirmation bar (no need to go back!)
        insp_tag_bar = QHBoxLayout()
        insp_tag_bar.setSpacing(8)

        self.insp_btn_guess = QPushButton("")
        self.insp_btn_guess.setVisible(False)
        self.insp_btn_guess.clicked.connect(self._fill_inspected_guess)
        insp_tag_bar.addWidget(self.insp_btn_guess)

        self.insp_name_combo = QComboBox()
        self.insp_name_combo.setEditable(True)
        self.insp_name_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.insp_name_combo.setMinimumWidth(240)
        self.insp_name_combo.lineEdit().setPlaceholderText("Who is this? Type a name...")
        self.insp_name_combo.lineEdit().returnPressed.connect(self._tag_inspected_cluster)
        self.insp_name_combo.editTextChanged.connect(self._update_inspect_confirm_mode)
        insp_tag_bar.addWidget(self.insp_name_combo)

        self.insp_btn_tag_all = QPushButton("✓ Tag Entire Cluster")
        self.insp_btn_tag_all.setProperty("accent", "primary")
        self.insp_btn_tag_all.clicked.connect(self._tag_inspected_cluster)
        insp_tag_bar.addWidget(self.insp_btn_tag_all)

        self.insp_btn_ignore_all = QPushButton("Ignore Entire Cluster")
        self.insp_btn_ignore_all.clicked.connect(self._ignore_inspected_cluster)
        insp_tag_bar.addWidget(self.insp_btn_ignore_all)

        insp_tag_bar.addStretch(1)
        insp_layout.addLayout(insp_tag_bar)

        self.inspect_grid = FaceGridView(thumb_cache, cluster_inspect_mode=True)
        self.inspect_grid.face_preview_requested.connect(
            lambda face: self.preview_cluster_face_requested.emit(
                face, list(self._inspected_faces)
            )
        )
        self.inspect_grid.face_confirm_requested.connect(self._on_inspect_confirm_faces)
        self.inspect_grid.face_reject_requested.connect(self._on_inspect_remove_faces)
        insp_layout.addWidget(self.inspect_grid, 1)
        self.stack.addWidget(inspect_page)
        self.splitter.addWidget(self.stack)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([230, 840])

        layout.addWidget(self.splitter, 1)

    def set_attach_guesses_cb(
        self, cb: Optional[Callable[[Sequence[FaceRecord]], None]]
    ) -> None:
        self._attach_guesses_cb = cb

    def set_folder_tree(
        self,
        source_folders: Sequence[str],
        indexed_folder_counts: Dict[str, Tuple[int, int]],
    ) -> None:
        self.folder_filter.set_folder_tree(source_folders, indexed_folder_counts)

    def _apply_folder_filter(self) -> None:
        self._rebuild_filtered_clusters()

    def set_thumb_size(self, thumb_size: int, rebuild: bool = True) -> None:
        new_sz = max(72, min(260, int(thumb_size)))
        if new_sz == self._thumb_size:
            return
        self._thumb_size = new_sz
        self.inspect_grid.set_thumb_size(new_sz)
        if rebuild and self._raw_clusters:
            self._rebuild_filtered_clusters()

    def _remove_inspected_selected(self) -> None:
        ids = self.inspect_grid.selected_face_ids()
        if ids:
            self._on_inspect_remove_faces(ids)

    def _assign_inspected_selected(self) -> None:
        ids = self.inspect_grid.selected_face_ids()
        if ids:
            self.inspect_grid.face_assign_requested.emit(ids)

    def _ignore_inspected_selected(self) -> None:
        ids = self.inspect_grid.selected_face_ids()
        if ids:
            self.inspect_grid.face_ignore_requested.emit(ids)

    def _active_inspect_target_name(self) -> str:
        typed = self.insp_name_combo.currentText().strip()
        if typed:
            return typed
        return self._insp_best_guess_name or ""

    def _update_inspect_confirm_mode(self) -> None:
        self.inspect_grid.set_cluster_has_confirm(bool(self._active_inspect_target_name()))

    def _remove_faces_from_inspect_in_place(self, face_ids: Sequence[int]) -> None:
        rm = set(int(fid) for fid in face_ids)
        if not rm:
            return
        sb = self.inspect_grid.verticalScrollBar()
        scroll_val = sb.value() if sb is not None else 0
        self._inspected_faces = [f for f in self._inspected_faces if f.id not in rm]
        self._inspect_dirty = True
        if not self._inspected_faces:
            self._close_inspect()
            return
        self.insp_label.setText(
            f"Inspecting cluster ({len(self._inspected_faces)} face{'s' if len(self._inspected_faces) != 1 else ''})"
        )
        if self._insp_best_guess_name:
            self.insp_btn_guess.setToolTip(
                f"One-click: immediately tag all {len(self._inspected_faces)} remaining face(s) "
                f"in this cluster as '{self._insp_best_guess_name}'"
            )
        self.inspect_grid.set_faces(self._inspected_faces, preserve_scroll=True)

    def _on_inspect_confirm_faces(self, face_ids: List[int]) -> None:
        target = self._active_inspect_target_name()
        if not face_ids or not target:
            return
        self.confirm_inspected_faces_requested.emit(list(face_ids), target)
        self._remove_faces_from_inspect_in_place(face_ids)

    def _on_inspect_remove_faces(self, face_ids: List[int]) -> None:
        if not face_ids:
            return
        rejected_name = self._insp_best_guess_name or ""
        self.remove_from_cluster_requested.emit(list(face_ids), rejected_name)
        self._remove_faces_from_inspect_in_place(face_ids)

    def _close_inspect(self) -> None:
        was_dirty = self._inspect_dirty
        self._inspect_dirty = False
        self.stack.setCurrentIndex(0)
        if was_dirty:
            self.inspect_back_requested.emit(True)

    def set_sort_mode(self, mode: str) -> None:
        self.sort_combo.blockSignals(True)
        for i in range(self.sort_combo.count()):
            if self.sort_combo.itemData(i) == mode:
                self.sort_combo.setCurrentIndex(i)
                break
        self.sort_combo.blockSignals(False)

    def current_sort_mode(self) -> str:
        return str(self.sort_combo.currentData() or "guess_desc")

    def _on_sort_changed(self) -> None:
        mode = self.current_sort_mode()
        self.sort_mode_changed.emit(mode)
        if self._raw_clusters:
            self._rebuild_filtered_clusters()

    @staticmethod
    def _cluster_best_score(faces: Sequence[FaceRecord]) -> float:
        best = -1.0
        for f in faces:
            if f.suggested_person_name and f.suggestion_score > best:
                best = f.suggestion_score
        return best

    def is_inspecting(self) -> bool:
        return self.stack.currentIndex() == 1

    def set_clusters(
        self,
        clusters: List[Tuple[int, List[FaceRecord]]],
        people_names: Sequence[str],
        preserve_state: bool = False,
    ) -> None:
        self._raw_clusters = list(clusters)
        self._people_names = list(people_names)
        if preserve_state and self.is_inspecting():
            fresh_by_id: Dict[int, FaceRecord] = {}
            for _, flist in clusters:
                for f in flist:
                    fresh_by_id[f.id] = f
            remaining = [
                fresh_by_id[f.id] for f in self._inspected_faces if f.id in fresh_by_id
            ]
            if remaining:
                self._inspected_faces = remaining
                self._inspect_dirty = True
                self.insp_label.setText(
                    f"Inspecting cluster ({len(remaining)} face{'s' if len(remaining) != 1 else ''})"
                )
                if self._insp_best_guess_name:
                    self.insp_btn_guess.setToolTip(
                        f"One-click: immediately tag all {len(remaining)} remaining face(s) "
                        f"in this cluster as '{self._insp_best_guess_name}'"
                    )
                self.inspect_grid.set_faces(self._inspected_faces, preserve_scroll=True)
                return
            self._inspect_dirty = False
        self._rebuild_filtered_clusters(preserve_scroll=preserve_state)

    def _rebuild_filtered_clusters(self, preserve_scroll: bool = False) -> None:
        sb = self.scroll.verticalScrollBar()
        saved_scroll = sb.value() if (preserve_scroll and sb is not None) else 0

        sel_folder = self.folder_filter.selected_folder()
        if sel_folder:
            filtered: List[Tuple[int, List[FaceRecord]]] = []
            for cid, flist in self._raw_clusters:
                kept = [f for f in flist if self.folder_filter.matches_path(f.photo_path)]
                if kept:
                    filtered.append((cid, kept))
            # Score any unscored faces in the selected folder so Best Guess % sorting
            # and buttons are complete even for singletons past the initial 4k cap.
            if self._attach_guesses_cb is not None and filtered:
                unscored: List[FaceRecord] = []
                for _, flist in filtered:
                    for f in flist[:3]:
                        if f.status == "unassigned" and not f.suggested_person_name:
                            unscored.append(f)
                    if len(unscored) >= 4000:
                        break
                if unscored:
                    self._attach_guesses_cb(unscored)
        else:
            filtered = list(self._raw_clusters)

        mode = self.current_sort_mode()
        ordered = list(filtered)
        if mode == "guess_desc":
            ordered.sort(
                key=lambda item: (-self._cluster_best_score(item[1]), -len(item[1]), item[0])
            )
        else:
            ordered.sort(
                key=lambda item: (-len(item[1]), -self._cluster_best_score(item[1]), item[0])
            )

        self._all_clusters = ordered
        self._shown_count = 0
        self.stack.setCurrentIndex(0)

        total_faces = sum(len(f) for _, f in ordered)
        multi = sum(1 for _, f in ordered if len(f) > 1)
        folder_suffix = f"  •  Folder: {os.path.basename(sel_folder) or sel_folder}" if sel_folder else ""
        self.summary_lbl.setText(
            f"{multi:,} multi-face cluster{'s' if multi != 1 else ''}  •  "
            f"{len(ordered):,} total groups  •  {total_faces:,} unassigned faces{folder_suffix}"
        )

        # Freeze repaints during card teardown + rebuild to prevent the brief
        # collapsed "grey box" flash when deleting and recreating ClusterRowCards.
        self.scroll.setUpdatesEnabled(False)
        self.cards_container.setUpdatesEnabled(False)
        try:
            self._clear_cards()
            if not ordered:
                empty_msg = (
                    "No unassigned faces in the selected folder."
                    if sel_folder
                    else (
                        "No unassigned faces to cluster.\n"
                        "Drag & drop photos or folders here for quick detection, use Quick Scan, "
                        "or configure permanent library folders."
                    )
                )
                empty = QLabel(empty_msg)
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setStyleSheet("color: #7D879E; font-size: 14px; padding: 60px;")
                self.cards_layout.insertWidget(0, empty)
            else:
                self._append_next_page()
        finally:
            self.cards_container.setUpdatesEnabled(True)
            self.scroll.setUpdatesEnabled(True)

        if preserve_scroll and saved_scroll > 0 and sb is not None:
            QTimer.singleShot(0, lambda v=saved_scroll: sb.setValue(min(v, sb.maximum())))

    def _clear_cards(self) -> None:
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _make_cluster_card(self, faces: List[FaceRecord]) -> ClusterRowCard:
        card = ClusterRowCard(
            faces, self._people_names, self._cache, thumb_size=self._thumb_size
        )
        card.tag_cluster.connect(self.tag_cluster_requested.emit)
        card.inspect_cluster.connect(self._open_inspect)
        card.ignore_cluster.connect(self.ignore_cluster_requested.emit)
        card.preview_face.connect(
            lambda face, flist=faces: self.preview_cluster_face_requested.emit(
                face, list(flist)
            )
        )
        card.assign_single_face.connect(self.assign_single_requested.emit)
        card.ignore_single_face.connect(self.ignore_cluster_requested.emit)
        return card

    def remove_faces_in_place(
        self,
        face_ids: Sequence[int],
        new_person_name: Optional[str] = None,
    ) -> None:
        """
        Surgically remove tagged/ignored face IDs from the current cluster cards
        (and Inspect All grid if open) in O(visible_cards) time — avoiding a full
        database re-query, 4,000-face rescore, and 60-card teardown/rebuild.
        """
        rm = {int(fid) for fid in face_ids}
        if not rm:
            return

        if new_person_name:
            clean_name = new_person_name.strip()
            if clean_name and not any(
                n.lower() == clean_name.lower() for n in self._people_names
            ):
                self._people_names.append(clean_name)
                self._people_names.sort(key=lambda s: s.lower())

        # Filter in-memory cluster lists
        new_raw: List[Tuple[int, List[FaceRecord]]] = []
        for cid, flist in self._raw_clusters:
            kept = [f for f in flist if f.id not in rm]
            if kept:
                new_raw.append((cid, kept))
        self._raw_clusters = new_raw

        new_all: List[Tuple[int, List[FaceRecord]]] = []
        for cid, flist in self._all_clusters:
            kept = [f for f in flist if f.id not in rm]
            if kept:
                new_all.append((cid, kept))
        self._all_clusters = new_all

        # Update Inspect All grid in-place if currently open
        if self.is_inspecting():
            if any(f.id in rm for f in self._inspected_faces):
                self._inspected_faces = [f for f in self._inspected_faces if f.id not in rm]
                if not self._inspected_faces:
                    self._inspect_dirty = False
                    self.stack.setCurrentIndex(0)
                else:
                    self.insp_label.setText(
                        f"Inspecting cluster ({len(self._inspected_faces)} "
                        f"face{'s' if len(self._inspected_faces) != 1 else ''})"
                    )
                    if self._insp_best_guess_name:
                        self.insp_btn_guess.setToolTip(
                            f"One-click: immediately tag all {len(self._inspected_faces)} "
                            f"remaining face(s) in this cluster as '{self._insp_best_guess_name}'"
                        )
                    self.inspect_grid.set_faces(self._inspected_faces, preserve_scroll=True)

        # Update only the affected ClusterRowCard widget(s) in cards_layout
        self.cards_container.setUpdatesEnabled(False)
        try:
            i = 0
            while i < self.cards_layout.count() - 1:
                w = self.cards_layout.itemAt(i).widget()
                if isinstance(w, ClusterRowCard) and any(f.id in rm for f in w._faces):
                    kept = [f for f in w._faces if f.id not in rm]
                    self.cards_layout.takeAt(i)
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
                    if kept:
                        replacement = self._make_cluster_card(kept)
                        self.cards_layout.insertWidget(i, replacement)
                        i += 1
                    else:
                        self._shown_count = max(0, self._shown_count - 1)
                    continue
                if isinstance(w, QPushButton) and w.property("load_more"):
                    remaining = max(0, len(self._all_clusters) - self._shown_count)
                    if remaining > 0:
                        w.setText(f"Load More Clusters ({remaining} remaining)")
                    else:
                        self.cards_layout.takeAt(i)
                        w.hide()
                        w.setParent(None)
                        w.deleteLater()
                        continue
                i += 1

            # If the current page was emptied but more clusters exist, load the next page
            if self._shown_count == 0 and self._all_clusters:
                self._append_next_page()
            elif not self._all_clusters:
                self._clear_cards()
                sel_folder = self.folder_filter.selected_folder()
                empty_msg = (
                    "No unassigned faces in the selected folder."
                    if sel_folder
                    else (
                        "No unassigned faces to cluster.\n"
                        "Drag & drop photos or folders here for quick detection, use Quick Scan, "
                        "or configure permanent library folders."
                    )
                )
                empty = QLabel(empty_msg)
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setStyleSheet("color: #7D879E; font-size: 14px; padding: 60px;")
                self.cards_layout.insertWidget(0, empty)
        finally:
            self.cards_container.setUpdatesEnabled(True)

        sel_folder = self.folder_filter.selected_folder()
        total_faces = sum(len(f) for _, f in self._all_clusters)
        multi = sum(1 for _, f in self._all_clusters if len(f) > 1)
        folder_suffix = (
            f"  •  Folder: {os.path.basename(sel_folder) or sel_folder}" if sel_folder else ""
        )
        self.summary_lbl.setText(
            f"{multi:,} multi-face cluster{'s' if multi != 1 else ''}  •  "
            f"{len(self._all_clusters):,} total groups  •  "
            f"{total_faces:,} unassigned faces{folder_suffix}"
        )

    def _append_next_page(self) -> None:
        # Remove existing "Load More" button if present
        if self.cards_layout.count() > 1:
            last_widget = self.cards_layout.itemAt(self.cards_layout.count() - 2).widget()
            if isinstance(last_widget, QPushButton) and last_widget.property("load_more"):
                last_widget.hide()
                last_widget.setParent(None)
                last_widget.deleteLater()

        end = min(len(self._all_clusters), self._shown_count + self.PAGE_SIZE)
        # On-demand best-guess scoring for any unscored clusters on this page
        if self._attach_guesses_cb is not None and self._shown_count < end:
            page_unscored: List[FaceRecord] = []
            for idx in range(self._shown_count, end):
                _, faces = self._all_clusters[idx]
                for f in faces[:3]:
                    if f.status == "unassigned" and not f.suggested_person_name:
                        page_unscored.append(f)
            if page_unscored:
                self._attach_guesses_cb(page_unscored)

        for idx in range(self._shown_count, end):
            _, faces = self._all_clusters[idx]
            card = self._make_cluster_card(faces)
            self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)

        self._shown_count = end
        if self._shown_count < len(self._all_clusters):
            remaining = len(self._all_clusters) - self._shown_count
            btn_more = QPushButton(f"Load More Clusters ({remaining} remaining)")
            btn_more.setProperty("load_more", True)
            btn_more.clicked.connect(self._append_next_page)
            self.cards_layout.insertWidget(self.cards_layout.count() - 1, btn_more)

    def _open_inspect(self, faces: List[FaceRecord]) -> None:
        self._inspected_faces = list(faces)
        self._inspect_dirty = False
        if self._attach_guesses_cb is not None:
            unscored = [
                f for f in faces[:2500] if f.status == "unassigned" and not f.suggested_person_name
            ]
            if unscored:
                self._attach_guesses_cb(unscored)
        self.insp_label.setText(f"Inspecting cluster ({len(faces)} faces)")

        # Populate name combo + completer
        self.insp_name_combo.blockSignals(True)
        self.insp_name_combo.clear()
        self.insp_name_combo.addItems(self._people_names)
        self.insp_name_combo.setCurrentIndex(-1)
        self.insp_name_combo.blockSignals(False)
        completer = QCompleter(self._people_names, self.insp_name_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.insp_name_combo.setCompleter(completer)

        # Compute best guess for this cluster
        best_guess: Optional[Tuple[str, float]] = None
        for f in faces:
            if f.suggested_person_name:
                if best_guess is None or f.suggestion_score > best_guess[1]:
                    best_guess = (f.suggested_person_name, f.suggestion_score)

        if best_guess is not None:
            g_name, g_score = best_guess
            pct = int(round(g_score * 100))
            self._insp_best_guess_name = g_name
            self.insp_name_combo.lineEdit().setPlaceholderText(
                f"Best guess: {g_name} ({pct}%)"
            )
            self.insp_btn_guess.setText(f"✓ Tag as {g_name} ({pct}%)")
            self.insp_btn_guess.setToolTip(
                f"One-click: immediately tag all {len(faces)} face(s) in this cluster as '{g_name}'"
            )
            if pct >= 70:
                bg, bg_hov, border = "#1F7A46", "#259656", "#2ECC71"
            elif pct >= 55:
                bg, bg_hov, border = "#8A5409", "#A6650B", "#F59E0B"
            else:
                bg, bg_hov, border = "#2A3244", "#364158", "#64748B"
            self.insp_btn_guess.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: {bg}; border: 1px solid {border};
                    border-radius: 12px; padding: 5px 12px; color: #FFFFFF;
                    font-size: 12px; font-weight: 700;
                }}
                QPushButton:hover {{ background-color: {bg_hov}; }}
                """
            )
            self.insp_btn_guess.setVisible(True)
        else:
            self._insp_best_guess_name = None
            self.insp_name_combo.lineEdit().setPlaceholderText("Who is this? Type a name...")
            self.insp_btn_guess.setVisible(False)

        self._update_inspect_confirm_mode()
        self._apply_inspect_sort()
        self.stack.setCurrentIndex(1)

    def _apply_inspect_sort(self) -> None:
        if not self._inspected_faces:
            self.inspect_grid.set_faces([])
            return
        mode = str(self.insp_sort_combo.currentData() or "suspects_first")
        target = (self._insp_best_guess_name or "").strip().lower()

        if mode == "suspects_first":
            def _key(f: FaceRecord):
                name = (f.suggested_person_name or "").strip().lower()
                score = float(f.suggestion_score or 0.0)
                if name and target and name != target:
                    # Different suggested person right at the top (highest confidence mismatch first)
                    return (0, -score, name, f.id)
                if not name:
                    # Completely unknown faces next
                    return (1, 0.0, "", f.id)
                # Matching the cluster's person: lowest % (most doubtful) first
                return (2, score, name, f.id)
        elif mode == "group_person":
            def _key(f: FaceRecord):
                name = (f.suggested_person_name or "").strip().lower()
                score = float(f.suggestion_score or 0.0)
                if name and target and name != target:
                    # Other suggested people grouped alphabetically together at the top
                    return (0, name, -score, f.id)
                if not name:
                    return (1, "", 0.0, f.id)
                return (2, name, -score, f.id)
        else:  # score_desc
            def _key(f: FaceRecord):
                name = (f.suggested_person_name or "").strip().lower()
                score = float(f.suggestion_score or 0.0)
                is_target = 0 if (target and name == target) else (1 if name else 2)
                return (is_target, -score, name, f.id)

        self._inspected_faces.sort(key=_key)
        self.inspect_grid.set_faces(self._inspected_faces)

    def _fill_inspected_guess(self) -> None:
        if self._insp_best_guess_name and self._inspected_faces:
            self.tag_cluster_requested.emit(
                [f.id for f in self._inspected_faces], self._insp_best_guess_name
            )

    def _tag_inspected_cluster(self) -> None:
        name = self.insp_name_combo.currentText().strip()
        if name and self._inspected_faces:
            self.tag_cluster_requested.emit([f.id for f in self._inspected_faces], name)

    def _ignore_inspected_cluster(self) -> None:
        if self._inspected_faces:
            self.ignore_cluster_requested.emit([f.id for f in self._inspected_faces])


# ----------------------------------------------------------------------
# Virtualized All Photos Browser (Browse by Image)
# ----------------------------------------------------------------------


PHOTO_ROLE = Qt.ItemDataRole.UserRole + 3


class PhotoThumbCache(QObject):
    """
    Bounded LRU cache with asynchronous background decoding for EXIF-transposed
    landscape photo thumbnails so scrolling All Photos never blocks the UI thread.
    """

    thumb_ready = pyqtSignal(object, object)  # (key, QImage)

    def __init__(self, max_items: int = 800, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._max_items = max_items
        self._cache: OrderedDict[Tuple[str, int, int], QPixmap] = OrderedDict()
        self._placeholders: Dict[Tuple[int, int], QPixmap] = {}
        self._pending: set[Tuple[str, int, int]] = set()
        self._pool = ThreadPoolExecutor(max_workers=3)
        self.thumb_ready.connect(self._on_thumb_decoded)

    def clear(self) -> None:
        self._cache.clear()
        self._pending.clear()

    def _placeholder(self, width: int, height: int) -> QPixmap:
        key = (width, height)
        pix = self._placeholders.get(key)
        if pix is None:
            pix = QPixmap(width, height)
            pix.fill(Qt.GlobalColor.transparent)
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(0, 0, width, height, 8, 8)
            p.setClipPath(clip)
            p.fillRect(0, 0, width, height, QColor("#202430"))
            p.end()
            self._placeholders[key] = pix
        return pix

    def get(self, path: str, width: int, height: int) -> QPixmap:
        key = (path, width, height)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]

        if key not in self._pending and len(self._pending) < 120:
            self._pending.add(key)
            self._pool.submit(self._decode_worker, key)
        return self._placeholder(width, height)

    def _decode_worker(self, key: Tuple[str, int, int]) -> None:
        path, width, height = key
        qimg = self._load_photo_qimage(path, width, height)
        try:
            self.thumb_ready.emit(key, qimg)
        except RuntimeError:
            pass

    def _on_thumb_decoded(self, key: Tuple[str, int, int], qimg: Optional[QImage]) -> None:
        self._pending.discard(key)
        _, width, height = key
        if qimg is None or qimg.isNull():
            pix = self._placeholder(width, height)
        else:
            src = QPixmap.fromImage(qimg)
            pix = QPixmap(width, height)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(0, 0, width, height, 8, 8)
            painter.setClipPath(clip)
            painter.fillRect(0, 0, width, height, QColor("#12141B"))
            ox = (width - src.width()) // 2
            oy = (height - src.height()) // 2
            painter.drawPixmap(ox, oy, src)
            painter.end()
        self._cache[key] = pix
        if len(self._cache) > self._max_items:
            self._cache.popitem(last=False)

    @staticmethod
    def _load_photo_qimage(path: str, width: int, height: int) -> Optional[QImage]:
        if not path or not os.path.isfile(path):
            return None
        try:
            with Image.open(path) as img:
                img.draft("RGB", (width * 2, height * 2))
                img = ImageOps.exif_transpose(img)
                if img.mode != "RGB":
                    img = img.convert("RGB")
                img.thumbnail((width, height), Image.Resampling.BILINEAR)
                w, h = img.size
                data = img.tobytes("raw", "RGB")
                return QImage(data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        except Exception:
            return None


class PhotoListModel(QAbstractListModel):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._photos: List[PhotoSummary] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._photos)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._photos)):
            return None
        photo = self._photos[index.row()]
        if role == PHOTO_ROLE:
            return photo
        if role == Qt.ItemDataRole.ToolTipRole:
            return (
                f"{photo.path}\n"
                f"Faces: {photo.confirmed_faces}/{photo.total_faces} tagged\n"
                "Double-click to open and tag faces"
            )
        return None

    def set_photos(self, photos: List[PhotoSummary]) -> None:
        self.beginResetModel()
        self._photos = list(photos)
        self.endResetModel()

    def get_photo(self, row: int) -> Optional[PhotoSummary]:
        if 0 <= row < len(self._photos):
            return self._photos[row]
        return None

    def all_photos(self) -> List[PhotoSummary]:
        return list(self._photos)


class PhotoCardDelegate(QStyledItemDelegate):
    CARD_W = 212
    CARD_H = 186
    THUMB_W = 192
    THUMB_H = 136

    def __init__(
        self,
        photo_cache: PhotoThumbCache,
        thumb_height: int = 136,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cache = photo_cache
        self.set_thumb_size(thumb_height)

    def set_thumb_size(self, thumb_size: int) -> None:
        h = max(72, min(260, int(thumb_size)))
        w = int(round(h * 1.4))
        self.THUMB_H = h
        self.THUMB_W = w
        self.CARD_W = w + 20
        self.CARD_H = h + 50

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(self.CARD_W, self.CARD_H)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        photo: Optional[PhotoSummary] = index.data(PHOTO_ROLE)
        if photo is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        card = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        bg = QColor("#252C3D") if selected else (QColor("#222632") if hovered else QColor("#1C1F28"))
        border = QColor("#4F8CFF") if selected else (QColor("#3E465B") if hovered else QColor("#282D3A"))
        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.5 if selected else 1.0))
        painter.drawRoundedRect(card, 10, 10)

        tx = card.left() + (card.width() - self.THUMB_W) // 2
        ty = card.top() + 8
        pix = self._cache.get(photo.path, self.THUMB_W, self.THUMB_H)
        painter.drawPixmap(tx, ty, pix)

        # Face tagging status pill badge
        if photo.total_faces == 0:
            badge_text = "No faces"
            badge_bg = QColor(71, 85, 105, 220)
        elif photo.unassigned_faces == 0:
            badge_text = f"{photo.confirmed_faces}/{photo.total_faces} tagged"
            badge_bg = QColor(34, 153, 84, 230)
        else:
            badge_text = f"{photo.confirmed_faces}/{photo.total_faces} tagged"
            badge_bg = QColor(217, 119, 6, 230)

        b_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
        fm_b = QFontMetrics(b_font)
        bw = fm_b.horizontalAdvance(badge_text) + 14
        bh = 20
        bx = tx + self.THUMB_W - bw - 6
        by = ty + 6
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(badge_bg)
        painter.drawRoundedRect(QRect(bx, by, bw, bh), 9, 9)
        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(b_font)
        painter.drawText(QRect(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, badge_text)

        # Filename caption
        cap_rect = QRect(card.left() + 8, ty + self.THUMB_H + 6, card.width() - 16, 20)
        c_font = QFont("Segoe UI", 8)
        painter.setFont(c_font)
        painter.setPen(QColor("#D0D7E5"))
        fm_c = QFontMetrics(c_font)
        elided = fm_c.elidedText(Path(photo.path).name, Qt.TextElideMode.ElideMiddle, cap_rect.width())
        painter.drawText(cap_rect, Qt.AlignmentFlag.AlignCenter, elided)

        painter.restore()


class PhotosBrowserWidget(QWidget):
    """
    Scrollable image browser with a hierarchical Folder Tree on the left,
    filtering/search, and scoped metadata saving (selected photos or folder).
    """

    photo_open_requested = pyqtSignal(list, int)        # List[(photo_id, photo_path)], index
    filter_changed = pyqtSignal()                       # any filter/folder/search change
    save_selected_photos_requested = pyqtSignal(list)   # List[int] photo_ids
    save_folder_tags_requested = pyqtSignal(str, bool)  # folder_path, include_subfolders
    remove_folder_requested = pyqtSignal(str)           # folder_path
    exclude_folder_requested = pyqtSignal(str)          # folder_path (exclude from future scans + remove)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.photo_cache = PhotoThumbCache(max_items=800, parent=self)
        self._raw_photos: List[PhotoSummary] = []
        self._selected_folder: Optional[str] = None
        self._folder_dirty_counts: Dict[str, int] = {}
        self._folder_direct_dirty_counts: Dict[str, int] = {}

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(180)
        self._search_timer.timeout.connect(self._emit_filter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(10)

        # Top toolbar
        top = QHBoxLayout()
        title = QLabel("All Photos")
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #FFFFFF;")
        top.addWidget(title)

        self.count_lbl = QLabel("")
        self.count_lbl.setStyleSheet("color: #9CA6BC; margin-left: 8px;")
        top.addWidget(self.count_lbl)
        top.addStretch(1)

        self.chk_missing_only = QCheckBox("Missing Matches Only")
        self.chk_missing_only.setToolTip("Show only photos that still have untagged faces")
        self.chk_missing_only.toggled.connect(self._on_missing_only_toggled)
        top.addWidget(self.chk_missing_only)

        self.filter_combo = QComboBox()
        self.filter_combo.addItem("All Photos", "all")
        self.filter_combo.addItem("Missing Matches (Untagged Faces)", "unassigned")
        self.filter_combo.addItem("No Matches Yet (0 Tagged)", "none_tagged")
        self.filter_combo.addItem("Has Any Faces", "with_faces")
        self.filter_combo.addItem("Fully Tagged", "fully_tagged")
        self.filter_combo.addItem("Has Unsaved Tags", "dirty")
        self.filter_combo.currentIndexChanged.connect(self._on_filter_combo_changed)
        top.addWidget(self.filter_combo)

        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Sort: Date (Newest First)", "date_desc")
        self.sort_combo.addItem("Sort: Date (Oldest First)", "date_asc")
        self.sort_combo.addItem("Sort: Most People in Photo", "faces_desc")
        self.sort_combo.addItem("Sort: Most Untagged Faces", "unassigned_desc")
        self.sort_combo.addItem("Sort: Path (A–Z)", "path_az")
        self.sort_combo.addItem("Sort: Filename (A–Z)", "filename_az")
        self.sort_combo.setToolTip("Choose how photos in the grid are ordered")
        self.sort_combo.currentIndexChanged.connect(self._apply_photo_sort)
        top.addWidget(self.sort_combo)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Filter by filename...")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setFixedWidth(200)
        self.search_box.textChanged.connect(lambda _: self._search_timer.start())
        top.addWidget(self.search_box)

        self.btn_save_folder = QPushButton("Save Folder Tags (0)")
        self.btn_save_folder.setProperty("accent", "warning")
        self.btn_save_folder.setEnabled(False)
        self.btn_save_folder.setToolTip("Write metadata only to unsaved photos in the selected folder")
        self.btn_save_folder.clicked.connect(self._on_save_current_folder)
        top.addWidget(self.btn_save_folder)

        self.btn_save_selected = QPushButton("Save Selected")
        self.btn_save_selected.setToolTip("Write metadata only to the selected photo(s)")
        self.btn_save_selected.clicked.connect(self._on_save_selected_photos)
        top.addWidget(self.btn_save_selected)

        self.btn_open = QPushButton("Open & Tag Selected")
        self.btn_open.setProperty("accent", "primary")
        self.btn_open.clicked.connect(self._open_selected)
        top.addWidget(self.btn_open)
        layout.addLayout(top)

        # Splitter: Left Folder Tree + Right Photo Grid
        splitter = QSplitter(Qt.Orientation.Horizontal)

        folder_panel = QWidget()
        folder_panel.setMinimumWidth(200)
        folder_panel.setMaximumWidth(380)
        fl = QVBoxLayout(folder_panel)
        fl.setContentsMargins(0, 0, 4, 0)
        fl.setSpacing(6)

        f_hdr = QLabel("Folders")
        f_hdr.setStyleSheet("font-weight: 600; color: #C6CEDE; padding: 2px 4px;")
        fl.addWidget(f_hdr)

        self.folder_tree = QTreeWidget()
        self.folder_tree.setHeaderHidden(True)
        self.folder_tree.setStyleSheet(
            """
            QTreeWidget {
                background-color: #1B1E26;
                border: 1px solid #2B303D;
                border-radius: 8px;
                padding: 4px;
            }
            QTreeWidget::item {
                padding: 4px 6px;
                border-radius: 4px;
            }
            QTreeWidget::item:selected {
                background-color: #2B3B5C;
                color: #FFFFFF;
            }
            QTreeWidget::item:hover:!selected {
                background-color: #232734;
            }
            """
        )
        self.folder_tree.currentItemChanged.connect(self._on_folder_selected)
        self.folder_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.folder_tree.customContextMenuRequested.connect(self._show_folder_context_menu)
        fl.addWidget(self.folder_tree, 1)

        self.chk_subfolders = QCheckBox("Include subfolders")
        self.chk_subfolders.setChecked(True)
        self.chk_subfolders.toggled.connect(self._on_subfolders_toggled)
        fl.addWidget(self.chk_subfolders)

        splitter.addWidget(folder_panel)

        self.model = PhotoListModel(self)
        self.grid = QListView()
        self.grid.setModel(self.model)
        self.delegate = PhotoCardDelegate(self.photo_cache, parent=self.grid)
        self.grid.setItemDelegate(self.delegate)
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setLayoutMode(QListView.LayoutMode.Batched)
        self.grid.setBatchSize(60)
        self.grid.setUniformItemSizes(True)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setSpacing(8)
        self.grid.setMouseTracking(True)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.doubleClicked.connect(self._on_double_click)
        self.photo_cache.thumb_ready.connect(lambda _k, _img: self.grid.viewport().update())
        self.grid.customContextMenuRequested.connect(self._show_photo_context_menu)
        splitter.addWidget(self.grid)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([250, 900])
        layout.addWidget(splitter, 1)

    def current_filter(self) -> Tuple[str, str, Optional[str], bool]:
        return (
            str(self.filter_combo.currentData()),
            self.search_box.text(),
            self._selected_folder,
            self.chk_subfolders.isChecked(),
        )

    def set_folder_tree(
        self,
        root_folders: Sequence[str],
        indexed_folder_counts: Dict[str, Tuple[int, int]],
    ) -> None:
        """
        Build a clean hierarchical folder tree from configured root folders
        plus any indexed subfolders (including quick-scanned folders).
        """
        prev_selected = self._selected_folder
        self.folder_tree.blockSignals(True)
        self.folder_tree.clear()
        self._folder_dirty_counts.clear()

        total_all = sum(c[0] for c in indexed_folder_counts.values())
        dirty_all = sum(c[1] for c in indexed_folder_counts.values())

        all_label = f"All Folders ({total_all})" + (f" • {dirty_all} unsaved" if dirty_all else "")
        root_all = QTreeWidgetItem([all_label])
        root_all.setData(0, Qt.ItemDataRole.UserRole, None)
        self.folder_tree.addTopLevelItem(root_all)

        # Normalize roots
        norm_roots = [os.path.normpath(os.path.abspath(r)) for r in root_folders]
        # Discover top-level anchors for any quick-scanned folders outside configured roots
        anchors: List[str] = list(dict.fromkeys(norm_roots))
        for folder in sorted(indexed_folder_counts.keys()):
            f_low = os.path.normcase(folder)
            matched = False
            for r in anchors:
                r_low = os.path.normcase(r)
                pref = r_low if r_low.endswith(os.sep) else r_low + os.sep
                if f_low == r_low or f_low.startswith(pref):
                    matched = True
                    break
            if not matched:
                anchors.append(folder)

        self._folder_dirty_counts.clear()
        self._folder_direct_dirty_counts.clear()

        # O(F * depth) bottom-up accumulation instead of O(F^2) scans
        subtree_totals: Dict[str, int] = {}
        subtree_dirty: Dict[str, int] = {}
        for f, (cnt, d_cnt) in indexed_folder_counts.items():
            cur = os.path.normpath(f)
            self._folder_direct_dirty_counts[os.path.normcase(cur)] = d_cnt
            while True:
                k = os.path.normcase(cur)
                subtree_totals[k] = subtree_totals.get(k, 0) + cnt
                subtree_dirty[k] = subtree_dirty.get(k, 0) + d_cnt
                parent_dir = os.path.dirname(cur)
                if parent_dir == cur:
                    break
                cur = parent_dir

        def _subtree_counts(dir_path: str) -> Tuple[int, int]:
            k = os.path.normcase(os.path.normpath(dir_path))
            return subtree_totals.get(k, 0), subtree_dirty.get(k, 0)

        selected_item: Optional[QTreeWidgetItem] = root_all if prev_selected is None else None
        node_map: Dict[str, QTreeWidgetItem] = {}

        for anchor in anchors:
            tot, drt = _subtree_counts(anchor)
            self._folder_dirty_counts[os.path.normcase(anchor)] = drt
            label = f"{anchor} ({tot})" + (f" • {drt} unsaved" if drt else "")
            anchor_item = QTreeWidgetItem([label])
            anchor_item.setData(0, Qt.ItemDataRole.UserRole, anchor)
            anchor_item.setToolTip(0, anchor)
            self.folder_tree.addTopLevelItem(anchor_item)
            node_map[os.path.normcase(anchor)] = anchor_item
            if prev_selected and os.path.normcase(prev_selected) == os.path.normcase(anchor):
                selected_item = anchor_item

            # Add nested subfolders under this anchor
            a_low = os.path.normcase(anchor)
            a_pref = a_low if a_low.endswith(os.sep) else a_low + os.sep
            subfolders = sorted(
                f for f in indexed_folder_counts.keys()
                if os.path.normcase(f).startswith(a_pref)
            )
            for sub in subfolders:
                rel = os.path.relpath(sub, anchor)
                parts = Path(rel).parts
                cur_path = anchor
                parent_item = anchor_item
                for part in parts:
                    cur_path = os.path.normpath(os.path.join(cur_path, part))
                    cur_key = os.path.normcase(cur_path)
                    if cur_key not in node_map:
                        s_tot, s_drt = _subtree_counts(cur_path)
                        self._folder_dirty_counts[cur_key] = s_drt
                        s_label = f"{part} ({s_tot})" + (f" • {s_drt} unsaved" if s_drt else "")
                        child_item = QTreeWidgetItem([s_label])
                        child_item.setData(0, Qt.ItemDataRole.UserRole, cur_path)
                        child_item.setToolTip(0, cur_path)
                        parent_item.addChild(child_item)
                        node_map[cur_key] = child_item
                        if prev_selected and cur_key == os.path.normcase(prev_selected):
                            selected_item = child_item
                    parent_item = node_map[cur_key]

            anchor_item.setExpanded(True)

        if selected_item is None:
            selected_item = root_all
            self._selected_folder = None
        self.folder_tree.setCurrentItem(selected_item)
        self.folder_tree.blockSignals(False)
        self._update_save_folder_button()

    def set_thumb_size(self, thumb_size: int) -> None:
        self.delegate.set_thumb_size(thumb_size)
        self.grid.scheduleDelayedItemsLayout()
        self.grid.viewport().update()

    def set_photos(self, photos: List[PhotoSummary]) -> None:
        self._raw_photos = list(photos)
        self._apply_photo_sort()
        total = len(photos)
        fully_tagged = sum(1 for p in photos if p.total_faces > 0 and p.unassigned_faces == 0)
        needs_tags = sum(1 for p in photos if p.unassigned_faces > 0)
        no_faces = total - fully_tagged - needs_tags
        parts = [
            f"<b>{total:,}</b> photo{'s' if total != 1 else ''}",
            f"<span style='color:#2ECC71; font-weight:600;'>{fully_tagged:,} fully tagged</span>",
            f"<span style='color:#F59E0B; font-weight:600;'>{needs_tags:,} need tags</span>",
        ]
        if no_faces > 0:
            parts.append(f"<span style='color:#7D879E;'>{no_faces:,} no faces</span>")
        self.count_lbl.setText("  •  ".join(parts))
        self._update_save_folder_button()

    def _apply_photo_sort(self) -> None:
        photos = list(self._raw_photos)
        mode = str(self.sort_combo.currentData() or "date_desc")
        if mode == "date_desc":
            photos.sort(key=lambda p: (-float(p.mtime or 0.0), p.path.lower()))
        elif mode == "date_asc":
            photos.sort(key=lambda p: (float(p.mtime or 0.0), p.path.lower()))
        elif mode == "faces_desc":
            photos.sort(key=lambda p: (-p.total_faces, -p.confirmed_faces, -float(p.mtime or 0.0)))
        elif mode == "unassigned_desc":
            photos.sort(key=lambda p: (-p.unassigned_faces, -p.total_faces, -float(p.mtime or 0.0)))
        elif mode == "path_az":
            photos.sort(key=lambda p: p.path.lower())
        elif mode == "filename_az":
            photos.sort(key=lambda p: (os.path.basename(p.path).lower(), p.path.lower()))
        self.model.set_photos(photos)

    def _update_save_folder_button(self) -> None:
        if not self._selected_folder:
            self.btn_save_folder.setText("Save Folder Tags")
            self.btn_save_folder.setEnabled(False)
            return
        k = os.path.normcase(os.path.normpath(self._selected_folder))
        drt = (
            self._folder_dirty_counts.get(k, 0)
            if self.chk_subfolders.isChecked()
            else self._folder_direct_dirty_counts.get(k, 0)
        )
        self.btn_save_folder.setText(f"Save Folder Tags ({drt})")
        self.btn_save_folder.setEnabled(drt > 0)

    def _on_folder_selected(
        self, current: Optional[QTreeWidgetItem], _prev: Optional[QTreeWidgetItem]
    ) -> None:
        if current is None:
            return
        self._selected_folder = current.data(0, Qt.ItemDataRole.UserRole)
        self._update_save_folder_button()
        self._emit_filter()

    def _on_subfolders_toggled(self, _checked: bool) -> None:
        self._update_save_folder_button()
        self._emit_filter()

    def _on_missing_only_toggled(self, checked: bool) -> None:
        target = "unassigned" if checked else "all"
        self.filter_combo.blockSignals(True)
        for i in range(self.filter_combo.count()):
            if self.filter_combo.itemData(i) == target:
                self.filter_combo.setCurrentIndex(i)
                break
        self.filter_combo.blockSignals(False)
        self._emit_filter()

    def _on_filter_combo_changed(self) -> None:
        mode = str(self.filter_combo.currentData())
        self.chk_missing_only.blockSignals(True)
        self.chk_missing_only.setChecked(mode in ("unassigned", "none_tagged"))
        self.chk_missing_only.blockSignals(False)
        self._emit_filter()

    def _emit_filter(self) -> None:
        self.filter_changed.emit()

    def _selected_photos(self) -> List[PhotoSummary]:
        out: List[PhotoSummary] = []
        for idx in self.grid.selectionModel().selectedIndexes():
            p = self.model.get_photo(idx.row())
            if p is not None:
                out.append(p)
        return out

    def _on_double_click(self, index: QModelIndex) -> None:
        if index.isValid():
            photos = [(p.id, p.path) for p in self.model.all_photos()]
            self.photo_open_requested.emit(photos, index.row())

    def _open_selected(self) -> None:
        idxs = self.grid.selectionModel().selectedIndexes()
        if idxs:
            self._on_double_click(idxs[0])

    def _on_save_selected_photos(self) -> None:
        selected = self._selected_photos()
        if selected:
            self.save_selected_photos_requested.emit([p.id for p in selected])

    def _on_save_current_folder(self) -> None:
        if self._selected_folder:
            self.save_folder_tags_requested.emit(
                self._selected_folder, self.chk_subfolders.isChecked()
            )

    def _show_folder_context_menu(self, pos: QPoint) -> None:
        item = self.folder_tree.itemAt(pos)
        if item is None:
            return
        folder = item.data(0, Qt.ItemDataRole.UserRole)
        if not folder:
            return
        menu = QMenu(self)
        act_save = QAction("Save Pending Tags in This Folder...", self)
        act_save.triggered.connect(
            lambda: self.save_folder_tags_requested.emit(folder, self.chk_subfolders.isChecked())
        )
        menu.addAction(act_save)

        menu.addSeparator()
        act_exclude = QAction("Exclude && Remove Folder from Future Scans", self)
        act_exclude.triggered.connect(lambda: self.exclude_folder_requested.emit(folder))
        menu.addAction(act_exclude)

        act_remove = QAction("Remove Folder from Library (Keep Files on Disk)", self)
        act_remove.triggered.connect(lambda: self.remove_folder_requested.emit(folder))
        menu.addAction(act_remove)
        menu.exec(self.folder_tree.viewport().mapToGlobal(pos))

    def _show_photo_context_menu(self, pos: QPoint) -> None:
        idx = self.grid.indexAt(pos)
        if idx.isValid() and not self.grid.selectionModel().isSelected(idx):
            self.grid.selectionModel().clearSelection()
            self.grid.selectionModel().select(idx, self.grid.selectionModel().SelectionFlag.Select)
        selected = self._selected_photos()
        if not selected:
            return
        menu = QMenu(self)
        if len(selected) == 1:
            act_open = QAction("Open & Tag Photo", self)
            act_open.triggered.connect(self._open_selected)
            menu.addAction(act_open)

            act_folder = QAction("Open Containing Folder", self)
            act_folder.triggered.connect(lambda: reveal_in_file_manager(selected[0].path))
            menu.addAction(act_folder)
            menu.addSeparator()

        act_save = QAction(f"Save Metadata Tags to Selected Photo(s) ({len(selected)})", self)
        act_save.triggered.connect(
            lambda: self.save_selected_photos_requested.emit([p.id for p in selected])
        )
        menu.addAction(act_save)
        menu.exec(self.grid.viewport().mapToGlobal(pos))


# ----------------------------------------------------------------------
# Full Photo Preview & Multi-Face Click-to-Tag Dialog
# ----------------------------------------------------------------------


class PhotoCanvasWidget(QWidget):
    """Renders the full photo scaled smoothly with clickable, labeled face boxes and manual box drawing."""

    face_clicked = pyqtSignal(int)                          # face_id
    box_drawn = pyqtSignal(float, float, float, float)      # (x1, y1, x2, y2) in image pixels
    zoom_changed = pyqtSignal(float)                        # current zoom factor (1.0 = fit)

    def __init__(
        self,
        image_pixmap: QPixmap,
        img_width: int,
        img_height: int,
        faces: Sequence[FaceRecord],
        active_face_id: Optional[int] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._pixmap = image_pixmap
        self._img_w = max(1, img_width)
        self._img_h = max(1, img_height)
        self._faces = list(faces)
        self._active_face_id = active_face_id
        self._show_boxes: bool = True
        self._draw_mode: bool = False
        self._drag_start: Optional[QPoint] = None
        self._drag_current: Optional[QPoint] = None
        self._zoom: float = 1.0
        self._pan_x: float = 0.0
        self._pan_y: float = 0.0
        self._panning: bool = False
        self._pan_last_pos: Optional[QPoint] = None
        self._face_hit_rects: List[Tuple[int, QRect]] = []
        self.setMinimumSize(560, 400)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_photo(
        self,
        image_pixmap: QPixmap,
        img_width: int,
        img_height: int,
        faces: Sequence[FaceRecord],
        active_face_id: Optional[int],
    ) -> None:
        self._pixmap = image_pixmap
        self._img_w = max(1, img_width)
        self._img_h = max(1, img_height)
        self._faces = list(faces)
        self._active_face_id = active_face_id
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._panning = False
        self._recompute_hit_rects()
        self.zoom_changed.emit(self._zoom)
        self.update()

    def reset_zoom(self) -> None:
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._recompute_hit_rects()
        self.zoom_changed.emit(self._zoom)
        self.update()

    def zoom_by(self, factor: float, anchor: Optional[QPoint] = None) -> None:
        if self._pixmap.isNull():
            return
        old_zoom = self._zoom
        new_zoom = max(1.0, min(8.0, old_zoom * factor))
        if abs(new_zoom - old_zoom) < 1e-4:
            return
        if new_zoom <= 1.001:
            self.reset_zoom()
            return

        # Keep the image point under the mouse cursor fixed while zooming
        if anchor is not None:
            cx = self.width() * 0.5
            cy = self.height() * 0.5
            ratio = new_zoom / old_zoom
            self._pan_x = (anchor.x() - cx) - ratio * ((anchor.x() - cx) - self._pan_x)
            self._pan_y = (anchor.y() - cy) - ratio * ((anchor.y() - cy) - self._pan_y)

        self._zoom = new_zoom
        self._clamp_pan()
        self._recompute_hit_rects()
        self.zoom_changed.emit(self._zoom)
        self.update()

    def _clamp_pan(self) -> None:
        if self._zoom <= 1.0 or self._pixmap.isNull():
            self._pan_x = 0.0
            self._pan_y = 0.0
            return
        avail_w = max(1, self.width() - 20)
        avail_h = max(1, self.height() - 20)
        base_scale = min(avail_w / self._pixmap.width(), avail_h / self._pixmap.height())
        draw_w = self._pixmap.width() * base_scale * self._zoom
        draw_h = self._pixmap.height() * base_scale * self._zoom
        max_px = max(0.0, (draw_w - self.width()) * 0.5 + 40.0)
        max_py = max(0.0, (draw_h - self.height()) * 0.5 + 40.0)
        self._pan_x = max(-max_px, min(max_px, self._pan_x))
        self._pan_y = max(-max_py, min(max_py, self._pan_y))

    def update_faces(self, faces: Sequence[FaceRecord], active_face_id: Optional[int]) -> None:
        self._faces = list(faces)
        self._active_face_id = active_face_id
        self._recompute_hit_rects()
        self.update()

    def set_active_face(self, face_id: Optional[int]) -> None:
        self._active_face_id = face_id
        self.update()

    def set_show_boxes(self, visible: bool) -> None:
        self._show_boxes = bool(visible)
        self.update()

    def set_draw_mode(self, enabled: bool) -> None:
        self._draw_mode = bool(enabled)
        self._drag_start = None
        self._drag_current = None
        self.setCursor(
            Qt.CursorShape.CrossCursor if self._draw_mode else Qt.CursorShape.ArrowCursor
        )
        self.update()

    def _layout_metrics(self) -> Optional[Tuple[int, int, int, int, float, float]]:
        if self._pixmap.isNull():
            return None
        avail_w = max(1, self.width() - 20)
        avail_h = max(1, self.height() - 20)
        base_scale = min(avail_w / self._pixmap.width(), avail_h / self._pixmap.height())
        scale = base_scale * self._zoom
        draw_w = int(round(self._pixmap.width() * scale))
        draw_h = int(round(self._pixmap.height() * scale))
        ox = int(round((self.width() - draw_w) * 0.5 + self._pan_x))
        oy = int(round((self.height() - draw_h) * 0.5 + self._pan_y))
        sx = draw_w / float(self._img_w)
        sy = draw_h / float(self._img_h)
        return ox, oy, draw_w, draw_h, sx, sy

    def _recompute_hit_rects(self) -> None:
        self._face_hit_rects = []
        metrics = self._layout_metrics()
        if metrics is None:
            return
        ox, oy, draw_w, draw_h, sx, sy = metrics
        for face in self._faces:
            rx = ox + int(round(face.bbox_x1 * sx))
            ry = oy + int(round(face.bbox_y1 * sy))
            rw = max(12, int(round((face.bbox_x2 - face.bbox_x1) * sx)))
            rh = max(12, int(round((face.bbox_y2 - face.bbox_y1) * sy)))
            self._face_hit_rects.append((face.id, QRect(rx, ry, rw, rh)))

    def face_id_at(self, pos: QPoint) -> Optional[int]:
        if not self._face_hit_rects:
            self._recompute_hit_rects()
        matches: List[Tuple[int, int]] = []
        for fid, rect in self._face_hit_rects:
            if rect.adjusted(-4, -4, 4, 4).contains(pos):
                matches.append((rect.width() * rect.height(), fid))
        if not matches:
            return None
        matches.sort(key=lambda t: t[0])
        return matches[0][1]

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._recompute_hit_rects()

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            factor = 1.25 if delta > 0 else (1.0 / 1.25)
            self.zoom_by(factor, anchor=event.position().toPoint())
            event.accept()
            return
        super().wheelEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if not self._draw_mode and self._zoom > 1.0:
            self.reset_zoom()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        if self._draw_mode:
            self.setCursor(Qt.CursorShape.CrossCursor)
            if self._drag_start is not None:
                self._drag_current = pos
                self.update()
            return
        if self._panning and self._pan_last_pos is not None:
            dx = pos.x() - self._pan_last_pos.x()
            dy = pos.y() - self._pan_last_pos.y()
            self._pan_last_pos = pos
            self._pan_x += dx
            self._pan_y += dy
            self._clamp_pan()
            self._recompute_hit_rects()
            self.update()
            return
        fid = self.face_id_at(pos)
        if fid is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif self._zoom > 1.0:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton:
            if self._draw_mode:
                self._drag_start = pos
                self._drag_current = pos
                self.update()
                return
            fid = self.face_id_at(pos)
            if fid is not None:
                self._active_face_id = fid
                self.update()
                self.face_clicked.emit(fid)
                return
            if self._zoom > 1.0:
                self._panning = True
                self._pan_last_pos = pos
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                return
        elif event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton) and self._zoom > 1.0:
            self._panning = True
            self._pan_last_pos = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._panning:
            self._panning = False
            self._pan_last_pos = None
            self.setCursor(
                Qt.CursorShape.OpenHandCursor if self._zoom > 1.0 else Qt.CursorShape.ArrowCursor
            )
            return
        if event.button() == Qt.MouseButton.LeftButton and self._draw_mode and self._drag_start is not None:
            end_pos = event.position().toPoint()
            start_pos = self._drag_start
            self._drag_start = None
            self._drag_current = None
            metrics = self._layout_metrics()
            if metrics is not None:
                ox, oy, draw_w, draw_h, sx, sy = metrics
                rect = QRect(start_pos, end_pos).normalized()
                if rect.width() >= 10 and rect.height() >= 10 and sx > 0 and sy > 0:
                    x1 = max(0.0, min(float(self._img_w), (rect.left() - ox) / sx))
                    y1 = max(0.0, min(float(self._img_h), (rect.top() - oy) / sy))
                    x2 = max(0.0, min(float(self._img_w), (rect.right() - ox) / sx))
                    y2 = max(0.0, min(float(self._img_h), (rect.bottom() - oy) / sy))
                    if x2 - x1 >= 8.0 and y2 - y1 >= 8.0:
                        self._draw_mode = False
                        self.setCursor(Qt.CursorShape.ArrowCursor)
                        self.update()
                        self.box_drawn.emit(x1, y1, x2, y2)
                        return
            self.update()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#101218"))

        metrics = self._layout_metrics()
        if metrics is None:
            painter.setPen(QColor("#9CA6BC"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Unable to load photo.")
            return

        ox, oy, draw_w, draw_h, sx, sy = metrics
        painter.drawPixmap(QRect(ox, oy, draw_w, draw_h), self._pixmap)

        if self._show_boxes:
            font = QFont("Segoe UI", 9, QFont.Weight.Bold)
            painter.setFont(font)
            fm = QFontMetrics(font)

            self._face_hit_rects = []
            # Draw non-active faces first so the active face box + label always sit on top
            ordered_faces = sorted(
                enumerate(self._faces),
                key=lambda pair: 1 if pair[1].id == self._active_face_id else 0,
            )
            for idx, face in ordered_faces:
                rx = ox + int(round(face.bbox_x1 * sx))
                ry = oy + int(round(face.bbox_y1 * sy))
                rw = max(8, int(round((face.bbox_x2 - face.bbox_x1) * sx)))
                rh = max(8, int(round((face.bbox_y2 - face.bbox_y1) * sy)))
                box_rect = QRect(rx, ry, rw, rh)

                is_active = face.id == self._active_face_id
                is_confirmed = face.status == "confirmed"

                if is_confirmed:
                    # Assigned faces ALWAYS stay green so tagging gives immediate visual feedback
                    color = QColor("#2ECC71")
                    pen_w = 3.5 if is_active else 2.0
                elif is_active:
                    # Unassigned/suggested/ignored face currently being edited stands out in bright blue
                    color = QColor("#38BDF8")
                    pen_w = 4.0
                elif face.status == "suggested":
                    color = QColor("#F59E0B")
                    pen_w = 2.0
                elif face.status == "ignored":
                    color = QColor("#64748B")
                    pen_w = 1.5
                else:
                    color = QColor("#CBD5E1")
                    pen_w = 2.0

                if is_active:
                    # Outer glow ring (green for selected tagged face, blue for untagged face being edited)
                    glow_color = (
                        QColor(46, 204, 113, 125) if is_confirmed else QColor(56, 189, 248, 120)
                    )
                    fill_color = (
                        QColor(46, 204, 113, 24) if is_confirmed else QColor(56, 189, 248, 28)
                    )
                    painter.setPen(QPen(glow_color, 9.0))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRoundedRect(box_rect.adjusted(-1, -1, 1, 1), 6, 6)
                    painter.setPen(QPen(color, pen_w))
                    painter.setBrush(fill_color)
                else:
                    painter.setPen(QPen(color, pen_w))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(box_rect, 4, 4)

                if face.person_name:
                    base_label = face.person_name
                elif face.suggested_person_name:
                    base_label = f"{face.suggested_person_name}? ({int(face.suggestion_score * 100)}%)"
                elif face.status == "ignored":
                    base_label = f"#{idx + 1} Ignored"
                else:
                    base_label = f"#{idx + 1} Untagged"

                if is_active and is_confirmed:
                    label = f"✓ {base_label} (Selected)"
                elif is_active:
                    label = f"▶ EDITING: {base_label}"
                else:
                    label = base_label
                lbl_font = QFont("Segoe UI", 10 if is_active else 9, QFont.Weight.Bold)
                painter.setFont(lbl_font)
                fm_l = QFontMetrics(lbl_font)

                tw = fm_l.horizontalAdvance(label) + 14
                th = fm_l.height() + 8
                ly = ry - th - 4 if ry - th - 4 >= oy else ry + rh + 4
                lx = max(ox, min(ox + draw_w - tw, rx))
                label_rect = QRect(lx, ly, tw, th)
                if is_active:
                    painter.setPen(QPen(QColor("#FFFFFF"), 2.0))
                else:
                    painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color.red(), color.green(), color.blue(), 240))
                painter.drawRoundedRect(label_rect, 5, 5)
                painter.setPen(QColor("#0B111C"))
                painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, label)

                self._face_hit_rects.append((face.id, box_rect.united(label_rect)))
        else:
            self._recompute_hit_rects()

        # Draw live rubber-band box when manually drawing a new face region
        if self._draw_mode and self._drag_start is not None and self._drag_current is not None:
            drag_rect = QRect(self._drag_start, self._drag_current).normalized()
            pen = QPen(QColor("#38BDF8"), 2.5, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(QColor(56, 189, 248, 45))
            painter.drawRoundedRect(drag_rect, 4, 4)


CANDIDATE_ROLE = Qt.ItemDataRole.UserRole + 4


class ClearOnClickLineEdit(QLineEdit):
    """Line edit that clears auto-prefilled guesses on click so typing a new name is instant."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._prefilled: bool = False
        self.textEdited.connect(self._on_text_edited)

    def _on_text_edited(self, _text: str) -> None:
        self._prefilled = False

    def set_prefilled_text(self, text: str) -> None:
        self.blockSignals(True)
        self.setText(text)
        self.blockSignals(False)
        self._prefilled = bool(text)

    def mousePressEvent(self, event) -> None:
        if self._prefilled:
            self._prefilled = False
            self.clear()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if self._prefilled and event.text() and event.text().isprintable():
            self._prefilled = False
            self.clear()
        super().keyPressEvent(event)


class CandidateRowDelegate(QStyledItemDelegate):
    """Large, easy-to-click 48px rows with avatar, name, and match % badge."""

    def __init__(
        self,
        thumb_cache: Optional[ThumbnailCache],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._cache = thumb_cache

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        data = index.data(CANDIDATE_ROLE)
        if isinstance(data, dict) and data.get("header"):
            return QSize(240, 26)
        return QSize(240, 48)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        data = index.data(CANDIDATE_ROLE)
        if not isinstance(data, dict):
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if data.get("header"):
            painter.setPen(QColor("#8C96AE"))
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            painter.drawText(
                option.rect.adjusted(10, 4, -8, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                str(data.get("title", "")).upper(),
            )
            painter.restore()
            return

        r = option.rect.adjusted(4, 2, -4, -2)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        if hovered:
            painter.setBrush(QColor("#2B3B5C"))
            painter.setPen(QPen(QColor("#4F8CFF"), 1.0))
            painter.drawRoundedRect(r, 8, 8)
        elif selected:
            painter.setBrush(QColor("#232C40"))
            painter.setPen(QPen(QColor("#3D5A99"), 1.0))
            painter.drawRoundedRect(r, 8, 8)
        else:
            painter.setBrush(QColor("#1E222D"))
            painter.setPen(QPen(QColor("#2A2F3D"), 1.0))
            painter.drawRoundedRect(r, 8, 8)

        # Circular avatar
        av_size = 34
        ax = r.left() + 8
        ay = r.top() + (r.height() - av_size) // 2
        if self._cache is not None:
            pix = self._cache.get(data.get("avatar"), av_size, circular=True)
            painter.drawPixmap(ax, ay, pix)

        # Match % pill badge on right if score is present
        right_edge = r.right() - 10
        score = data.get("score")
        if score is not None:
            pct = int(round(float(score) * 100))
            badge_text = f"{pct}%"
            b_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
            fm_b = QFontMetrics(b_font)
            bw = max(40, fm_b.horizontalAdvance(badge_text) + 14)
            bh = 22
            bx = right_edge - bw
            by = r.top() + (r.height() - bh) // 2
            b_color = (
                QColor("#228B4E")
                if pct >= 70
                else (QColor("#D97706") if pct >= 55 else QColor("#3B4861"))
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(b_color)
            painter.drawRoundedRect(QRect(bx, by, bw, bh), 11, 11)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(b_font)
            painter.drawText(QRect(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, badge_text)
            right_edge = bx - 8

        # Large readable person name
        tx = ax + av_size + 10
        tw = max(40, right_edge - tx)
        n_font = QFont("Segoe UI", 11, QFont.Weight.DemiBold)
        painter.setFont(n_font)
        painter.setPen(QColor("#F2F5FA"))
        fm_n = QFontMetrics(n_font)
        elided = fm_n.elidedText(str(data.get("name", "")), Qt.TextElideMode.ElideRight, tw)
        painter.drawText(
            QRect(tx, r.top(), tw, r.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided,
        )
        painter.restore()


class PhotoTaggerWidget(QWidget):
    """
    Reusable interactive full-photo tagger widget with click-to-select face boxes,
    manual box drawing, zoom/pan, and a large right-side ranked person picker.
    Can live docked inside the main workspace OR popped out into a non-modal window.
    """

    assign_face_requested = pyqtSignal(int, str)  # face_id, person_name
    confirm_all_suggested_requested = pyqtSignal(list)  # List[(face_id, person_name)]
    ignore_all_remaining_requested = pyqtSignal(list)   # List[int] face_ids
    unassign_face_requested = pyqtSignal(int)     # face_id
    ignore_face_requested = pyqtSignal(int)       # face_id
    delete_face_requested = pyqtSignal(int)       # face_id
    training_excluded_changed = pyqtSignal(int, bool)  # face_id, excluded
    save_photo_requested = pyqtSignal(int)        # photo_id (write metadata to this single photo)
    close_requested = pyqtSignal()                # Back / Close / Esc
    popout_toggled = pyqtSignal()                 # Pop Out ↗ / ↙ Dock
    title_changed = pyqtSignal(str)               # updated window title

    def __init__(
        self,
        get_faces_cb: Callable[[int], List[FaceRecord]],
        get_people_names_cb: Callable[[], List[str]],
        add_manual_face_cb: Optional[Callable[[int, Tuple[float, float, float, float]], Optional[int]]] = None,
        get_ranked_candidates_cb: Optional[
            Callable[[int], Tuple[List[Tuple[str, Optional[str], float]], List[Tuple[str, Optional[str]]]]]
        ] = None,
        thumb_cache: Optional[ThumbnailCache] = None,
        auto_advance_face: bool = True,
        show_boxes_default: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._photo_list: List[Tuple[int, str]] = []
        self._current_idx: int = 0
        self._get_faces = get_faces_cb
        self._get_people_names = get_people_names_cb
        self._add_manual_face = add_manual_face_cb
        self._get_ranked_candidates = get_ranked_candidates_cb
        self._thumb_cache = thumb_cache
        self._auto_advance_face = bool(auto_advance_face)
        self._show_boxes_default = bool(show_boxes_default)
        self._is_docked: bool = True
        self._faces: List[FaceRecord] = []
        self._active_face_id: Optional[int] = None
        self._top_matches: List[Tuple[str, Optional[str], float]] = []
        self._all_people_items: List[Tuple[str, Optional[str]]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # Zone 1 — Top Bar: Back + File Path + Grouped Box Tools + Pop Out / Dock + Folder
        top = QHBoxLayout()
        top.setSpacing(8)

        self.btn_back = QPushButton("← Back")
        self.btn_back.setToolTip("Return to previous view (Esc)")
        self.btn_back.setStyleSheet(
            "QPushButton { font-weight: 700; padding: 6px 12px; }"
        )
        self.btn_back.clicked.connect(self.close_requested.emit)
        top.addWidget(self.btn_back)

        self.path_lbl = QLabel("")
        self.path_lbl.setStyleSheet("color: #A6AEBF; font-size: 12px;")
        top.addWidget(self.path_lbl, 1)

        # Box management group (all box tools right next to each other)
        self.btn_add_box = QPushButton("+ Add Box")
        self.btn_add_box.setCheckable(True)
        self.btn_add_box.setToolTip("Click, then drag a rectangle over an undetected face")
        self.btn_add_box.setVisible(self._add_manual_face is not None)
        self.btn_add_box.toggled.connect(self._on_add_box_toggled)
        top.addWidget(self.btn_add_box)

        self.btn_delete_box = QPushButton("Delete Box")
        self.btn_delete_box.setProperty("accent", "danger")
        self.btn_delete_box.setToolTip("Permanently remove the currently selected face box")
        self.btn_delete_box.clicked.connect(self._on_delete_box)
        top.addWidget(self.btn_delete_box)

        self.btn_toggle_boxes = QPushButton(
            "Face Boxes: ON" if self._show_boxes_default else "Face Boxes: OFF"
        )
        self.btn_toggle_boxes.setCheckable(True)
        self.btn_toggle_boxes.setChecked(self._show_boxes_default)
        self.btn_toggle_boxes.setToolTip("Toggle face bounding boxes and name labels on/off")
        self.btn_toggle_boxes.setStyleSheet(
            """
            QPushButton {
                font-size: 13px; font-weight: 700; padding: 6px 14px;
                background-color: #272C3A; border: 1px solid #4A5568; border-radius: 6px;
                color: #CBD5E1;
            }
            QPushButton:checked {
                background-color: #244B8A; border: 1px solid #4F8CFF; color: #FFFFFF;
            }
            """
        )
        self.btn_toggle_boxes.toggled.connect(self._on_toggle_boxes)
        top.addWidget(self.btn_toggle_boxes)

        sep_v = QFrame()
        sep_v.setFrameShape(QFrame.Shape.VLine)
        sep_v.setStyleSheet("color: #353B4B;")
        top.addWidget(sep_v)

        self.btn_popout = QPushButton("Pop Out ↗")
        self.btn_popout.setToolTip(
            "Detach into a separate non-modal window (clicking photos in the main window updates it live)"
        )
        self.btn_popout.clicked.connect(self.popout_toggled.emit)
        top.addWidget(self.btn_popout)

        self.btn_maximize = QPushButton("Maximize")
        self.btn_maximize.setVisible(False)
        self.btn_maximize.clicked.connect(self._toggle_maximize)
        top.addWidget(self.btn_maximize)

        self.btn_save_photo = QPushButton("Save Tags to File")
        self.btn_save_photo.setProperty("accent", "warning")
        self.btn_save_photo.setToolTip(
            "Write face tags directly to this single photo file right now (preserves file timestamp)"
        )
        self.btn_save_photo.clicked.connect(self._on_save_current_photo)
        top.addWidget(self.btn_save_photo)

        btn_open = QPushButton("Open Folder")
        btn_open.clicked.connect(self._open_folder)
        top.addWidget(btn_open)
        layout.addLayout(top)

        # Color Legend + Workflow Hint Bar
        legend_row = QHBoxLayout()
        legend_row.setSpacing(14)

        def _legend_chip(dot_color: str, text: str) -> QLabel:
            lbl = QLabel(f"<span style='color:{dot_color}; font-size:14px;'>●</span> {text}")
            lbl.setStyleSheet("color: #C6CEDE; font-size: 12px;")
            return lbl

        legend_row.addWidget(_legend_chip("#2ECC71", "<b>Green</b> = Tagged (Glow = Selected)"))
        legend_row.addWidget(_legend_chip("#38BDF8", "<b>Blue</b> = Editing Untagged"))
        legend_row.addWidget(_legend_chip("#F59E0B", "<b>Amber</b> = Suggested"))
        legend_row.addWidget(_legend_chip("#CBD5E1", "<b>Gray</b> = Untagged"))
        legend_row.addStretch(1)

        self.hint_lbl = QLabel("Scroll wheel to zoom • Drag to pan when zoomed")
        self.hint_lbl.setStyleSheet("color: #8C96AE; font-size: 12px;")
        legend_row.addWidget(self.hint_lbl)
        layout.addLayout(legend_row)

        # Zone 2 — Main Splitter: Left Photo Canvas (+ Zoom Bar) | Right Tagging & Nav Panel
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_col = QWidget()
        left_layout = QVBoxLayout(left_col)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        self.canvas = PhotoCanvasWidget(QPixmap(), 1, 1, [], None)
        self.canvas.set_show_boxes(self._show_boxes_default)
        self.canvas.face_clicked.connect(self._on_canvas_face_clicked)
        self.canvas.box_drawn.connect(self._on_manual_box_drawn)
        self.canvas.zoom_changed.connect(self._on_zoom_changed)
        left_layout.addWidget(self.canvas, 1)

        # Slim Zoom & Done Bar directly below the photo
        zoom_bar = QHBoxLayout()
        zoom_bar.setSpacing(6)
        btn_zoom_out = QPushButton("−")
        btn_zoom_out.setFixedSize(34, 34)
        btn_zoom_out.setStyleSheet("font-size: 16px; font-weight: 700;")
        btn_zoom_out.clicked.connect(lambda: self.canvas.zoom_by(1.0 / 1.25))
        zoom_bar.addWidget(btn_zoom_out)

        self.btn_reset_zoom = QPushButton("100%")
        self.btn_reset_zoom.setMinimumHeight(34)
        self.btn_reset_zoom.setMinimumWidth(68)
        self.btn_reset_zoom.setToolTip("Reset zoom to fit window (or double-click photo)")
        self.btn_reset_zoom.clicked.connect(self.canvas.reset_zoom)
        zoom_bar.addWidget(self.btn_reset_zoom)

        btn_zoom_in = QPushButton("+")
        btn_zoom_in.setFixedSize(34, 34)
        btn_zoom_in.setStyleSheet("font-size: 16px; font-weight: 700;")
        btn_zoom_in.clicked.connect(lambda: self.canvas.zoom_by(1.25))
        zoom_bar.addWidget(btn_zoom_in)

        zoom_bar.addStretch(1)

        self.btn_close = QPushButton("← Back to Grid")
        self.btn_close.setMinimumHeight(34)
        self.btn_close.clicked.connect(self.close_requested.emit)
        zoom_bar.addWidget(self.btn_close)
        left_layout.addLayout(zoom_bar)
        splitter.addWidget(left_col)

        # Right-side Primary Tagging & Navigation Panel
        side_panel = QWidget()
        side_panel.setMinimumWidth(330)
        side_panel.setMaximumWidth(450)
        side_panel.setStyleSheet(
            "QWidget#side_panel { background-color: #1A1D26; border: 1px solid #2B303D; border-radius: 8px; }"
        )
        side_panel.setObjectName("side_panel")
        sp_layout = QVBoxLayout(side_panel)
        sp_layout.setContentsMargins(10, 10, 10, 10)
        sp_layout.setSpacing(8)

        # Top: Large, easy-to-click ranked contenders + all people list
        self.candidate_list = QListWidget()
        self.candidate_list.setStyleSheet("QListWidget { background: transparent; border: none; }")
        self.candidate_list.setItemDelegate(CandidateRowDelegate(self._thumb_cache, self.candidate_list))
        self.candidate_list.setMouseTracking(True)
        self.candidate_list.setSpacing(2)
        self.candidate_list.itemClicked.connect(self._on_candidate_clicked)
        sp_layout.addWidget(self.candidate_list, 1)

        # ── Card 1: Selected Face Actions ──
        face_card = QFrame()
        face_card.setObjectName("face_card")
        face_card.setStyleSheet(
            "QFrame#face_card { background-color: #202430; border: 1px solid #2F3647; border-radius: 8px; }"
        )
        fc_layout = QVBoxLayout(face_card)
        fc_layout.setContentsMargins(10, 9, 10, 9)
        fc_layout.setSpacing(7)

        # Face thumbnail + status + face selector
        sel_row = QHBoxLayout()
        sel_row.setSpacing(9)
        self.selected_face_thumb = QLabel()
        self.selected_face_thumb.setFixedSize(56, 56)
        self.selected_face_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.selected_face_thumb.setStyleSheet(
            "border: 2px solid #38BDF8; border-radius: 8px; background: #101218;"
        )
        sel_row.addWidget(self.selected_face_thumb)

        sel_col = QVBoxLayout()
        sel_col.setSpacing(4)
        self.sel_title = QLabel("▶ Editing Untagged")
        self.sel_title.setStyleSheet("font-weight: 700; color: #38BDF8; font-size: 12px;")
        sel_col.addWidget(self.sel_title)

        self.face_selector = QComboBox()
        self.face_selector.currentIndexChanged.connect(self._on_face_sel_changed)
        sel_col.addWidget(self.face_selector)
        sel_row.addLayout(sel_col, 1)
        fc_layout.addLayout(sel_row)

        # Name Input + Primary Assign CTA side-by-side
        assign_row = QHBoxLayout()
        assign_row.setSpacing(6)
        self.name_input = ClearOnClickLineEdit()
        self.name_input.setPlaceholderText("Type or pick a name...")
        self.name_input.setClearButtonEnabled(True)
        self.name_input.setMinimumHeight(36)
        self.name_input.setStyleSheet(
            "QLineEdit { font-size: 13px; padding: 5px 9px; background-color: #161922; "
            "border: 2px solid #38BDF8; border-radius: 6px; color: #FFFFFF; }"
        )
        self.name_input.textChanged.connect(self._filter_candidate_list)
        self.name_input.returnPressed.connect(self._on_apply_assign)
        assign_row.addWidget(self.name_input, 1)

        self.btn_apply = QPushButton("✓ Assign")
        self.btn_apply.setMinimumHeight(36)
        self.btn_apply.setMinimumWidth(92)
        self.btn_apply.setToolTip("Assign this name to the selected face and jump to the next face")
        self.btn_apply.setStyleSheet(
            """
            QPushButton {
                background-color: #1FA85B; border: 1px solid #2ECC71; border-radius: 6px;
                color: #FFFFFF; font-size: 13px; font-weight: 700; padding: 5px 12px;
            }
            QPushButton:hover { background-color: #25BD67; }
            QPushButton:pressed { background-color: #188B4B; }
            QPushButton:disabled { background-color: #1E212B; color: #656D80; border-color: #292D3A; }
            """
        )
        self.btn_apply.clicked.connect(self._on_apply_assign)
        assign_row.addWidget(self.btn_apply, 0)
        fc_layout.addLayout(assign_row)

        # Compact secondary actions for this face: Unassign | Ignore Face | Skip AI learning
        face_sub_row = QHBoxLayout()
        face_sub_row.setSpacing(6)
        _sub_btn_style = (
            "QPushButton { background-color: #262B38; border: 1px solid #343B4D; border-radius: 5px; "
            "color: #C2CADB; font-size: 11px; font-weight: 600; padding: 4px 8px; }"
            "QPushButton:hover { background-color: #2F3545; color: #FFFFFF; }"
            "QPushButton:disabled { background-color: #1B1E27; color: #565E70; border-color: #262A36; }"
        )
        self.btn_unassign = QPushButton("Unassign")
        self.btn_unassign.setMinimumHeight(28)
        self.btn_unassign.setStyleSheet(_sub_btn_style)
        self.btn_unassign.setToolTip("Remove the current name from this face")
        self.btn_unassign.clicked.connect(self._on_unassign)
        face_sub_row.addWidget(self.btn_unassign)

        self.btn_ignore = QPushButton("Ignore Face")
        self.btn_ignore.setMinimumHeight(28)
        self.btn_ignore.setStyleSheet(_sub_btn_style)
        self.btn_ignore.setToolTip("Mark the selected face as ignored (not someone to tag)")
        self.btn_ignore.clicked.connect(self._on_ignore)
        face_sub_row.addWidget(self.btn_ignore)

        face_sub_row.addStretch(1)

        self.chk_exclude_training = QCheckBox("Skip AI")
        self.chk_exclude_training.setToolTip(
            "Exclude from AI Training: keeps the person tag and metadata, "
            "but stops the AI from learning from this face (great for blurry, side-profile, or back-of-head shots)."
        )
        self.chk_exclude_training.setStyleSheet("QCheckBox { color: #9CA6BC; font-size: 11px; spacing: 5px; }")
        self.chk_exclude_training.toggled.connect(self._on_exclude_training_toggled)
        face_sub_row.addWidget(self.chk_exclude_training)
        fc_layout.addLayout(face_sub_row)

        sp_layout.addWidget(face_card)

        # ── Card 2: Whole-Photo Batch Actions ──
        photo_card = QFrame()
        photo_card.setObjectName("photo_card")
        photo_card.setStyleSheet(
            "QFrame#photo_card { background-color: #161922; border: 1px solid #282D3C; border-radius: 8px; }"
        )
        pc_layout = QVBoxLayout(photo_card)
        pc_layout.setContentsMargins(10, 8, 10, 8)
        pc_layout.setSpacing(6)

        # Header row: WHOLE PHOTO label + compact inline progress pill
        pc_header = QHBoxLayout()
        pc_header.setSpacing(6)
        pc_title = QLabel("WHOLE PHOTO")
        pc_title.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #7F8A9E; letter-spacing: 0.8px;"
        )
        pc_header.addWidget(pc_title)
        pc_header.addStretch(1)

        self.photo_progress_lbl = QLabel("")
        self.photo_progress_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo_progress_lbl.setStyleSheet(
            "font-size: 11px; font-weight: 600; color: #A6AEBF; padding: 2px 8px; "
            "background-color: #222632; border-radius: 10px;"
        )
        pc_header.addWidget(self.photo_progress_lbl)
        pc_layout.addLayout(pc_header)

        # Batch Confirm Row: subtle bordered pills (won't compete visually with ✓ Assign)
        confirm_row = QHBoxLayout()
        confirm_row.setSpacing(6)
        self.btn_confirm_above_thresh = QPushButton("Confirm ≥ Thresh (0)")
        self.btn_confirm_above_thresh.setMinimumHeight(30)
        self.btn_confirm_above_thresh.setToolTip(
            "Confirm all above-threshold suggested (amber) matches on this photo"
        )
        self.btn_confirm_above_thresh.setStyleSheet(
            """
            QPushButton {
                background-color: #1B2B23; border: 1px solid #2C6E49; border-radius: 6px;
                color: #7CE8A8; font-size: 11px; font-weight: 700; padding: 4px 8px;
            }
            QPushButton:hover { background-color: #213B2E; border-color: #36935F; color: #FFFFFF; }
            QPushButton:pressed { background-color: #17261E; }
            QPushButton:disabled { background-color: #1B1E27; color: #565E70; border-color: #262A36; }
            """
        )
        self.btn_confirm_above_thresh.setEnabled(False)
        self.btn_confirm_above_thresh.clicked.connect(self._on_confirm_above_threshold)
        confirm_row.addWidget(self.btn_confirm_above_thresh, 1)

        self.btn_confirm_all_any = QPushButton("Confirm All (0)")
        self.btn_confirm_all_any.setMinimumHeight(30)
        self.btn_confirm_all_any.setToolTip(
            "Confirm all suggested and below-threshold (any %) guesses shown on this photo"
        )
        self.btn_confirm_all_any.setStyleSheet(
            """
            QPushButton {
                background-color: #1A2633; border: 1px solid #2B5E82; border-radius: 6px;
                color: #7DD3FC; font-size: 11px; font-weight: 700; padding: 4px 8px;
            }
            QPushButton:hover { background-color: #213447; border-color: #3888BD; color: #FFFFFF; }
            QPushButton:pressed { background-color: #15202B; }
            QPushButton:disabled { background-color: #1B1E27; color: #565E70; border-color: #262A36; }
            """
        )
        self.btn_confirm_all_any.setEnabled(False)
        self.btn_confirm_all_any.clicked.connect(self._on_confirm_all_any)
        confirm_row.addWidget(self.btn_confirm_all_any, 1)
        pc_layout.addLayout(confirm_row)

        self.btn_ignore_remaining = QPushButton("Ignore Remaining Untagged (0)")
        self.btn_ignore_remaining.setMinimumHeight(28)
        self.btn_ignore_remaining.setToolTip(
            "Ignore all remaining untagged faces on this photo (keeps already-tagged faces)"
        )
        self.btn_ignore_remaining.setStyleSheet(_sub_btn_style)
        self.btn_ignore_remaining.setEnabled(False)
        self.btn_ignore_remaining.clicked.connect(self._on_ignore_all_remaining)
        pc_layout.addWidget(self.btn_ignore_remaining)

        sp_layout.addWidget(photo_card)

        # Bottom Navigation Row
        nav_row = QHBoxLayout()
        nav_row.setSpacing(8)
        self.btn_prev = QPushButton("◀ Prev")
        self.btn_prev.setMinimumHeight(42)
        self.btn_prev.setStyleSheet(
            "QPushButton { font-size: 13px; font-weight: 700; padding: 6px 12px; }"
        )
        self.btn_prev.clicked.connect(lambda: self._step_photo(-1))
        nav_row.addWidget(self.btn_prev, 1)

        self.btn_next = QPushButton("Next Photo ▶")
        self.btn_next.setMinimumHeight(42)
        self.btn_next.setProperty("accent", "primary")
        self.btn_next.setStyleSheet(
            """
            QPushButton {
                background-color: #2F74FF; border: 1px solid #528CFF; border-radius: 6px;
                color: #FFFFFF; font-size: 14px; font-weight: 700; padding: 6px 14px;
            }
            QPushButton:hover { background-color: #4282FF; }
            QPushButton:disabled { background-color: #1E212B; color: #656D80; border-color: #292D3A; }
            """
        )
        self.btn_next.clicked.connect(lambda: self._step_photo(1))
        nav_row.addWidget(self.btn_next, 2)
        sp_layout.addLayout(nav_row)

        splitter.addWidget(side_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([930, 340])
        layout.addWidget(splitter, 1)

    def set_docked_mode(self, is_docked: bool) -> None:
        self._is_docked = bool(is_docked)
        self.btn_back.setVisible(self._is_docked)
        self.btn_maximize.setVisible(not self._is_docked)
        if self._is_docked:
            self.btn_popout.setText("Pop Out ↗")
            self.btn_popout.setToolTip(
                "Detach into a separate non-modal window (clicking photos in the main window updates it live)"
            )
            self.btn_close.setText("← Back to Grid")
        else:
            self.btn_popout.setText("↙ Dock")
            self.btn_popout.setToolTip("Dock the Photo Tagger back inside the main window")
            self.btn_close.setText("Close Window")
            win = self.window()
            if win is not None:
                self.btn_maximize.setText("Restore" if win.isMaximized() else "Maximize")

    def load_photos(
        self,
        photo_list: Sequence[Tuple[int, str]],
        start_index: int = 0,
        active_face_id: Optional[int] = None,
        auto_advance_face: Optional[bool] = None,
        show_boxes_default: Optional[bool] = None,
    ) -> None:
        if not photo_list:
            return
        if auto_advance_face is not None:
            self._auto_advance_face = bool(auto_advance_face)
        if show_boxes_default is not None:
            self._show_boxes_default = bool(show_boxes_default)
            self.btn_toggle_boxes.blockSignals(True)
            self.btn_toggle_boxes.setChecked(self._show_boxes_default)
            self.btn_toggle_boxes.setText(
                "Face Boxes: ON" if self._show_boxes_default else "Face Boxes: OFF"
            )
            self.btn_toggle_boxes.blockSignals(False)
            self.canvas.set_show_boxes(self._show_boxes_default)
        if self.btn_add_box.isChecked():
            self.btn_add_box.setChecked(False)
        self._photo_list = list(photo_list)
        self._current_idx = max(0, min(len(self._photo_list) - 1, start_index))
        self._active_face_id = active_face_id
        self._load_current_photo(preferred_face_id=active_face_id)

    def clear_photo(self) -> None:
        """Release full-resolution pixmap from memory when returning to a grid."""
        self._photo_list = []
        self._faces = []
        self._active_face_id = None
        self.canvas.set_photo(QPixmap(), 1, 1, [], None)
        self.selected_face_thumb.clear()
        self.face_selector.blockSignals(True)
        self.face_selector.clear()
        self.face_selector.blockSignals(False)
        self.candidate_list.clear()
        self.name_input.set_prefilled_text("")
        self.path_lbl.setText("")
        self.photo_progress_lbl.setText("")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self.btn_add_box.isChecked():
                self.btn_add_box.setChecked(False)
            else:
                self.close_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _current_photo(self) -> Optional[Tuple[int, str]]:
        if not self._photo_list or not (0 <= self._current_idx < len(self._photo_list)):
            return None
        return self._photo_list[self._current_idx]

    def _open_folder(self) -> None:
        cur = self._current_photo()
        if cur is not None:
            reveal_in_file_manager(cur[1])

    def _on_save_current_photo(self) -> None:
        cur = self._current_photo()
        if cur is not None:
            self.save_photo_requested.emit(int(cur[0]))

    def _on_toggle_boxes(self, checked: bool) -> None:
        self.canvas.set_show_boxes(checked)
        self.btn_toggle_boxes.setText("Face Boxes: ON" if checked else "Face Boxes: OFF")

    def _on_zoom_changed(self, zoom: float) -> None:
        self.btn_reset_zoom.setText(f"{int(round(zoom * 100))}%")

    def _on_add_box_toggled(self, checked: bool) -> None:
        self.canvas.set_draw_mode(checked)
        if checked:
            self.btn_toggle_boxes.setChecked(True)
            self.hint_lbl.setText("Draw Mode: Click and drag a rectangle around the face on the photo...")
            self.hint_lbl.setStyleSheet("color: #2ECC71; font-size: 12px; font-weight: 600;")
        else:
            self.hint_lbl.setText(
                "Tip: Scroll wheel to zoom in/out (drag to pan when zoomed) • Click any face box, then single-click a person on the right."
            )
            self.hint_lbl.setStyleSheet("color: #7FB0FF; font-size: 12px;")

    def _on_manual_box_drawn(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.btn_add_box.blockSignals(True)
        self.btn_add_box.setChecked(False)
        self.btn_add_box.blockSignals(False)
        self._on_add_box_toggled(False)
        cur = self._current_photo()
        if self._add_manual_face is None or cur is None:
            return
        photo_id, _ = cur
        new_fid = self._add_manual_face(photo_id, (x1, y1, x2, y2))
        if new_fid is not None:
            self._faces = self._get_faces(photo_id)
            self._active_face_id = new_fid
            self.canvas.update_faces(self._faces, self._active_face_id)
            self._refresh_controls()
            self.name_input.setFocus()

    def _toggle_maximize(self) -> None:
        win = self.window()
        if win is None or self._is_docked:
            return
        if win.isMaximized():
            win.showNormal()
            self.btn_maximize.setText("Maximize")
        else:
            win.showMaximized()
            self.btn_maximize.setText("Restore")

    def _step_photo(self, delta: int) -> None:
        new_idx = self._current_idx + delta
        if 0 <= new_idx < len(self._photo_list):
            self._current_idx = new_idx
            self._load_current_photo(preferred_face_id=None)

    def _pick_best_unassigned_face_id(self) -> Optional[int]:
        """Return the untagged face with the highest match confidence (%), or None."""
        best_id: Optional[int] = None
        best_key: Optional[Tuple[int, float, int, int]] = None
        for idx, f in enumerate(self._faces):
            if f.status not in ("unassigned", "suggested"):
                continue
            key = (
                1 if f.suggested_person_name else 0,
                float(f.suggestion_score or 0.0),
                1 if f.status == "suggested" else 0,
                -idx,
            )
            if best_key is None or key > best_key:
                best_key = key
                best_id = f.id
        return best_id

    def _load_current_photo(self, preferred_face_id: Optional[int]) -> None:
        cur = self._current_photo()
        if cur is None:
            return
        photo_id, photo_path = cur
        title_str = (
            f"Photo Tagger ({self._current_idx + 1}/{len(self._photo_list)}) — {Path(photo_path).name}"
        )
        self.title_changed.emit(title_str)
        self.btn_prev.setVisible(len(self._photo_list) > 1)
        self.btn_next.setVisible(len(self._photo_list) > 1)
        self.btn_prev.setEnabled(self._current_idx > 0)
        self.btn_next.setEnabled(self._current_idx < len(self._photo_list) - 1)

        pix, img_w, img_h = self._load_full_pixmap(photo_path)
        self.path_lbl.setText(f"{photo_path}  ({img_w} × {img_h})")

        self._faces = self._get_faces(photo_id)
        if preferred_face_id is not None and any(f.id == preferred_face_id for f in self._faces):
            self._active_face_id = preferred_face_id
        else:
            best_unassigned = self._pick_best_unassigned_face_id()
            self._active_face_id = best_unassigned if best_unassigned is not None else (
                self._faces[0].id if self._faces else None
            )

        self.canvas.set_photo(pix, img_w, img_h, self._faces, self._active_face_id)
        self._refresh_controls()

    def _refresh_controls(self) -> None:
        has_faces = len(self._faces) > 0
        self.face_selector.setEnabled(has_faces)
        self.name_input.setEnabled(has_faces)
        self.btn_apply.setEnabled(has_faces)
        self.btn_unassign.setEnabled(has_faces)
        self.btn_ignore.setEnabled(has_faces)
        self.btn_delete_box.setEnabled(has_faces)
        self.candidate_list.setEnabled(has_faces)

        # Refresh face selector dropdown
        self.face_selector.blockSignals(True)
        self.face_selector.clear()
        active_idx = 0
        for idx, f in enumerate(self._faces):
            if f.person_name:
                desc = f"#{idx + 1}: {f.person_name}"
            elif f.suggested_person_name:
                desc = f"#{idx + 1}: {f.suggested_person_name}? ({int(f.suggestion_score * 100)}%)"
            elif f.status == "ignored":
                desc = f"#{idx + 1}: Ignored"
            else:
                desc = f"#{idx + 1}: Unassigned"
            self.face_selector.addItem(desc, f.id)
            if f.id == self._active_face_id:
                active_idx = idx
        if has_faces:
            self.face_selector.setCurrentIndex(active_idx)
        self.face_selector.blockSignals(False)

        # Update Confirm ≥ Threshold, Confirm All Any %, and Ignore Remaining buttons
        remaining_untagged = [
            f for f in self._faces if f.status in ("suggested", "unassigned")
        ]
        above_thresh = [
            f for f in self._faces if f.status == "suggested" and f.suggested_person_name
        ]
        any_pct = [f for f in remaining_untagged if f.suggested_person_name]

        self.btn_confirm_above_thresh.setText(f"Confirm ≥ Thresh ({len(above_thresh)})")
        self.btn_confirm_above_thresh.setEnabled(bool(above_thresh))

        self.btn_confirm_all_any.setText(f"Confirm All ({len(any_pct)})")
        self.btn_confirm_all_any.setEnabled(bool(any_pct))

        self.btn_ignore_remaining.setText(f"Ignore Remaining Untagged ({len(remaining_untagged)})")
        self.btn_ignore_remaining.setEnabled(bool(remaining_untagged))

        # Update compact photo tagging progress pill in Whole Photo header
        non_ignored = [f for f in self._faces if f.status != "ignored"]
        tagged_cnt = sum(1 for f in non_ignored if f.status == "confirmed")
        total_cnt = len(non_ignored)
        if total_cnt == 0:
            self.photo_progress_lbl.setText("No active faces")
            self.photo_progress_lbl.setStyleSheet(
                "font-size: 11px; font-weight: 600; color: #9CA6BC; padding: 2px 8px; "
                "background-color: #222632; border-radius: 10px;"
            )
        elif tagged_cnt >= total_cnt:
            self.photo_progress_lbl.setText(f"✓ All {total_cnt} tagged")
            self.photo_progress_lbl.setStyleSheet(
                "font-size: 11px; font-weight: 700; color: #7CE8A8; padding: 2px 8px; "
                "background-color: #1B2B23; border: 1px solid #2C6E49; border-radius: 10px;"
            )
        else:
            self.photo_progress_lbl.setText(f"{tagged_cnt}/{total_cnt} tagged")
            self.photo_progress_lbl.setStyleSheet(
                "font-size: 11px; font-weight: 600; color: #F5C36A; padding: 2px 8px; "
                "background-color: #2A251B; border: 1px solid #594420; border-radius: 10px;"
            )

        self._refresh_active_face_panel()

    def _refresh_active_face_panel(self) -> None:
        face = next((f for f in self._faces if f.id == self._active_face_id), None)
        if face is None:
            self.selected_face_thumb.clear()
            self.name_input.set_prefilled_text("")
            self.chk_exclude_training.blockSignals(True)
            self.chk_exclude_training.setChecked(False)
            self.chk_exclude_training.setEnabled(False)
            self.chk_exclude_training.blockSignals(False)
            self._top_matches = []
            self._all_people_items = []
            self._populate_candidate_list("")
            return

        self.chk_exclude_training.blockSignals(True)
        is_manual = face.det_score <= 0.0
        self.chk_exclude_training.setChecked(bool(face.exclude_from_training or is_manual))
        self.chk_exclude_training.setEnabled(not is_manual)
        self.chk_exclude_training.setText("Manual (no AI)" if is_manual else "Skip AI")
        self.chk_exclude_training.blockSignals(False)

        if self._thumb_cache is not None:
            self.selected_face_thumb.setPixmap(
                self._thumb_cache.get(face.thumbnail_path, 52, circular=False)
            )

        if face.status == "confirmed":
            self.sel_title.setText("✓ Tagged (Selected)")
            self.sel_title.setStyleSheet("font-weight: 700; color: #2ECC71; font-size: 12px;")
            self.selected_face_thumb.setStyleSheet(
                "border: 2px solid #2ECC71; border-radius: 8px; background: #101218;"
            )
            self.name_input.setStyleSheet(
                "QLineEdit { font-size: 13px; padding: 5px 9px; background-color: #161922; "
                "border: 2px solid #2ECC71; border-radius: 6px; color: #FFFFFF; }"
            )
            self.btn_apply.setText("✓ Update")
        else:
            self.sel_title.setText("▶ Editing Untagged")
            self.sel_title.setStyleSheet("font-weight: 700; color: #38BDF8; font-size: 12px;")
            self.selected_face_thumb.setStyleSheet(
                "border: 2px solid #38BDF8; border-radius: 8px; background: #101218;"
            )
            self.name_input.setStyleSheet(
                "QLineEdit { font-size: 13px; padding: 5px 9px; background-color: #161922; "
                "border: 2px solid #38BDF8; border-radius: 6px; color: #FFFFFF; }"
            )
            self.btn_apply.setText("✓ Assign")

        if face.person_name:
            self.name_input.set_prefilled_text(face.person_name)
        elif face.suggested_person_name:
            self.name_input.set_prefilled_text(face.suggested_person_name)
        else:
            self.name_input.set_prefilled_text("")

        # Load ranked contenders + all people A-Z for this specific face
        if self._get_ranked_candidates is not None:
            self._top_matches, self._all_people_items = self._get_ranked_candidates(face.id)
        else:
            self._top_matches = []
            self._all_people_items = [
                (n, None) for n in sorted(self._get_people_names(), key=lambda s: s.lower())
            ]
        self._populate_candidate_list("")

    def _filter_candidate_list(self, query: str) -> None:
        # Don't filter when the box holds an untouched auto-prefilled guess
        if self.name_input._prefilled:
            self._populate_candidate_list("")
        else:
            self._populate_candidate_list(query)

    def _populate_candidate_list(self, query: str) -> None:
        q = query.strip().lower()
        self.candidate_list.clear()

        def _add_header(title: str) -> None:
            item = QListWidgetItem()
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setData(CANDIDATE_ROLE, {"header": True, "title": title})
            self.candidate_list.addItem(item)

        def _add_person(name: str, avatar: Optional[str], score: Optional[float]) -> None:
            item = QListWidgetItem()
            item.setData(
                CANDIDATE_ROLE,
                {"header": False, "name": name, "avatar": avatar, "score": score},
            )
            self.candidate_list.addItem(item)

        shown_top: set[str] = set()
        filtered_top = [
            (n, av, sc) for n, av, sc in self._top_matches if (not q or q in n.lower())
        ]
        if filtered_top:
            _add_header("Most Likely Matches")
            for n, av, sc in filtered_top:
                _add_person(n, av, sc)
                shown_top.add(n.lower())

        filtered_all = [
            (n, av)
            for n, av in self._all_people_items
            if n.lower() not in shown_top and (not q or q in n.lower())
        ]
        if filtered_all:
            _add_header("All People (A–Z)" if filtered_top else "Matching People")
            for n, av in filtered_all:
                _add_person(n, av, None)

    def _on_candidate_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(CANDIDATE_ROLE)
        if not isinstance(data, dict) or data.get("header"):
            return
        name = str(data.get("name", "")).strip()
        if name and self._active_face_id is not None:
            self.assign_face_requested.emit(int(self._active_face_id), name)
            self._reload_faces_after_edit(advance_to_next_unassigned=self._auto_advance_face)

    def _on_canvas_face_clicked(self, face_id: int) -> None:
        self._active_face_id = face_id
        for idx in range(self.face_selector.count()):
            if self.face_selector.itemData(idx) == face_id:
                self.face_selector.blockSignals(True)
                self.face_selector.setCurrentIndex(idx)
                self.face_selector.blockSignals(False)
                break
        self._refresh_active_face_panel()

    def _on_face_sel_changed(self, idx: int) -> None:
        fid = self.face_selector.itemData(idx)
        if fid is not None:
            self._active_face_id = int(fid)
            self.canvas.set_active_face(self._active_face_id)
            self._refresh_active_face_panel()

    def _reload_faces_after_edit(self, advance_to_next_unassigned: bool = True) -> None:
        cur = self._current_photo()
        if cur is None:
            return
        photo_id, _ = cur
        self._faces = self._get_faces(photo_id)
        if advance_to_next_unassigned:
            next_unassigned = self._pick_best_unassigned_face_id()
            if next_unassigned is not None:
                self._active_face_id = next_unassigned
        if self._active_face_id is None or not any(f.id == self._active_face_id for f in self._faces):
            self._active_face_id = self._faces[0].id if self._faces else None
        self.canvas.update_faces(self._faces, self._active_face_id)
        self._refresh_controls()

    def _on_apply_assign(self) -> None:
        fid = self.face_selector.currentData()
        name = self.name_input.text().strip()
        if fid is not None and name:
            self.assign_face_requested.emit(int(fid), name)
            self._reload_faces_after_edit(advance_to_next_unassigned=self._auto_advance_face)

    def _on_confirm_above_threshold(self) -> None:
        pairs = [
            (int(f.id), str(f.suggested_person_name).strip())
            for f in self._faces
            if f.status == "suggested" and f.suggested_person_name
        ]
        if pairs:
            self.confirm_all_suggested_requested.emit(pairs)
            self._reload_faces_after_edit(advance_to_next_unassigned=self._auto_advance_face)

    def _on_confirm_all_any(self) -> None:
        pairs = [
            (int(f.id), str(f.suggested_person_name).strip())
            for f in self._faces
            if f.status in ("suggested", "unassigned") and f.suggested_person_name
        ]
        if pairs:
            self.confirm_all_suggested_requested.emit(pairs)
            self._reload_faces_after_edit(advance_to_next_unassigned=self._auto_advance_face)

    def _on_ignore_all_remaining(self) -> None:
        ids = [int(f.id) for f in self._faces if f.status in ("suggested", "unassigned")]
        if ids:
            self.ignore_all_remaining_requested.emit(ids)
            self._reload_faces_after_edit(advance_to_next_unassigned=False)

    def _on_unassign(self) -> None:
        fid = self.face_selector.currentData()
        if fid is not None:
            self.unassign_face_requested.emit(int(fid))
            self._reload_faces_after_edit(advance_to_next_unassigned=False)

    def _on_ignore(self) -> None:
        fid = self.face_selector.currentData()
        if fid is not None:
            self.ignore_face_requested.emit(int(fid))
            self._reload_faces_after_edit(advance_to_next_unassigned=True)

    def _on_delete_box(self) -> None:
        fid = self.face_selector.currentData()
        if fid is not None:
            self.delete_face_requested.emit(int(fid))
            self._active_face_id = None
            self._reload_faces_after_edit(advance_to_next_unassigned=True)

    def _on_exclude_training_toggled(self, checked: bool) -> None:
        fid = self.face_selector.currentData()
        if fid is not None:
            self.training_excluded_changed.emit(int(fid), bool(checked))
            self._reload_faces_after_edit(advance_to_next_unassigned=False)

    @staticmethod
    def _load_full_pixmap(photo_path: str) -> Tuple[QPixmap, int, int]:
        try:
            with Image.open(photo_path) as img:
                img = ImageOps.exif_transpose(img)
                if img.mode != "RGB":
                    img = img.convert("RGB")
                w, h = img.size
                data = img.tobytes("raw", "RGB")
                qimg = QImage(data, w, h, 3 * w, QImage.Format.Format_RGB888)
                return QPixmap.fromImage(qimg.copy()), w, h
        except Exception:
            return QPixmap(), 1, 1


class FloatingPhotoTaggerWindow(QDialog):
    """Non-modal floating host window for PhotoTaggerWidget when popped out."""

    window_closed = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setModal(False)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setWindowTitle("Photo Tagger")
        self.resize(1280, 840)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

    def set_tagger_widget(self, widget: PhotoTaggerWidget) -> None:
        self._layout.addWidget(widget)

    def closeEvent(self, event) -> None:
        self.window_closed.emit()
        super().closeEvent(event)


# ----------------------------------------------------------------------
# Management Dialogs (Assign Person, Merge People, Folders)
# ----------------------------------------------------------------------


class AssignPersonDialog(QDialog):
    def __init__(
        self,
        people_names: Sequence[str],
        face_count: int,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Assign Face(s) to Person")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(f"Choose an existing person or type a new name for {face_count} face(s):")
        )

        sorted_names = sorted(people_names, key=lambda n: n.strip().lower())
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.addItems(sorted_names)
        self.combo.setCurrentIndex(-1)
        self.combo.lineEdit().setPlaceholderText("Person name...")
        completer = QCompleter(sorted_names, self.combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.combo.setCompleter(completer)
        layout.addWidget(self.combo)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_name(self) -> str:
        return self.combo.currentText().strip()


class MergePeopleDialog(QDialog):
    def __init__(
        self,
        source_person: PersonSummary,
        all_people: Sequence[PersonSummary],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Merge People")
        self.setMinimumWidth(420)
        self._source_name = source_person.name
        self._targets = sorted(
            [p for p in all_people if p.id != source_person.id],
            key=lambda p: p.name.strip().lower(),
        )

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                f"Merge all faces of <b>{source_person.name}</b> ({source_person.confirmed_count} confirmed) into:"
            )
        )

        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText("Filter target person by name...")
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.textChanged.connect(self._populate_targets)
        layout.addWidget(self.filter_input)

        self.target_combo = QComboBox()
        self.target_combo.currentIndexChanged.connect(self._update_result_hint)
        layout.addWidget(self.target_combo)

        self.result_hint = QLabel("")
        self.result_hint.setStyleSheet("color: #9CA6BC; font-size: 12px;")
        self.result_hint.setWordWrap(True)
        layout.addWidget(self.result_hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._populate_targets("")

    def _populate_targets(self, query: str) -> None:
        q = query.strip().lower()
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for p in self._targets:
            if not q or q in p.name.lower():
                self.target_combo.addItem(f"{p.name} ({p.confirmed_count} confirmed)", p.id)
        self.target_combo.blockSignals(False)
        self._update_result_hint()

    def _update_result_hint(self) -> None:
        pid = self.target_person_id()
        target = next((p for p in self._targets if p.id == pid), None)
        if target is not None:
            self.result_hint.setText(
                f"Result: All faces will be kept under \"{target.name}\", "
                f"and \"{self._source_name}\" will be removed."
            )
        else:
            self.result_hint.setText("No matching person found.")

    def target_person_id(self) -> Optional[int]:
        data = self.target_combo.currentData()
        return int(data) if data is not None else None


class FoldersDialog(QDialog):
    def __init__(
        self,
        folders: Sequence[str],
        exclude_patterns_raw: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Photo Library Folders & Exclusions")
        self.setMinimumSize(640, 440)
        self.rescan_folders: List[str] = []

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel("Manage root photo folders (recursively scanned for faces and existing tags):")
        )

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_widget.setStyleSheet(
            "background-color: #202430; border: 1px solid #353B4B; border-radius: 6px;"
        )
        for f in folders:
            self.list_widget.addItem(f)
        layout.addWidget(self.list_widget, 1)

        btn_row = QHBoxLayout()
        btn_add = QPushButton("Add Folder...")
        btn_add.setProperty("accent", "primary")
        btn_add.clicked.connect(self._add_folder)

        btn_remove = QPushButton("Remove Selected")
        btn_remove.clicked.connect(self._remove_selected)

        self.btn_rescan_sel = QPushButton("Force Rescan Selected")
        self.btn_rescan_sel.setProperty("accent", "warning")
        self.btn_rescan_sel.setToolTip(
            "Re-scan only the selected folder(s) and re-import any existing Picasa/Windows face tags"
        )
        self.btn_rescan_sel.clicked.connect(self._rescan_selected)

        self.btn_rescan_all = QPushButton("Force Rescan All")
        self.btn_rescan_all.setToolTip("Re-scan all listed folders and re-import existing face tags")
        self.btn_rescan_all.clicked.connect(self._rescan_all)

        btn_row.addWidget(btn_add)
        btn_row.addWidget(btn_remove)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_rescan_sel)
        btn_row.addWidget(self.btn_rescan_all)
        layout.addLayout(btn_row)

        # Exclusion patterns section
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: #2B303D; max-height: 1px; margin: 6px 0;")
        layout.addWidget(sep)

        excl_lbl = QLabel(
            "Exclude folders or files matching (comma-separated, supports * wildcards or full folder paths):"
        )
        excl_lbl.setStyleSheet("font-weight: 600; color: #DCE3F2;")
        layout.addWidget(excl_lbl)

        self.exclude_input = QLineEdit()
        self.exclude_input.setText(exclude_patterns_raw)
        self.exclude_input.setPlaceholderText(
            "e.g. @eaDir, .thumbnails, thumbnails, thumbs, *thumb*, .picasaoriginals"
        )
        self.exclude_input.setClearButtonEnabled(True)
        layout.addWidget(self.exclude_input)

        excl_hint = QLabel(
            "Matching folders are skipped during scans and removed from All Photos (actual files on disk are never touched)."
        )
        excl_hint.setStyleSheet("color: #8C96AE; font-size: 11px;")
        layout.addWidget(excl_hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_exclude_patterns_raw(self) -> str:
        return self.exclude_input.text().strip()

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Photo Folder")
        if folder:
            norm = os.path.normpath(os.path.abspath(folder))
            existing = [self.list_widget.item(i).text() for i in range(self.list_widget.count())]
            if norm not in existing:
                self.list_widget.addItem(norm)

    def _remove_selected(self) -> None:
        for item in self.list_widget.selectedItems():
            self.list_widget.takeItem(self.list_widget.row(item))

    def _rescan_selected(self) -> None:
        selected = [item.text() for item in self.list_widget.selectedItems()]
        if not selected:
            QMessageBox.information(
                self, "Select a Folder", "Select one or more folders in the list to force rescan."
            )
            return
        self.rescan_folders = selected
        self.accept()

    def _rescan_all(self) -> None:
        all_folders = self.get_folders()
        if not all_folders:
            return
        self.rescan_folders = all_folders
        self.accept()

    def get_folders(self) -> List[str]:
        return [self.list_widget.item(i).text() for i in range(self.list_widget.count())]


class SettingsDialog(QDialog):
    """Application settings dialog for metadata export, AI thresholds, and workflow options."""

    def __init__(
        self,
        current_settings: Dict[str, object],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings — AI Face Tagger")
        self.setMinimumWidth(560)
        self.cleanup_keywords_requested: bool = False
        self.upgrade_tags_requested: bool = False
        self.write_existing_ignored_requested: bool = False

        group_style = """
            QGroupBox {
                font-weight: 700;
                color: #DCE3F2;
                border: 1px solid #2B303D;
                border-radius: 8px;
                margin-top: 10px;
                padding: 12px 12px 10px 12px;
                background-color: #1A1D26;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
                color: #7FB0FF;
            }
        """

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        # --- 1. Metadata Export ---
        meta_group = QGroupBox("Metadata Export")
        meta_group.setStyleSheet(group_style)
        meta_layout = QVBoxLayout(meta_group)
        meta_layout.setSpacing(8)

        self.chk_write_keywords = QCheckBox(
            "Also save person names as keyword tags (XMP-dc:Subject & IPTC:Keywords)"
        )
        self.chk_write_keywords.setToolTip(
            "When checked, confirmed people are also written as searchable flat keywords "
            "(preserving existing non-person keywords). When unchecked, existing keywords are left untouched."
        )
        self.chk_write_keywords.setChecked(bool(current_settings.get("write_keywords", True)))
        meta_layout.addWidget(self.chk_write_keywords)

        cleanup_row = QHBoxLayout()
        cleanup_row.setContentsMargins(20, 0, 0, 4)
        self.btn_cleanup_keywords = QPushButton("Remove Person Names from Existing Photo Keywords...")
        self.btn_cleanup_keywords.setToolTip(
            "Scan library photos and strip person names from XMP-dc:Subject & IPTC:Keywords.\n"
            "Preserves all face regions, non-person keywords, and original file timestamps."
        )
        self.btn_cleanup_keywords.clicked.connect(self._on_cleanup_keywords)
        cleanup_row.addWidget(self.btn_cleanup_keywords)
        cleanup_row.addStretch(1)
        meta_layout.addLayout(cleanup_row)

        self.chk_write_mwg = QCheckBox(
            "Write Picasa / Lightroom / MWG face regions (XMP-mwg-rs:RegionInfo)"
        )
        self.chk_write_mwg.setChecked(bool(current_settings.get("write_mwg_regions", True)))
        meta_layout.addWidget(self.chk_write_mwg)

        self.chk_write_mp = QCheckBox(
            "Write Windows People / WLPG face regions (XMP-MP:RegionInfo)"
        )
        self.chk_write_mp.setChecked(bool(current_settings.get("write_mp_regions", True)))
        meta_layout.addWidget(self.chk_write_mp)

        upgrade_row = QHBoxLayout()
        upgrade_row.setContentsMargins(20, 0, 0, 4)
        self.btn_upgrade_tags = QPushButton(
            "Upgrade / Sync Existing Face Tags to Both Formats (MWG + Windows People)..."
        )
        self.btn_upgrade_tags.setToolTip(
            "Inspect all tagged photos and upgrade any Picasa-only or WLPG-only photos\n"
            "so they contain both MWG and Windows People face regions (skips photos that\n"
            "already have both; strictly preserves original file timestamps)."
        )
        self.btn_upgrade_tags.clicked.connect(self._on_upgrade_tags)
        upgrade_row.addWidget(self.btn_upgrade_tags)
        upgrade_row.addStretch(1)
        meta_layout.addLayout(upgrade_row)

        self.chk_write_ignored_metadata = QCheckBox(
            "Save ignored faces in private photo metadata (XMP-aifacetagger, invisible to other apps)"
        )
        self.chk_write_ignored_metadata.setToolTip(
            "Embeds ignored face boxes and a photo-level 'IgnoreUntagged' flag inside a private\n"
            "XMP-aifacetagger namespace so future rescans or other PCs automatically skip ignored\n"
            "strangers without showing 'Unknown' or extra boxes in Windows Photos, Lightroom, or DigiKam."
        )
        self.chk_write_ignored_metadata.setChecked(
            bool(current_settings.get("write_ignored_metadata", True))
        )
        meta_layout.addWidget(self.chk_write_ignored_metadata)

        ign_row = QHBoxLayout()
        ign_row.setContentsMargins(20, 0, 0, 4)
        self.btn_write_existing_ignored = QPushButton(
            "Write Existing Ignored Faces to Photo Metadata..."
        )
        self.btn_write_existing_ignored.setToolTip(
            "Retroactively write private XMP-aifacetagger ignored-face markers into all\n"
            "photos that already have ignored faces in your database (preserves all existing\n"
            "face tags, keywords, and original file timestamps)."
        )
        self.btn_write_existing_ignored.clicked.connect(self._on_write_existing_ignored)
        ign_row.addWidget(self.btn_write_existing_ignored)
        ign_row.addStretch(1)
        meta_layout.addLayout(ign_row)

        meta_form = QFormLayout()
        meta_form.setSpacing(8)

        self.spin_batch_size = QSpinBox()
        self.spin_batch_size.setRange(25, 500)
        self.spin_batch_size.setSingleStep(25)
        self.spin_batch_size.setValue(int(current_settings.get("exiftool_batch_size", 150)))
        self.spin_batch_size.setSuffix(" photos / batch")
        self.spin_batch_size.setFixedWidth(180)
        meta_form.addRow("ExifTool batch size:", self.spin_batch_size)

        et_row = QHBoxLayout()
        et_row.setSpacing(6)
        self.exiftool_input = QLineEdit()
        self.exiftool_input.setPlaceholderText("Auto-detect from PATH (recommended)")
        self.exiftool_input.setClearButtonEnabled(True)
        self.exiftool_input.setText(str(current_settings.get("exiftool_path", "") or ""))
        btn_browse_et = QPushButton("Browse...")
        btn_browse_et.clicked.connect(self._browse_exiftool)
        et_row.addWidget(self.exiftool_input, 1)
        et_row.addWidget(btn_browse_et)
        meta_form.addRow("Custom ExifTool path:", et_row)
        meta_layout.addLayout(meta_form)
        layout.addWidget(meta_group)

        # --- 2. AI Recognition & Clustering ---
        ai_group = QGroupBox("AI Recognition & Clustering")
        ai_group.setStyleSheet(group_style)
        ai_form = QFormLayout(ai_group)
        ai_form.setSpacing(10)

        def _dir_lbl(text: str) -> QLabel:
            lbl = QLabel(text)
            lbl.setStyleSheet("color: #8C96AE; font-size: 11px;")
            return lbl

        # Suggestion confidence threshold
        thresh_row = QHBoxLayout()
        thresh_row.addWidget(_dir_lbl("More Matches"))
        self.thresh_slider = QSlider(Qt.Orientation.Horizontal)
        self.thresh_slider.setRange(35, 85)
        thresh_val = int(round(float(current_settings.get("confidence_threshold", 0.55)) * 100))
        self.thresh_slider.setValue(max(35, min(85, thresh_val)))
        self.thresh_val_lbl = QLabel(f"{self.thresh_slider.value() / 100.0:.2f}")
        self.thresh_val_lbl.setFixedWidth(44)
        self.thresh_val_lbl.setStyleSheet("font-weight: 700; color: #7FB0FF;")
        self.thresh_slider.valueChanged.connect(
            lambda v: self.thresh_val_lbl.setText(f"{v / 100.0:.2f}")
        )
        thresh_row.addWidget(self.thresh_slider, 1)
        thresh_row.addWidget(_dir_lbl("Stricter"))
        thresh_row.addWidget(self.thresh_val_lbl)
        ai_form.addRow("Suggestion threshold:", thresh_row)

        # Cluster similarity distance
        dist_row = QHBoxLayout()
        dist_row.addWidget(_dir_lbl("Stricter"))
        self.dist_slider = QSlider(Qt.Orientation.Horizontal)
        self.dist_slider.setRange(30, 65)
        dist_val = int(round(float(current_settings.get("cluster_distance", 0.45)) * 100))
        self.dist_slider.setValue(max(30, min(65, dist_val)))
        self.dist_val_lbl = QLabel(f"{self.dist_slider.value() / 100.0:.2f}")
        self.dist_val_lbl.setFixedWidth(44)
        self.dist_val_lbl.setStyleSheet("font-weight: 700; color: #7FB0FF;")
        self.dist_slider.valueChanged.connect(
            lambda v: self.dist_val_lbl.setText(f"{v / 100.0:.2f}")
        )
        dist_row.addWidget(self.dist_slider, 1)
        dist_row.addWidget(_dir_lbl("Looser"))
        dist_row.addWidget(self.dist_val_lbl)
        ai_form.addRow("Unnamed cluster distance:", dist_row)

        # Minimum face detection confidence
        det_row = QHBoxLayout()
        det_row.addWidget(_dir_lbl("More Faces"))
        self.det_slider = QSlider(Qt.Orientation.Horizontal)
        self.det_slider.setRange(30, 90)
        det_val = int(round(float(current_settings.get("min_det_score", 0.50)) * 100))
        self.det_slider.setValue(max(30, min(90, det_val)))
        self.det_val_lbl = QLabel(f"{self.det_slider.value() / 100.0:.2f}")
        self.det_val_lbl.setFixedWidth(44)
        self.det_val_lbl.setStyleSheet("font-weight: 700; color: #7FB0FF;")
        self.det_slider.valueChanged.connect(
            lambda v: self.det_val_lbl.setText(f"{v / 100.0:.2f}")
        )
        det_row.addWidget(self.det_slider, 1)
        det_row.addWidget(_dir_lbl("Clearer Only"))
        det_row.addWidget(self.det_val_lbl)
        ai_form.addRow("Min face detection score:", det_row)

        ai_hint = QLabel(
            "Higher suggestion threshold = fewer false matches. Higher min detection score = fewer blurry background faces on future scans."
        )
        ai_hint.setWordWrap(True)
        ai_hint.setStyleSheet("color: #8C96AE; font-size: 11px;")
        ai_form.addRow(ai_hint)
        layout.addWidget(ai_group)

        # --- 3. Display & Photo Tagger Workflow ---
        ui_group = QGroupBox("Display & Photo Tagger")
        ui_group.setStyleSheet(group_style)
        ui_layout = QVBoxLayout(ui_group)
        ui_layout.setSpacing(8)

        thumb_row = QHBoxLayout()
        thumb_row.addWidget(QLabel("Default thumbnail size:"))
        self.thumb_slider = QSlider(Qt.Orientation.Horizontal)
        self.thumb_slider.setRange(72, 260)
        thumb_val = int(current_settings.get("unnamed_thumb_size", 110))
        self.thumb_slider.setValue(max(72, min(260, thumb_val)))
        self.thumb_val_lbl = QLabel(f"{self.thumb_slider.value()}px")
        self.thumb_val_lbl.setFixedWidth(48)
        self.thumb_val_lbl.setStyleSheet("font-weight: 700; color: #7FB0FF;")
        self.thumb_slider.valueChanged.connect(
            lambda v: self.thumb_val_lbl.setText(f"{v}px")
        )
        thumb_row.addWidget(self.thumb_slider, 1)
        thumb_row.addWidget(self.thumb_val_lbl)
        ui_layout.addLayout(thumb_row)

        self.chk_auto_advance = QCheckBox(
            "Auto-jump to next untagged face after assigning a name in Photo Tagger"
        )
        self.chk_auto_advance.setChecked(bool(current_settings.get("auto_advance_face", True)))
        ui_layout.addWidget(self.chk_auto_advance)

        self.chk_show_boxes = QCheckBox(
            "Show face boxes by default when opening Photo Tagger"
        )
        self.chk_show_boxes.setChecked(bool(current_settings.get("show_boxes_default", True)))
        ui_layout.addWidget(self.chk_show_boxes)

        layout.addWidget(ui_group)

        # Footer: Reset to Defaults | Cancel | Save Settings
        footer = QHBoxLayout()
        btn_reset = QPushButton("Reset to Defaults")
        btn_reset.clicked.connect(self._reset_defaults)
        footer.addWidget(btn_reset)
        footer.addStretch(1)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        footer.addWidget(btn_cancel)

        btn_save = QPushButton("Save Settings")
        btn_save.setProperty("accent", "primary")
        btn_save.clicked.connect(self._on_save)
        footer.addWidget(btn_save)
        layout.addLayout(footer)

    def _browse_exiftool(self) -> None:
        filt = "ExifTool Executable (exiftool*.exe);;All Files (*)" if sys.platform == "win32" else "All Files (*)"
        path, _ = QFileDialog.getOpenFileName(self, "Select ExifTool Executable", "", filt)
        if path:
            self.exiftool_input.setText(os.path.normpath(path))

    def _reset_defaults(self) -> None:
        self.chk_write_keywords.setChecked(True)
        self.chk_write_mwg.setChecked(True)
        self.chk_write_mp.setChecked(True)
        self.chk_write_ignored_metadata.setChecked(True)
        self.spin_batch_size.setValue(150)
        self.exiftool_input.clear()
        self.thresh_slider.setValue(55)
        self.dist_slider.setValue(45)
        self.det_slider.setValue(50)
        self.thumb_slider.setValue(110)
        self.chk_auto_advance.setChecked(True)
        self.chk_show_boxes.setChecked(True)

    def _on_cleanup_keywords(self) -> None:
        if self._validate_metadata_outputs():
            self.cleanup_keywords_requested = True
            self.accept()

    def _on_upgrade_tags(self) -> None:
        if not self.chk_write_mwg.isChecked() and not self.chk_write_mp.isChecked():
            QMessageBox.warning(
                self,
                "No Face Region Format Enabled",
                "Please enable at least one face region format (MWG or Windows People) before upgrading.",
            )
            return
        self.upgrade_tags_requested = True
        self.accept()

    def _on_write_existing_ignored(self) -> None:
        self.chk_write_ignored_metadata.setChecked(True)
        self.write_existing_ignored_requested = True
        self.accept()

    def _validate_metadata_outputs(self) -> bool:
        if (
            not self.chk_write_mwg.isChecked()
            and not self.chk_write_mp.isChecked()
            and not self.chk_write_keywords.isChecked()
        ):
            QMessageBox.warning(
                self,
                "No Metadata Output Selected",
                "Please enable at least one metadata format to write (MWG regions, Windows People regions, or keyword tags).",
            )
            return False
        return True

    def _on_save(self) -> None:
        if self._validate_metadata_outputs():
            self.accept()

    def get_settings(self) -> Dict[str, object]:
        return {
            "write_keywords": self.chk_write_keywords.isChecked(),
            "write_mwg_regions": self.chk_write_mwg.isChecked(),
            "write_mp_regions": self.chk_write_mp.isChecked(),
            "write_ignored_metadata": self.chk_write_ignored_metadata.isChecked(),
            "exiftool_batch_size": int(self.spin_batch_size.value()),
            "exiftool_path": self.exiftool_input.text().strip(),
            "confidence_threshold": self.thresh_slider.value() / 100.0,
            "cluster_distance": self.dist_slider.value() / 100.0,
            "min_det_score": self.det_slider.value() / 100.0,
            "unnamed_thumb_size": int(self.thumb_slider.value()),
            "auto_advance_face": self.chk_auto_advance.isChecked(),
            "show_boxes_default": self.chk_show_boxes.isChecked(),
        }


class SaveErrorReportDialog(QDialog):
    """Scrollable report showing grouped error reasons and exact per-file ExifTool errors."""

    def __init__(
        self,
        succeeded_count: int,
        failed_items: Sequence[Tuple[str, str]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Metadata Save Errors")
        self.resize(820, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        hdr = QLabel(
            f"Updated <b>{succeeded_count:,}</b> photo(s), "
            f"but <span style='color:#F87171;'><b>{len(failed_items):,}</b> failed</span>:"
        )
        hdr.setStyleSheet("font-size: 14px;")
        layout.addWidget(hdr)

        # Group counts by first line of error message
        reason_counts: Dict[str, int] = {}
        for _, err in failed_items:
            first_line = (err.strip().splitlines()[0] if err.strip() else "Unknown error")[:120]
            reason_counts[first_line] = reason_counts.get(first_line, 0) + 1

        summary_lines = [
            f"  • {cnt:,} × {reason}"
            for reason, cnt in sorted(reason_counts.items(), key=lambda kv: -kv[1])[:10]
        ]
        summary_lbl = QLabel("<b>Summary by Error Reason:</b><br>" + "<br>".join(summary_lines))
        summary_lbl.setWordWrap(True)
        summary_lbl.setStyleSheet(
            "background-color: #1D212B; border: 1px solid #2E3444; border-radius: 6px; "
            "padding: 8px 10px; color: #DCE3F2; font-size: 12px;"
        )
        layout.addWidget(summary_lbl)

        detail_lines = [f"{path}\n    -> {err.strip()}" for path, err in failed_items]
        self._report_text = "\n".join(detail_lines)

        text_box = QPlainTextEdit()
        text_box.setReadOnly(True)
        text_box.setPlainText(self._report_text)
        text_box.setStyleSheet(
            "QPlainTextEdit { background-color: #13161D; color: #D5DCEB; "
            "font-family: Consolas, monospace; font-size: 12px; border: 1px solid #2B303D; border-radius: 6px; }"
        )
        layout.addWidget(text_box, 1)

        btn_row = QHBoxLayout()
        btn_copy = QPushButton("Copy Full Report")
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(self._report_text))
        btn_row.addWidget(btn_copy)
        btn_row.addStretch(1)
        btn_ok = QPushButton("Close")
        btn_ok.setProperty("accent", "primary")
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)


class PendingTasksDialog(QDialog):
    """
    Shows all photos currently queued for metadata writing (dirty = 1) and lets
    the user inspect, clear individual/selected photos, or clear all pending tasks.
    """

    clear_selected_requested = pyqtSignal(list)  # List[int] photo_ids
    clear_all_requested = pyqtSignal()
    open_photo_requested = pyqtSignal(int, str)  # photo_id, photo_path
    save_all_requested = pyqtSignal()

    def __init__(
        self,
        pending_items: Sequence[Tuple[int, str, str, int]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pending Metadata Save Queue")
        self.resize(900, 560)
        self._all_items: List[Tuple[int, str, str, int]] = list(pending_items)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        self.header_lbl = QLabel("")
        self.header_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #FFFFFF;")
        top_row.addWidget(self.header_lbl)
        top_row.addStretch(1)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter by filename, folder, or person...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setFixedWidth(280)
        self.search_input.textChanged.connect(self._populate_tree)
        top_row.addWidget(self.search_input)
        layout.addLayout(top_row)

        hint = QLabel(
            "Clearing a pending task removes it from the ExifTool write queue without deleting "
            "any tags from your local database."
        )
        hint.setStyleSheet("color: #9CA6BC; font-size: 11px;")
        layout.addWidget(hint)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["File", "Queued Tags / Ignores", "Folder"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSortingEnabled(True)
        self.tree.setColumnWidth(0, 240)
        self.tree.setColumnWidth(1, 250)
        self.tree.setStyleSheet(
            """
            QTreeWidget {
                background-color: #151821;
                border: 1px solid #2B303D;
                border-radius: 6px;
                color: #DCE3F2;
                font-size: 12px;
            }
            QTreeWidget::item { padding: 4px 6px; }
            QTreeWidget::item:selected { background-color: #2B3B5C; color: #FFFFFF; }
            QHeaderView::section {
                background-color: #1E222E; color: #B4BED4;
                border: none; border-bottom: 1px solid #2B303D;
                padding: 6px 8px; font-weight: 700;
            }
            """
        )
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self.tree.itemDoubleClicked.connect(self._on_open_selected_photo)
        layout.addWidget(self.tree, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_open_photo = QPushButton("Open in Tagger")
        self.btn_open_photo.setEnabled(False)
        self.btn_open_photo.clicked.connect(self._on_open_selected_photo)
        btn_row.addWidget(self.btn_open_photo)

        self.btn_open_folder = QPushButton("Open Folder")
        self.btn_open_folder.setEnabled(False)
        self.btn_open_folder.clicked.connect(self._on_open_selected_folder)
        btn_row.addWidget(self.btn_open_folder)

        btn_row.addStretch(1)

        self.btn_clear_sel = QPushButton("Clear Selected (0)")
        self.btn_clear_sel.setToolTip("Remove selected photo(s) from the pending write queue")
        self.btn_clear_sel.setEnabled(False)
        self.btn_clear_sel.clicked.connect(self._on_clear_selected)
        btn_row.addWidget(self.btn_clear_sel)

        self.btn_clear_all = QPushButton("Clear All Pending")
        self.btn_clear_all.setProperty("accent", "danger")
        self.btn_clear_all.setToolTip("Clear the entire pending write queue")
        self.btn_clear_all.clicked.connect(self._on_clear_all)
        btn_row.addWidget(self.btn_clear_all)

        self.btn_save_now = QPushButton("Save Pending Now")
        self.btn_save_now.setProperty("accent", "warning")
        self.btn_save_now.clicked.connect(self._on_save_now)
        btn_row.addWidget(self.btn_save_now)

        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

        self._populate_tree()

    @staticmethod
    def _format_changes(confirmed_csv: str, ignored_cnt: int) -> str:
        parts: List[str] = []
        if confirmed_csv.strip():
            parts.append(confirmed_csv.replace(",", ", "))
        if ignored_cnt > 0:
            parts.append(f"{ignored_cnt} ignored")
        return "  •  ".join(parts) if parts else "Clear / update face tags"

    def set_items(self, pending_items: Sequence[Tuple[int, str, str, int]]) -> None:
        self._all_items = list(pending_items)
        self._populate_tree()

    def _populate_tree(self) -> None:
        q = self.search_input.text().strip().lower()
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        shown = 0
        for photo_id, photo_path, confirmed_csv, ignored_cnt in self._all_items:
            fname = os.path.basename(photo_path)
            folder = os.path.dirname(photo_path)
            changes = self._format_changes(confirmed_csv, ignored_cnt)
            if q and not (
                q in fname.lower() or q in folder.lower() or q in changes.lower()
            ):
                continue
            item = QTreeWidgetItem([fname, changes, folder])
            item.setData(0, Qt.ItemDataRole.UserRole, (photo_id, photo_path))
            item.setToolTip(0, photo_path)
            item.setToolTip(1, changes)
            item.setToolTip(2, folder)
            self.tree.addTopLevelItem(item)
            shown += 1
        self.tree.setSortingEnabled(True)
        total = len(self._all_items)
        if q:
            self.header_lbl.setText(f"Pending Metadata Writes: {shown:,} shown of {total:,} queued")
        else:
            self.header_lbl.setText(f"Pending Metadata Writes ({total:,} photo{'s' if total != 1 else ''})")
        self._update_buttons()

    def _selected_entries(self) -> List[Tuple[int, str]]:
        out: List[Tuple[int, str]] = []
        for item in self.tree.selectedItems():
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if data is not None:
                out.append((int(data[0]), str(data[1])))
        return out

    def _update_buttons(self) -> None:
        sel = self._selected_entries()
        has_any = len(self._all_items) > 0
        self.btn_open_photo.setEnabled(len(sel) == 1)
        self.btn_open_folder.setEnabled(len(sel) == 1)
        self.btn_clear_sel.setText(f"Clear Selected ({len(sel)})")
        self.btn_clear_sel.setEnabled(len(sel) > 0)
        self.btn_clear_all.setEnabled(has_any)
        self.btn_save_now.setEnabled(has_any)

    def _on_open_selected_photo(self) -> None:
        sel = self._selected_entries()
        if len(sel) == 1:
            pid, path = sel[0]
            self.open_photo_requested.emit(pid, path)

    def _on_open_selected_folder(self) -> None:
        sel = self._selected_entries()
        if len(sel) == 1:
            reveal_in_file_manager(sel[0][1])

    def _on_clear_selected(self) -> None:
        sel = self._selected_entries()
        if not sel:
            return
        ids = [pid for pid, _ in sel]
        self.clear_selected_requested.emit(ids)
        id_set = set(ids)
        self._all_items = [it for it in self._all_items if it[0] not in id_set]
        self._populate_tree()

    def _on_clear_all(self) -> None:
        if not self._all_items:
            return
        ans = QMessageBox.question(
            self,
            "Clear All Pending Tasks",
            f"Clear all {len(self._all_items):,} photo(s) from the pending save queue?\n\n"
            "Your face tags and ignores will remain saved in the app database, "
            "but they will not be written to the image files until modified again.",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.clear_all_requested.emit()
            self._all_items = []
            self._populate_tree()

    def _on_save_now(self) -> None:
        self.save_all_requested.emit()
        self.accept()
