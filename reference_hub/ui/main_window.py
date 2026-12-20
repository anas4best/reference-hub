"""Polished dark desktop interface for Reference Hub."""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import replace
import math
from pathlib import Path
from threading import Event
from PySide6.QtCore import QByteArray, QObject, QEvent, QPoint, QPointF, QRect, QRectF, QRunnable, QSize, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QKeySequence, QPixmap, QShortcut, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QScrollArea,
    QSplitter,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QTextEdit,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
)

from reference_hub.app_icon import application_icon
from reference_hub.database import Annotation, LibraryDatabase, Reference
from reference_hub.services.pdf_service import PageTextGeometry, PdfDocument, PdfError
from reference_hub.services.highlight_geometry import uncovered_parts
from reference_hub.services.native_pdf_sync import has_pending, managed_ids
from reference_hub.services.personal_notes import NoteStore
from reference_hub.services.reading_analytics import AnalyticsStore, ReadingTracker
from reference_hub.ui.analytics_page import AnalyticsPage
from reference_hub.ui.annotation_view import AnnotationPageLabel
from reference_hub.ui.notes_workspace import NotesWorkspace
from reference_hub.ui.reader_study_panel import ReaderStudyPanel
from reference_hub.ui.pdf_sync_controller import PdfSyncController


COLORS = {
    "blue": "#7c9bff",
    "teal": "#52d6bd",
    "violet": "#b69aff",
    "amber": "#f3bd75",
    "rose": "#f18ea5",
    "sky": "#70c8e8",
}


def svg_icon(name: str, color: str = "#a9b5c8", size: int = 20) -> QIcon:
    paths = {
        "dashboard": "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
        "library": "M4 5.2c2.9-.8 5.5-.4 8 1.3v13c-2.5-1.7-5.1-2.1-8-1.3z M20 5.2c-2.9-.8-5.5-.4-8 1.3v13c2.5-1.7 5.1-2.1 8-1.3z",
        "categories": "M3.5 6h6l2 2h9v10.5h-17z M4 6V4.5h6l1.5 1.5",
        "search": "M10.8 18.2a7.4 7.4 0 1 1 0-14.8 7.4 7.4 0 0 1 0 14.8z M16.3 16.3 21 21",
        "plus": "M12 4v16 M4 12h16",
        "clock": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 7v5l3.4 2",
        "chevron": "m9 5 7 7-7 7",
        "back": "m14.5 5-7 7 7 7",
        "next": "m9.5 5 7 7-7 7",
        "close": "m6 6 12 12 M18 6 6 18",
        "fullscreen": "M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5",
        "edit": "M12 20h9 M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z",
        "trash": "M4 7h16 M10 11v6 M14 11v6 M6 7l1 14h10l1-14 M9 7V4h6v3",
        "open": "M14 3h7v7 M21 3l-9 9 M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6",
        "select": "m5 3 13 10-6 1.2-2.4 6.1z M12.2 14.2l4.2 6",
        "highlight": "M4 16.5 15.8 4.7l3.5 3.5L7.5 20H4z M3 21h18",
        "area": "M4 4h16v16H4z M4 10h16 M10 4v16",
        "pen": "m4 20 4.2-1 10.6-10.6a2.1 2.1 0 0 0-3-3L5.2 16z M14.5 7.5l3 3",
        "eraser": "m7 17 9.7-10a2.1 2.1 0 0 1 3 3L11 19H7l-3-3 8.8-9 M12 19h8",
        "pin": "M12 21s7-6.3 7-12a7 7 0 1 0-14 0c0 5.7 7 12 7 12z M12 9.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
        "undo": "M9 14 4 9l5-5 M4 9h9a7 7 0 1 1 0 14h-2",
        "redo": "m15 14 5-5-5-5 M20 9h-9a7 7 0 1 0 0 14h2",
        "reset_zoom": "M4 4v6h6 M4.8 10A8 8 0 1 1 4 14",
        "rotate_left": "M3 10V4m0 0h6M3.5 8.5A9 9 0 1 1 3 13",
        "rotate_right": "M21 10V4m0 0h-6m5.5 4.5A9 9 0 1 0 21 13",
        "analytics": "M4 20h16 M7 16v-5 M12 16V5 M17 16V8",
    }
    path = paths.get(name, paths["library"])
    markup = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24"><path d="{path}" fill="none" stroke="{color}" '
        'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    pixmap = QPixmap()
    pixmap.loadFromData(QByteArray(markup.encode("utf-8")), "SVG")
    return QIcon(pixmap)


APP_STYLE = """
QMainWindow, QWidget {
    background: #0b1019;
    color: #edf2fa;
    font-family: "Inter", "Noto Sans", "Ubuntu", "Segoe UI", sans-serif;
    font-size: 13px;
}
QFrame#sidebar { background: #0e1521; border-right: 1px solid #202b3b; }
QFrame#topbar { background: #0e1521; border-bottom: 1px solid #202b3b; }
QLabel { background: transparent; }
QLabel[role="muted"] { color: #8f9caf; }
QLabel[role="eyebrow"] { color: #8291a8; font-size: 10px; font-weight: 700; letter-spacing: 1.5px; }
QLabel[role="title"] { color: #f1f5fb; font-size: 25px; font-weight: 700; }
QLabel[role="section"] { color: #edf2fa; font-size: 17px; font-weight: 650; }
QLabel[role="small"] { color: #8f9caf; font-size: 11px; }
QPushButton, QToolButton {
    color: #dce4f1; background: #182233; border: 1px solid #2a374b;
    border-radius: 9px; padding: 8px 12px; font-weight: 600;
}
QPushButton:hover, QToolButton:hover { background: #202d41; border-color: #3b4b66; }
QPushButton:pressed, QToolButton:pressed { background: #25334a; }
QPushButton:checked, QToolButton:checked { background:#213252; color:#eaf0ff; border-color:#3c547e; }
QToolButton#annotationTool { padding:5px; border-radius:8px; }
QToolButton#annotationTool:checked { background:#263b61; border-color:#7896e8; color:#ffffff; }
QPushButton#primaryButton {
    color: #101727; background: #9cb2ff; border: 1px solid #9cb2ff;
    padding: 10px 16px; font-weight: 700;
}
QPushButton#primaryButton:hover { background: #b0c0ff; }
QPushButton#quietButton { background: transparent; border-color: transparent; color: #aebbd0; }
QPushButton#quietButton:hover { background: #1a2536; border-color: #28364b; }
QPushButton#navButton {
    background: transparent; border: 1px solid transparent; color: #9eabc0;
    text-align: left; padding: 11px 13px; font-weight: 550;
}
QPushButton#navButton:hover { background: #182234; color: #e7edf8; }
QPushButton#navButton:checked { background: #1b2b48; color: #eaf0ff; border-color: #293e63; }
QLineEdit, QSpinBox, QComboBox {
    color: #eaf0f9; background: #141d2b; border: 1px solid #2a374b;
    border-radius: 9px; padding: 9px 11px; selection-background-color: #536daa;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #718ee4; }
QComboBox::drop-down { border: 0; width: 25px; }
QComboBox QAbstractItemView { background: #192334; color: #edf2fa; selection-background-color: #33486b; }
QSpinBox::up-button, QSpinBox::down-button { background: transparent; border: 0; width: 18px; }
QScrollArea { background: transparent; border: 0; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background: #344057; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: #52627e; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #192334; color: #e8eef8; border: 1px solid #31405a; padding: 5px; }
QMenu::item { padding: 8px 24px 8px 12px; border-radius: 5px; }
QMenu::item:selected { background: #293951; }
QDialog { background: #111925; }
QStatusBar { color: #8795aa; background: #0e1521; border-top: 1px solid #202b3b; }
"""


class ClickableCard(QFrame):
    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("subjectCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QFrame#subjectCard { background:#131d2b; border:1px solid #26344a; border-radius:14px; }"
            "QFrame#subjectCard:hover { background:#19263a; border-color:#41577e; }"
        )

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class ReferenceDialog(QDialog):
    def __init__(
        self,
        categories: list[dict],
        parent: QWidget,
        reference: Reference | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit reference" if reference else "Add a reference")
        self.setMinimumWidth(500)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 25, 26, 24)
        layout.setSpacing(18)

        heading = QLabel("Reference details")
        heading.setProperty("role", "section")
        layout.addWidget(heading)
        description = QLabel(
            "Reference Hub stores the PDF location and your reading progress. It never moves or copies your files."
        )
        description.setProperty("role", "muted")
        description.setWordWrap(True)
        layout.addWidget(description)

        form = QFormLayout()
        form.setVerticalSpacing(13)
        form.setHorizontalSpacing(15)
        self.title_input = QLineEdit(reference.title if reference else "")
        self.title_input.setPlaceholderText("e.g. Fundamentals of Aerodynamics")
        form.addRow("Title", self.title_input)

        self.path_input = QLineEdit(reference.file_path if reference else "")
        self.path_input.setPlaceholderText("Choose a PDF from your computer")
        self.path_input.setReadOnly(True)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        path_row = QWidget()
        path_layout = QHBoxLayout(path_row)
        path_layout.setContentsMargins(0, 0, 0, 0)
        path_layout.setSpacing(8)
        path_layout.addWidget(self.path_input, 1)
        path_layout.addWidget(browse)
        form.addRow("PDF file", path_row)

        self.category_combo = QComboBox()
        self._categories = categories
        for category in categories:
            self.category_combo.addItem(category["name"], category["id"])
        self.category_combo.addItem("＋  Create a subject…", -1)
        if reference:
            index = self.category_combo.findData(reference.category_id)
            if index >= 0:
                self.category_combo.setCurrentIndex(index)
        self.category_combo.currentIndexChanged.connect(self._category_selected)
        form.addRow("Subject", self.category_combo)
        self._last_category_id = self.category_combo.currentData()
        layout.addLayout(form)

        self._reference = reference
        if not reference:
            self.path_input.setText("")

        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save reference" if reference else "Add to library")
        save.setObjectName("primaryButton")
        save.clicked.connect(self._validate_and_accept)
        actions.addWidget(cancel)
        actions.addWidget(save)
        layout.addLayout(actions)

    def _browse(self) -> None:
        current = self.path_input.text()
        start = str(Path(current).parent) if current else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose a PDF reference",
            start,
            "PDF documents (*.pdf);;All files (*)",
        )
        if path:
            self.path_input.setText(path)
            if not self.title_input.text().strip():
                self.title_input.setText(Path(path).stem.replace("_", " "))

    def _category_selected(self, index: int) -> None:
        selected_id = self.category_combo.itemData(index)
        if selected_id != -1:
            self._last_category_id = selected_id
            return
        self.category_combo.blockSignals(True)
        previous_index = self.category_combo.findData(self._last_category_id)
        self.category_combo.setCurrentIndex(previous_index)
        self.category_combo.blockSignals(False)
        name, accepted = QInputDialog.getText(self, "New subject", "Subject name:")
        if not accepted or not name.strip():
            return
        try:
            from reference_hub.database import LibraryDatabase

            # The same parent window owns the active database instance.
            database: LibraryDatabase = self.parent().database  # type: ignore[attr-defined]
            category_id = database.add_category(name)
            self._categories = database.categories()
            self.category_combo.blockSignals(True)
            self.category_combo.clear()
            for category in self._categories:
                self.category_combo.addItem(category["name"], category["id"])
            self.category_combo.addItem("＋  Create a subject…", -1)
            self.category_combo.setCurrentIndex(self.category_combo.findData(category_id))
            self._last_category_id = category_id
            self.category_combo.blockSignals(False)
        except Exception as error:
            self.category_combo.blockSignals(False)
            QMessageBox.warning(self, "Subject not created", str(error))

    def _validate_and_accept(self) -> None:
        if not self.title_input.text().strip():
            QMessageBox.information(self, "Title required", "Add a title for this reference.")
            self.title_input.setFocus()
            return
        if not self._reference and not self.path_input.text().strip():
            QMessageBox.information(self, "PDF required", "Choose a PDF file to add to your library.")
            return
        if self.category_combo.currentData() is None or self.category_combo.currentData() == -1:
            QMessageBox.information(self, "Subject required", "Choose or create a subject for this reference.")
            return
        path_changed = self._reference and self.path_input.text() != self._reference.file_path
        if (not self._reference or path_changed) and not Path(self.path_input.text()).is_file():
            QMessageBox.information(self, "File unavailable", "Choose an existing PDF file.")
            return
        if (not self._reference or path_changed) and Path(self.path_input.text()).suffix.lower() != ".pdf":
            QMessageBox.information(self, "PDF required", "Choose a file with a .pdf extension.")
            return
        self.accept()

    @property
    def title(self) -> str:
        return self.title_input.text().strip()

    @property
    def file_path(self) -> Path:
        return Path(self.path_input.text())

    @property
    def category_id(self) -> int:
        return int(self.category_combo.currentData())


MIN_READER_ZOOM = 60
MAX_READER_ZOOM = 1000
DETAIL_ZOOM_THRESHOLD = 200
DETAIL_TILE_SIZE = 1024
READER_ZOOM_PRESETS = (60, 75, 90, 100, 110, 125, 150, 175, 200, 300, 500, 800, 1000)
READER_ZOOM_STEP = 10
NATIVE_PINCH_SENSITIVITY = 1.20
PAGE_RENDER_CACHE_LIMIT = 128 * 1024 * 1024
PAGE_PREFETCH_DELAY_MS = 120
PINCH_PREVIEW_INTERVAL_MS = 16


class PageRenderCache:
    """Small byte-limited LRU of page rasters and their selectable text geometry."""

    def __init__(self, limit_bytes: int = PAGE_RENDER_CACHE_LIMIT) -> None:
        self.limit_bytes = limit_bytes
        self.bytes_used = 0
        self._items: OrderedDict[tuple, tuple[tuple[QImage, object, object], int]] = OrderedDict()

    def get(self, key: tuple):
        entry = self._items.get(key)
        if entry is None:
            return None
        self._items.move_to_end(key)
        return entry[0]

    def contains(self, key: tuple) -> bool:
        return key in self._items

    def put(self, key: tuple, image: QImage, geometry: object, geometry_error: object) -> None:
        if not isinstance(image, QImage) or image.isNull():
            return
        image_bytes = int(image.sizeInBytes())
        geometry_bytes = 0
        if isinstance(geometry, PageTextGeometry):
            geometry_bytes = sum(64 + len(word.text.encode("utf-8")) for word in geometry.words)
        size = image_bytes + geometry_bytes
        if size > self.limit_bytes:
            return
        old = self._items.pop(key, None)
        if old:
            self.bytes_used -= old[1]
        self._items[key] = ((image, geometry, geometry_error), size)
        self.bytes_used += size
        while self.bytes_used > self.limit_bytes and self._items:
            _, (_, removed_size) = self._items.popitem(last=False)
            self.bytes_used -= removed_size

    def invalidate_page(self, page: int) -> None:
        for key in tuple(self._items):
            if len(key) > 5 and key[5] == page:
                _, size = self._items.pop(key)
                self.bytes_used -= size

    def clear(self) -> None:
        self._items.clear()
        self.bytes_used = 0


class ReaderScrollArea(QScrollArea):
    """Route reader zoom gestures while leaving ordinary scrolling to Qt."""

    zoomRequested = Signal(int, object)
    pinchRequested = Signal(float, object)
    viewChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._last_pinch_scale = 1.0
        self._page_widgets = ()
        self.viewport().grabGesture(Qt.GestureType.PinchGesture)

    def watch_page(self, host: QWidget, page: QWidget) -> None:
        self._page_widgets = (host, page)
        for widget in (host, page):
            widget.installEventFilter(self)
        page.grabGesture(Qt.GestureType.PinchGesture)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.viewChanged.emit()

    def _handle_gesture(self, widget: QWidget, event) -> bool:
        if event.type() == QEvent.Type.NativeGesture:
            if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                # Native zoom values describe the fractional change since the last event.
                factor = 1.0 + event.value()
                if math.isfinite(factor) and factor > 0:
                    # A small power curve makes the native touchpad gesture feel more
                    # responsive while preserving its direction and continuous scaling.
                    adjusted_factor = factor ** NATIVE_PINCH_SENSITIVITY
                    if math.isfinite(adjusted_factor) and adjusted_factor > 0:
                        self.pinchRequested.emit(adjusted_factor, event.globalPosition())
                event.accept()
                return True
        elif event.type() == QEvent.Type.Gesture:
            pinch = event.gesture(Qt.GestureType.PinchGesture)
            if pinch:
                state = pinch.state()
                if state == Qt.GestureState.GestureStarted:
                    self._last_pinch_scale = 1.0
                total = pinch.totalScaleFactor()
                if math.isfinite(total) and total > 0:
                    factor = total / self._last_pinch_scale
                    self._last_pinch_scale = total
                    if factor != 1.0:
                        point = widget.mapToGlobal(pinch.centerPoint().toPoint())
                        self.pinchRequested.emit(factor, point)
                if state in (Qt.GestureState.GestureFinished, Qt.GestureState.GestureCanceled):
                    self._last_pinch_scale = 1.0
                event.accept(pinch)
                return True
        return False

    def viewportEvent(self, event) -> bool:  # noqa: N802
        if self._handle_gesture(self.viewport(), event):
            return True
        return super().viewportEvent(event)

    def event(self, event) -> bool:
        if self._handle_gesture(self, event):
            return True
        return super().event(event)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched in getattr(self, "_page_widgets", ()):
            if self._handle_gesture(watched, event):
                return True
            if event.type() == QEvent.Type.Wheel:
                if self._zoom_wheel(event):
                    return True
                # Route page-local scrolling through the native scroll area.
                viewport = self.viewport()
                position = viewport.mapFromGlobal(event.globalPosition().toPoint())
                forwarded = QWheelEvent(
                    QPointF(position), event.globalPosition(), event.pixelDelta(), event.angleDelta(),
                    event.buttons(), event.modifiers(), event.phase(), event.inverted(),
                    event.source(), event.pointingDevice(),
                )
                forwarded.setAccepted(False)
                QApplication.sendEvent(viewport, forwarded)
                event.setAccepted(forwarded.isAccepted())
                return True
        return super().eventFilter(watched, event)

    def _zoom_wheel(self, event: QWheelEvent) -> bool:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoomRequested.emit(READER_ZOOM_STEP if delta > 0 else -READER_ZOOM_STEP,
                                        event.globalPosition())
            event.accept()
            return True
        return False

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if self._zoom_wheel(event):
            return
        pixels = event.pixelDelta()
        if not pixels.isNull():
            # Touchpads can provide pixel deltas without wheel angle steps.
            horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
            before = (horizontal.value(), vertical.value())
            horizontal.setValue(horizontal.value() - pixels.x())
            vertical.setValue(vertical.value() - pixels.y())
            if before != (horizontal.value(), vertical.value()):
                event.accept()
                return
            event.ignore()
            return
        super().wheelEvent(event)


class PdfRenderSignals(QObject):
    finished = Signal(int, int, int, object, object, object, object)


class PdfRenderTask(QRunnable):
    def __init__(self, document: PdfDocument, page: int, zoom: int, generation: int,
                 cache_key: tuple | None, *, prefetch: bool = False) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.document = document
        self.page = page
        self.zoom = zoom
        self.generation = generation
        self.cache_key = cache_key
        self.prefetch = prefetch
        self.signals = PdfRenderSignals()

    def run(self) -> None:
        geometry = None
        geometry_error = None
        try:
            combined = getattr(self.document, "render_with_geometry", None)
            if callable(combined):
                image, geometry, geometry_error = combined(self.page, self.zoom)
            else:
                preview = getattr(self.document, "render_preview", None)
                if self.zoom > DETAIL_ZOOM_THRESHOLD and callable(preview):
                    image = preview(self.page)
                else:
                    preview_zoom = 100 if self.zoom > DETAIL_ZOOM_THRESHOLD else self.zoom
                    image = self.document.render(self.page, preview_zoom)
                geometry_loader = getattr(self.document, "text_geometry", None)
                if callable(geometry_loader):
                    try:
                        geometry = geometry_loader(self.page)
                    except Exception as error:
                        geometry_error = str(error)
            self.signals.finished.emit(
                self.generation, self.page, self.zoom, image, geometry, geometry_error, None
            )
        except Exception as error:
            if not isinstance(error, PdfError):
                error = PdfError(f"This page couldn't be rendered.\n\n{error}")
            self.signals.finished.emit(
                self.generation, self.page, self.zoom, None, geometry, geometry_error, error
            )


class DetailRenderSignals(QObject):
    tile = Signal(int, object, object)
    failed = Signal(int, str)


class DetailRenderTask(QRunnable):
    def __init__(self, document, page, zoom, page_size, rectangles, generation, cancelled):
        super().__init__()
        self.document = document
        self.page = page
        self.zoom = zoom
        self.page_size = page_size
        self.rectangles = rectangles
        self.generation = generation
        self.cancelled = cancelled
        self.signals = DetailRenderSignals()

    def run(self) -> None:
        try:
            for rect, image in self.document.render_tiles(
                self.page, self.zoom, self.page_size, self.rectangles, self.cancelled
            ):
                if self.cancelled.is_set():
                    return
                self.signals.tile.emit(self.generation, rect, image)
        except Exception as error:
            if not self.cancelled.is_set():
                self.signals.failed.emit(self.generation, str(error))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowIcon(application_icon())
        self.database = LibraryDatabase()
        self._pdf_sync = PdfSyncController(self.database, self)
        self._pdf_sync.completed.connect(self._pdf_sync_completed)
        self._pdf_save_warnings = {}
        self.analytics = AnalyticsStore(self.database)
        self.note_store = NoteStore(self.database)
        try:
            idle = max(60, min(3600, int(self.analytics.setting("idle_seconds", "120"))))
        except ValueError:
            idle = 120
        self.reading_tracker = ReadingTracker(self.analytics, idle)
        self._tracking_timer = QTimer(self)
        self._tracking_timer.setInterval(5000)
        self._tracking_timer.timeout.connect(self._tracking_tick)
        self._tracking_timer.start()
        self._notes_workspace: NotesWorkspace | None = None
        self._split_notes: NotesWorkspace | None = None
        self._reader_splitter: QSplitter | None = None
        self._notes_normal_toggle: QToolButton | None = None
        self._notes_full_toggle: QToolButton | None = None
        self.current_page = "dashboard"
        self.category_filter: int | None = None
        self.active_reference: Reference | None = None
        self.active_document: PdfDocument | None = None
        self.active_page = 1
        self.page_total = 1
        self.zoom_percent = 100
        self._reader_image: AnnotationPageLabel | None = None
        self._reader_area: QScrollArea | None = None
        self._reader_title_bar: QWidget | None = None
        self._reader_toolbar: QFrame | None = None
        self._reader_fullscreen_button: QToolButton | None = None
        self._annotations_panel: QFrame | None = None
        self._annotations_list_layout: QVBoxLayout | None = None
        self._annotations_toggle: QToolButton | None = None
        self._study_panel: ReaderStudyPanel | None = None
        self._study_toggle: QToolButton | None = None
        self._fullscreen_study_toggle: QToolButton | None = None
        self._search_target: tuple[int, tuple] | None = None
        self._annotation_action_button: QToolButton | None = None
        self._annotation_tool_bar: QFrame | None = None
        self._annotation_tool_buttons: dict[str, QToolButton] = {}
        self._annotation_tool_group: QButtonGroup | None = None
        self._annotation_tool = "select"
        self._annotation_color = "yellow"
        self._fullscreen_zoom_label: QLabel | None = None
        self._undo_stack: list[dict[str, object]] = []
        self._redo_stack: list[dict[str, object]] = []
        self._selected_text = ""
        self._selected_rects: list[tuple[float, float, float, float]] = []
        self._pending_area_note = ""
        self._fullscreen_control: QWidget | None = None
        self._page_rotation_buttons: dict[str, QToolButton] = {}
        self._fullscreen_rotation_buttons: dict[str, QToolButton] = {}
        self._fullscreen_active = False
        self._fullscreen_was_maximized = False
        self._render_pool = QThreadPool(self)
        self._render_pool.setMaxThreadCount(1)
        self._page_render_cache = PageRenderCache()
        self._page_prefetch_queue = deque()
        self._page_prefetch_timer = QTimer(self)
        self._page_prefetch_timer.setSingleShot(True)
        self._page_prefetch_timer.timeout.connect(self._start_next_page_prefetch)
        self._render_generation = 0
        self._render_job_active = False
        self._active_render_task: PdfRenderTask | None = None
        self._render_request_pending = False
        self._page_direction = 1
        # Serialize MuPDF work with the page renderer.
        self._detail_pool = self._render_pool
        self._detail_generation = 0
        self._detail_cancel = Event()
        self._detail_timer = QTimer(self)
        self._detail_timer.setSingleShot(True)
        self._detail_timer.timeout.connect(self._render_visible_details)
        self._displayed_zoom = 0
        self._displayed_page = 0
        self._mode_anchor = None
        self._mode_transition = 0
        self._zoom_anchor: tuple[float, float, float, float] | None = None
        self._pinch_value: float | None = None
        self._pinch_position = None
        self._pinch_start_zoom: int | None = None
        self._pinch_start_displayed_zoom: int | None = None
        self._pinch_start_display_size: QSize | None = None
        self._pinch_previewed = False
        self._pinch_render_timer = QTimer(self)
        self._pinch_render_timer.setSingleShot(True)
        self._pinch_render_timer.timeout.connect(self._apply_pinch_zoom)
        self._pinch_end_timer = QTimer(self)
        self._pinch_end_timer.setSingleShot(True)
        self._pinch_end_timer.timeout.connect(self._end_pinch_zoom)

        self.setWindowTitle("Reference Hub")
        self.setMinimumSize(1080, 700)
        self.resize(1420, 900)
        self.setStyleSheet(APP_STYLE)
        self._build_shell()
        self._show_page()
        self._install_shortcuts()

    def _build_shell(self) -> None:
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(242)
        self._sidebar = sidebar
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 22, 18, 20)
        side.setSpacing(10)

        brand = QHBoxLayout()
        logo = QLabel("R")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setFixedSize(41, 41)
        logo.setStyleSheet(
            "background:#263a63;color:#b4c5ff;border:1px solid #405787;border-radius:12px;"
            "font-size:21px;font-weight:800;"
        )
        brand_copy = QVBoxLayout()
        name = QLabel("Reference Hub")
        name.setStyleSheet("font-size:15px;font-weight:750;color:#f0f4fb;")
        tagline = QLabel("ENGINEERING LIBRARY")
        tagline.setProperty("role", "eyebrow")
        tagline.setStyleSheet("font-size:9px; letter-spacing:1.1px;")
        brand_copy.addWidget(name)
        brand_copy.addWidget(tagline)
        brand.addWidget(logo)
        brand.addSpacing(10)
        brand.addLayout(brand_copy)
        side.addLayout(brand)
        side.addSpacing(28)

        nav_caption = QLabel("WORKSPACE")
        nav_caption.setProperty("role", "eyebrow")
        nav_caption.setContentsMargins(12, 0, 0, 2)
        side.addWidget(nav_caption)
        self.nav_buttons: dict[str, QPushButton] = {}
        nav_items = [
            ("dashboard", "Dashboard", "dashboard"),
            ("library", "My Library", "library"),
            ("categories", "Subjects", "categories"),
            ("analytics", "Reading Analytics", "analytics"),
            ("notes", "Personal Notes", "edit"),
        ]
        for key, label, icon_name in nav_items:
            button = QPushButton(label)
            button.setObjectName("navButton")
            button.setIcon(svg_icon(icon_name, "#aebbd0"))
            button.setIconSize(QSize(19, 19))
            button.setCheckable(True)
            button.setAutoExclusive(False)
            button.clicked.connect(lambda checked=False, page=key: self._navigate(page))
            self.nav_buttons[key] = button
            side.addWidget(button)

        side.addStretch(1)
        info = QFrame()
        info.setObjectName("sidebarInfo")
        info.setStyleSheet(
            "QFrame#sidebarInfo { background:#121c2a; border:1px solid #25344a; border-radius:12px; }"
            "QLabel { background:transparent; border:0; }"
        )
        info_layout = QVBoxLayout(info)
        info_layout.setContentsMargins(13, 13, 13, 13)
        info_layout.setSpacing(5)
        local = QLabel("YOUR LIBRARY, ON THIS DEVICE")
        local.setProperty("role", "eyebrow")
        local.setStyleSheet("font-size:9px; letter-spacing:1px;")
        note = QLabel("Your PDFs stay in their folders. Your reading progress is saved automatically.")
        note.setProperty("role", "small")
        note.setWordWrap(True)
        info_layout.addWidget(local)
        info_layout.addWidget(note)
        side.addWidget(info)

        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("topbar")
        self._topbar = topbar
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(30, 15, 30, 15)
        top_layout.setSpacing(12)
        self.header_title = QLabel("Dashboard")
        self.header_title.setStyleSheet("font-size:18px;font-weight:700;color:#edf2fa;")
        top_layout.addWidget(self.header_title)
        top_layout.addStretch(1)
        search_wrap = QWidget()
        search_layout = QHBoxLayout(search_wrap)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_layout.setSpacing(7)
        search_icon = QLabel()
        search_icon.setPixmap(svg_icon("search", "#8290a5", 17).pixmap(17, 17))
        search_layout.addWidget(search_icon)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search your references…")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setFixedWidth(300)
        self.search_input.textChanged.connect(self._search_changed)
        search_layout.addWidget(self.search_input)
        self.search_wrap = search_wrap
        top_layout.addWidget(search_wrap)
        self.add_button = QPushButton("  Add reference")
        self.add_button.setObjectName("primaryButton")
        self.add_button.setIcon(svg_icon("plus", "#17213a"))
        self.add_button.clicked.connect(self._add_reference)
        top_layout.addWidget(self.add_button)

        self.content_stack = QStackedWidget()
        main_layout.addWidget(topbar)
        main_layout.addWidget(self.content_stack, 1)
        root.addWidget(sidebar)
        root.addWidget(main, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage("Ready when you are")

    def _install_shortcuts(self) -> None:
        shortcut_add = QShortcut(QKeySequence.StandardKey.Open, self)
        shortcut_add.activated.connect(self._add_reference)
        shortcut_search = QShortcut(QKeySequence.StandardKey.Find, self)
        shortcut_search.activated.connect(self._focus_search)
        self._reader_shortcuts: list[QShortcut] = []

        def register(sequence: str | QKeySequence, callback) -> QShortcut:
            key_sequence = sequence if isinstance(sequence, QKeySequence) else QKeySequence(sequence)
            shortcut = QShortcut(key_sequence, self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(lambda action=callback: self._run_reader_shortcut(action))
            self._reader_shortcuts.append(shortcut)
            return shortcut

        self._shortcut_page_right = register("Right", lambda: self._move_page(1))
        self._shortcut_page_right.setWhatsThis("Next PDF page")
        self._shortcut_page_down = register(QKeySequence(Qt.Key.Key_PageDown), lambda: self._move_page(1))
        self._shortcut_page_up = register(QKeySequence(Qt.Key.Key_PageUp), lambda: self._move_page(-1))
        self._shortcut_page_left = register("Left", lambda: self._move_page(-1))
        self._shortcut_zoom_in = register(
            QKeySequence(Qt.KeyboardModifier.ControlModifier | Qt.Key.Key_Plus),
            lambda: self._set_zoom(self.zoom_percent + 10),
        )
        self._shortcut_zoom_out = register(
            QKeySequence(Qt.KeyboardModifier.ControlModifier | Qt.Key.Key_Minus),
            lambda: self._set_zoom(self.zoom_percent - 10),
        )
        self._shortcut_zoom_reset = register(
            QKeySequence(Qt.KeyboardModifier.ControlModifier | Qt.Key.Key_0),
            lambda: self._set_zoom(100),
        )
        self._shortcut_fullscreen = register("F11", self._toggle_fullscreen)
        self._shortcut_escape = register("Escape", self._exit_fullscreen)
        self._shortcut_undo = register("Ctrl+Z", self._undo_annotation)
        self._shortcut_redo = register("Ctrl+Shift+Z", self._redo_annotation)
        self._shortcut_redo_y = register("Ctrl+Y", self._redo_annotation)
        application = QApplication.instance()
        if application:
            application.installEventFilter(self)
        self._update_reader_shortcuts()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt override
        if hasattr(self, "reading_tracker"):
            kind = event.type()
            if watched is self and kind in {QEvent.Type.WindowDeactivate, QEvent.Type.WindowStateChange}:
                QTimer.singleShot(0, self._tracking_tick)
            elif kind in {QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.Wheel,
                          QEvent.Type.KeyPress, QEvent.Type.TouchBegin}:
                if isinstance(watched, QWidget) and watched.window() is self:
                    self._tracking_interact()
        if event.type() in {QEvent.Type.FocusIn, QEvent.Type.FocusOut}:
            self._update_reader_shortcuts()
            QTimer.singleShot(0, self._update_reader_shortcuts)
        return super().eventFilter(watched, event)

    def _tracking_active(self) -> bool:
        return (self.current_page == "reader" and self.active_reference is not None
                and self.active_document is not None and self.isActiveWindow()
                and not self.isMinimized() and QApplication.activeModalWidget() is None)

    def _tracking_interact(self) -> None:
        pixmap = self._reader_image.pixmap() if self._reader_image else None
        if self._tracking_active() and pixmap and not pixmap.isNull():
            try:
                self.reading_tracker.interact(self.active_reference.id, self.active_page)
            except Exception as error:
                self.statusBar().showMessage(f"Reading activity couldn't be saved: {error}", 5000)

    def _tracking_tick(self) -> None:
        try:
            if self._tracking_active():
                self.reading_tracker.advance()
            else:
                self.reading_tracker.pause()
        except Exception as error:
            self.statusBar().showMessage(f"Reading activity couldn't be saved: {error}", 5000)

    def _focus_is_text_input(self) -> bool:
        focus = QApplication.focusWidget()
        return bool(
            focus
            and isinstance(focus, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox))
        )

    def _update_reader_shortcuts(self) -> None:
        enabled = not self._focus_is_text_input()
        for shortcut in getattr(self, "_reader_shortcuts", []):
            shortcut.setEnabled(enabled)
        if isinstance(QApplication.focusWidget(), (QTreeWidget, QListWidget)):
            for name in ("_shortcut_page_right", "_shortcut_page_left", "_shortcut_page_down", "_shortcut_page_up"):
                shortcut = getattr(self, name, None)
                if shortcut:
                    shortcut.setEnabled(False)

    def _run_reader_shortcut(self, callback) -> None:
        if self._focus_is_text_input():
            return
        callback()

    def _focus_search(self) -> None:
        if self.current_page == "reader":
            if self._study_panel and self._study_toggle:
                self._study_toggle.setChecked(True)
                self._study_panel.tabs.setCurrentIndex(2)
                self._study_panel.query.setFocus()
                self._study_panel.query.selectAll()
            return
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _search_changed(self, value: str) -> None:
        if self.current_page == "reader":
            return
        if value.strip():
            self._navigate("library")
        elif self.current_page == "library":
            self._show_page()

    def _flush_notes(self) -> bool:
        for workspace in (self._notes_workspace, self._split_notes):
            if workspace and not workspace.flush():
                self.statusBar().showMessage("Notes couldn't be saved. Keep the workspace open and try again.", 8000)
                return False
        return True

    def _open_note_pdf(self, reference_id: int, page: int, note_id: str) -> None:
        if not self._flush_notes():
            return
        if self.current_page != "reader" or not self.active_reference or self.active_reference.id != reference_id:
            self._open_reference(reference_id)
        if self.current_page == "reader" and self.active_reference and self.active_reference.id == reference_id:
            if page and page != self.active_page:
                self._set_page(page)
            self._toggle_notes(True)
            if self._split_notes:
                self._split_notes.select_note(note_id)

    def _navigate(self, page: str, category_id: int | None = None) -> None:
        if not self._flush_notes():
            return
        if page != "reader" and self._fullscreen_active:
            self._exit_fullscreen()
        if self.current_page == "reader" and page != "reader":
            if not self._flush_pdf_annotations():
                return
            self._release_document()
            self.active_reference = None
        self._notes_workspace = None
        self.current_page = page
        self.category_filter = category_id if page == "library" else None
        self._show_page()

    def _show_page(self) -> None:
        titles = {
            "dashboard": "Dashboard",
            "library": "My Library",
            "categories": "Subjects",
            "reader": "Reading",
            "analytics": "Reading Analytics",
            "notes": "Personal Notes",
        }
        self.header_title.setText(titles.get(self.current_page, "Reference Hub"))
        self.search_wrap.setVisible(self.current_page != "reader")
        self.add_button.setVisible(self.current_page != "reader")
        for key, button in self.nav_buttons.items():
            button.setChecked(key == self.current_page)

        if self.current_page == "dashboard":
            widget = self._build_dashboard()
        elif self.current_page == "library":
            widget = self._build_library()
        elif self.current_page == "categories":
            widget = self._build_categories()
        elif self.current_page == "analytics":
            page = AnalyticsPage(self.analytics)
            page.idleChanged.connect(lambda seconds: setattr(self.reading_tracker, "idle_seconds", seconds))
            widget = self._scroll_page(page)
        elif self.current_page == "notes":
            self._notes_workspace = NotesWorkspace(self.note_store)
            self._notes_workspace.navigateToPdf.connect(self._open_note_pdf)
            widget = self._notes_workspace
        else:
            widget = self._build_reader()
        previous = self.content_stack.currentWidget()
        self.content_stack.addWidget(widget)
        self.content_stack.setCurrentWidget(widget)
        if previous:
            self.content_stack.removeWidget(previous)
            previous.deleteLater()

    def _scroll_page(self, content: QWidget) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        return scroll

    def _page_content(self, top: int = 30) -> tuple[QWidget, QVBoxLayout]:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(34, top, 34, 32)
        layout.setSpacing(22)
        return content, layout

    @staticmethod
    def _role_label(text: str, role: str, parent: QWidget | None = None) -> QLabel:
        label = QLabel(text, parent)
        label.setProperty("role", role)
        return label

    def _build_dashboard(self) -> QWidget:
        content, layout = self._page_content(28)
        refs = self.database.list_references()
        categories = self.database.categories()
        recent = self.database.recent_references(5)

        hero = QHBoxLayout()
        hero_text = QVBoxLayout()
        eyebrow = self._role_label("YOUR ENGINEERING DESK", "eyebrow")
        title = self._role_label("A clear place to pick up where you left off.", "title")
        title.setWordWrap(True)
        title.setMaximumWidth(700)
        subtitle = QLabel("Keep your technical references organized, close at hand, and ready to read.")
        subtitle.setProperty("role", "muted")
        hero_text.setSpacing(8)
        hero_text.addWidget(eyebrow)
        hero_text.addWidget(title)
        hero_text.addWidget(subtitle)
        hero.addLayout(hero_text, 1)
        hero_action = QPushButton("  Add a PDF")
        hero_action.setObjectName("primaryButton")
        hero_action.setIcon(svg_icon("plus", "#17213a"))
        hero_action.clicked.connect(self._add_reference)
        hero.addWidget(hero_action, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(hero)

        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        metrics.addWidget(self._metric_card("References", str(len(refs)), "In your library", COLORS["blue"]))
        metrics.addWidget(
            self._metric_card("Subjects", str(len(categories)), "Ready to organize", COLORS["teal"])
        )
        metrics.addWidget(
            self._metric_card("Recently opened", str(len(recent)), "Quick access", COLORS["violet"])
        )
        layout.addLayout(metrics)

        section = QHBoxLayout()
        section.addWidget(self._role_label("Your subjects", "section"))
        section.addStretch(1)
        view_all = QPushButton("View all subjects  ›")
        view_all.setObjectName("quietButton")
        view_all.clicked.connect(lambda: self._navigate("categories"))
        section.addWidget(view_all)
        layout.addLayout(section)

        # A grid layout gives consistent cards at everyday window sizes.
        subjects_grid = QGridLayout()
        subjects_grid.setHorizontalSpacing(12)
        subjects_grid.setVerticalSpacing(12)
        for index, category in enumerate(categories):
            card = self._subject_card(category, compact=False)
            card.clicked.connect(lambda cid=category["id"]: self._navigate("library", cid))
            subjects_grid.addWidget(card, index // 3, index % 3)
        subjects_host = QWidget()
        subjects_host.setLayout(subjects_grid)
        layout.addWidget(subjects_host)

        recent_heading = QHBoxLayout()
        recent_heading.addWidget(self._role_label("Recently opened", "section"))
        recent_heading.addStretch(1)
        if refs:
            all_refs = QPushButton("Go to library  ›")
            all_refs.setObjectName("quietButton")
            all_refs.clicked.connect(lambda: self._navigate("library"))
            recent_heading.addWidget(all_refs)
        layout.addLayout(recent_heading)

        if recent:
            recent_list = QVBoxLayout()
            recent_list.setSpacing(8)
            for reference in recent:
                recent_list.addWidget(self._reference_row(reference, recent=True))
            layout.addLayout(recent_list)
        elif refs:
            layout.addWidget(self._empty_panel(
                "No recent reading yet",
                "Open a reference and it will appear here for quick access.",
            ))
        else:
            layout.addWidget(self._empty_panel(
                "Your library is ready for its first PDF",
                "Add an engineering reference from any folder. The original file stays exactly where it is.",
                action="Add your first reference",
            ))
        layout.addStretch(1)
        return self._scroll_page(content)

    def _metric_card(self, label: str, value: str, hint: str, accent: str) -> QFrame:
        card = QFrame()
        card.setObjectName("metricCard")
        card.setStyleSheet(
            "QFrame#metricCard { background:#131d2b; border:1px solid #26344a; border-radius:12px; }"
            "QLabel#metricLabel, QLabel#metricValue, QLabel#metricHint { background:transparent; border:0; }"
            "QLabel#metricLabel { color:#b9c6d9; font-size:13px; font-weight:600; }"
            "QLabel#metricValue { color:#f1f5fb; font-size:30px; font-weight:750; }"
            "QLabel#metricHint { color:#8f9caf; font-size:11px; }"
        )
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 15, 18, 15)
        box.setSpacing(4)
        heading = QLabel(label)
        heading.setObjectName("metricLabel")
        heading.setStyleSheet(f"color:{accent}; background:transparent; border:0;")
        box.addWidget(heading)
        number = QLabel(value)
        number.setObjectName("metricValue")
        box.addWidget(number)
        hint_label = QLabel(hint)
        hint_label.setObjectName("metricHint")
        box.addWidget(hint_label)
        return card

    def _subject_card(self, category: dict, compact: bool = True) -> ClickableCard:
        card = ClickableCard()
        card.setMinimumHeight(112 if compact else 129)
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(8)
        top = QHBoxLayout()
        tone = list(COLORS.values())[int(category["id"]) % len(COLORS)]
        dot = QLabel("●")
        dot.setStyleSheet(f"color:{tone};font-size:15px;")
        top.addWidget(dot)
        top.addStretch(1)
        count = QLabel(f"{category['reference_count']} refs")
        count.setProperty("role", "small")
        top.addWidget(count)
        box.addLayout(top)
        name = QLabel(category["name"])
        name.setStyleSheet("font-size:16px;font-weight:700;color:#ecf2fb;")
        box.addWidget(name)
        bottom = QHBoxLayout()
        sub = QLabel("Browse subject")
        sub.setProperty("role", "small")
        bottom.addWidget(sub)
        bottom.addStretch(1)
        arrow = QLabel("›")
        arrow.setStyleSheet(f"font-size:19px;color:{tone};font-weight:700;")
        bottom.addWidget(arrow)
        box.addLayout(bottom)
        for child in (dot, count, name, sub, arrow):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        return card

    def _empty_panel(self, title: str, detail: str, action: str | None = None) -> QFrame:
        panel = QFrame()
        panel.setStyleSheet(
            "QFrame { background:#111a27; border:1px dashed #34425a; border-radius:14px; }"
        )
        box = QVBoxLayout(panel)
        box.setContentsMargins(22, 20, 22, 20)
        box.setSpacing(8)
        heading = QLabel(title)
        heading.setStyleSheet("font-size:15px;font-weight:700;color:#eaf0f9;")
        detail_label = QLabel(detail)
        detail_label.setProperty("role", "muted")
        detail_label.setWordWrap(True)
        box.addWidget(heading)
        box.addWidget(detail_label)
        if action:
            button = QPushButton(action)
            button.setObjectName("primaryButton")
            button.setFixedWidth(205)
            button.clicked.connect(self._add_reference)
            box.addSpacing(3)
            box.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        return panel

    def _build_library(self) -> QWidget:
        content, layout = self._page_content(28)
        categories = {item["id"]: item["name"] for item in self.database.categories()}
        query = self.search_input.text().strip()
        refs = self.database.list_references(query, self.category_filter)
        category_name = categories.get(self.category_filter) if self.category_filter else None
        heading = QHBoxLayout()
        copy = QVBoxLayout()
        title = self._role_label(category_name or "All references", "title")
        subtitle = QLabel(
            f"{len(refs)} reference{'s' if len(refs) != 1 else ''}"
            + (f" in {category_name}" if category_name else " in your library")
        )
        subtitle.setProperty("role", "muted")
        copy.setSpacing(5)
        copy.addWidget(title)
        copy.addWidget(subtitle)
        heading.addLayout(copy)
        heading.addStretch(1)
        if category_name:
            clear = QPushButton("Show all references")
            clear.clicked.connect(lambda: self._navigate("library"))
            heading.addWidget(clear, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(heading)

        categories_bar = QHBoxLayout()
        categories_bar.setSpacing(7)
        all_chip = QPushButton("All subjects")
        all_chip.setCheckable(True)
        all_chip.setChecked(self.category_filter is None)
        all_chip.clicked.connect(lambda: self._navigate("library"))
        categories_bar.addWidget(all_chip)
        for category in self.database.categories():
            chip = QPushButton(category["name"])
            chip.setCheckable(True)
            chip.setChecked(self.category_filter == category["id"])
            chip.clicked.connect(lambda checked=False, cid=category["id"]: self._navigate("library", cid))
            categories_bar.addWidget(chip)
        categories_bar.addStretch(1)
        layout.addLayout(categories_bar)

        if refs:
            list_layout = QVBoxLayout()
            list_layout.setSpacing(8)
            for reference in refs:
                list_layout.addWidget(self._reference_row(reference))
            layout.addLayout(list_layout)
        elif query:
            layout.addWidget(self._empty_panel(
                "No matching references",
                f'No titles contain “{query}”. Try a different search or add a new reference.',
            ))
        elif self.category_filter is not None:
            layout.addWidget(self._empty_panel(
                "No references in this subject yet",
                "Add a PDF and assign it to this subject to start building this collection.",
                action="Add a reference",
            ))
        else:
            layout.addWidget(self._empty_panel(
                "Your library is empty",
                "Add a PDF from your computer. Reference Hub keeps it in its existing folder.",
                action="Add your first reference",
            ))
        layout.addStretch(1)
        return self._scroll_page(content)

    def _reference_row(self, reference: Reference, recent: bool = False) -> QFrame:
        row = QFrame()
        if recent:
            row.setObjectName("recentReferenceRow")
            row.setStyleSheet(
                "QFrame#recentReferenceRow { background:#121b28; border:0; border-bottom:1px solid #253248; }"
                "QLabel { background:transparent; border:0; }"
                "QPushButton#recentOpenButton, QToolButton#recentMenuButton { background:transparent; "
                "border:1px solid transparent; color:#b6c5e3; border-radius:7px; padding:7px 10px; }"
                "QPushButton#recentOpenButton:hover, QToolButton#recentMenuButton:hover { background:#202d41; }"
                "QPushButton#recentOpenButton:focus, QToolButton#recentMenuButton:focus { border-color:#879ff4; }"
            )
        else:
            row.setObjectName("referenceRow")
            row.setStyleSheet(
                "QFrame#referenceRow { background:#121b28; border:1px solid #253248; border-radius:11px; }"
                "QFrame#referenceRow:hover { border-color:#3a4b67; background:#151f2e; }"
            )
        row_layout = QHBoxLayout(row)
        if recent:
            row_layout.setContentsMargins(16, 13, 12, 13)
        else:
            row_layout.setContentsMargins(14, 11, 12, 11)
        row_layout.setSpacing(14 if recent else 12)
        pdf_mark = QLabel("PDF")
        pdf_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pdf_mark.setFixedSize(36, 39)
        pdf_mark.setStyleSheet(
            "background:#302333;color:#f2a2aa;border:0;border-radius:8px;font-size:10px;font-weight:800;"
            if recent else
            "background:#352334;color:#f2a2aa;border:1px solid #573947;border-radius:8px;"
            "font-size:10px;font-weight:800;"
        )
        row_layout.addWidget(pdf_mark)
        details = QVBoxLayout()
        details.setSpacing(4)
        title = QLabel(reference.title)
        title.setStyleSheet("font-size:16px;font-weight:680;color:#eaf0f9;background:transparent;border:0;"
                            if recent else "font-size:14px;font-weight:680;color:#eaf0f9;")
        title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title.setWordWrap(True)
        meta_text = (f"{reference.category_name}  ·  Last read on page {reference.last_page}" if recent
                     else f"{reference.category_name}   ·   Page {reference.last_page}")
        if not reference.path.is_file():
            meta_text = f"{reference.category_name}   ·   File unavailable"
        meta = QLabel(meta_text)
        meta.setProperty("role", "small")
        details.addWidget(title)
        details.addWidget(meta)
        row_layout.addLayout(details, 1)
        if not recent:
            path_label = QLabel(reference.path.name)
            path_label.setProperty("role", "small")
            path_label.setMaximumWidth(200)
            path_label.setToolTip(reference.file_path)
            path_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row_layout.addWidget(path_label)
        open_button = QPushButton("Open")
        open_button.setIcon(svg_icon("open", "#b6c5e3", 16))
        open_button.setObjectName("recentOpenButton" if recent else "quietButton")
        open_button.clicked.connect(lambda checked=False, rid=reference.id: self._open_reference(rid))
        row_layout.addWidget(open_button)
        menu_button = QToolButton()
        menu_button.setText("···")
        menu_button.setToolTip("More actions")
        menu_button.setObjectName("recentMenuButton" if recent else "quietButton")
        menu = QMenu(menu_button)
        edit = menu.addAction(svg_icon("edit", "#aebbd0", 16), "Edit details")
        remove = menu.addAction(svg_icon("trash", "#e49ba4", 16), "Remove from library")
        edit.triggered.connect(lambda checked=False, rid=reference.id: self._edit_reference(rid))
        remove.triggered.connect(lambda checked=False, rid=reference.id: self._remove_reference(rid))
        menu_button.setMenu(menu)
        menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        row_layout.addWidget(menu_button)
        row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return row

    def _build_categories(self) -> QWidget:
        content, layout = self._page_content(28)
        heading = QHBoxLayout()
        copy = QVBoxLayout()
        title = self._role_label("Subjects", "title")
        subtitle = QLabel("Organize your references by field of study.")
        subtitle.setProperty("role", "muted")
        copy.setSpacing(5)
        copy.addWidget(title)
        copy.addWidget(subtitle)
        heading.addLayout(copy)
        heading.addStretch(1)
        add = QPushButton("  New subject")
        add.setIcon(svg_icon("plus", "#aebbd0"))
        add.clicked.connect(self._add_category)
        heading.addWidget(add, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(heading)

        categories = self.database.categories()
        if not categories:
            layout.addWidget(self._empty_panel(
                "No subjects yet", "Create a subject to organize your references.", action="Create a subject"
            ))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for index, category in enumerate(categories):
            card = self._subject_card(category, compact=False)
            # Put a small management menu in the top-right of each card.
            name = category["name"]
            category_id = category["id"]
            card.clicked.connect(lambda cid=category_id: self._navigate("library", cid))
            menu_button = QToolButton(card)
            menu_button.setText("···")
            menu_button.setObjectName("quietButton")
            menu = QMenu(menu_button)
            rename = menu.addAction("Rename subject")
            remove = menu.addAction("Delete empty subject")
            rename.triggered.connect(lambda checked=False, cid=category_id, n=name: self._rename_category(cid, n))
            remove.triggered.connect(lambda checked=False, cid=category_id: self._remove_category(cid))
            menu_button.setMenu(menu)
            menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            top_row = card.layout().itemAt(0).layout()
            top_row.addWidget(menu_button)
            grid.addWidget(card, index // 3, index % 3)
        host = QWidget()
        host.setLayout(grid)
        layout.addWidget(host)
        layout.addStretch(1)
        return self._scroll_page(content)

    def _build_reader(self) -> QWidget:
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(14)
        if not self.active_reference or not self.active_document:
            layout.addWidget(self._empty_panel(
                "No reference is open", "Choose a reference from your library to start reading."
            ))
            layout.addStretch(1)
            return wrapper

        reference = self.active_reference
        self._reader_title_bar = QWidget()
        title_row = QHBoxLayout(self._reader_title_bar)
        title_row.setContentsMargins(0, 0, 0, 0)
        title_copy = QVBoxLayout()
        title = QLabel(reference.title)
        title.setStyleSheet("font-size:17px;font-weight:700;color:#edf2fa;")
        title.setWordWrap(True)
        metadata = QLabel(f"{reference.category_name}  ·  {reference.path.name}")
        metadata.setProperty("role", "small")
        metadata.setToolTip(reference.file_path)
        title_copy.addWidget(title)
        title_copy.addWidget(metadata)
        title_row.addLayout(title_copy, 1)
        self._notes_normal_toggle = QToolButton()
        self._notes_normal_toggle.setText("Notes")
        self._notes_normal_toggle.setToolTip("Open the resizable personal notes workspace")
        self._notes_normal_toggle.setCheckable(True)
        self._notes_normal_toggle.toggled.connect(self._toggle_notes)
        title_row.addWidget(self._notes_normal_toggle)
        close = QPushButton("Back to library")
        close.setObjectName("quietButton")
        close.setIcon(svg_icon("back", "#acb8cc", 16))
        close.clicked.connect(self._close_reader)
        title_row.addWidget(close, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._reader_title_bar)

        toolbar = QFrame()
        self._reader_toolbar = toolbar
        toolbar.setStyleSheet(
            "QFrame { background:#121b28; border:1px solid #26344a; border-radius:11px; }"
        )
        tools = QHBoxLayout(toolbar)
        tools.setContentsMargins(10, 8, 10, 8)
        tools.setSpacing(8)
        previous = QToolButton()
        previous.setIcon(svg_icon("back", "#d5deed"))
        previous.setToolTip("Previous page (Left Arrow / Page Up)")
        previous.clicked.connect(lambda: self._move_page(-1))
        next_page = QToolButton()
        next_page.setIcon(svg_icon("next", "#d5deed"))
        next_page.setToolTip("Next page (Right Arrow / Page Down)")
        next_page.clicked.connect(lambda: self._move_page(1))
        tools.addWidget(previous)
        tools.addWidget(next_page)
        tools.addSpacing(4)
        page_label = QLabel("Page")
        page_label.setProperty("role", "muted")
        tools.addWidget(page_label)
        self.page_input = QSpinBox()
        self.page_input.setMinimum(1)
        self.page_input.setMaximum(max(1, self.page_total))
        self.page_input.setValue(self.active_page)
        self.page_input.setFixedWidth(82)
        self.page_input.setToolTip("Enter a page number")
        self.page_input.editingFinished.connect(self._jump_to_page)
        tools.addWidget(self.page_input)
        total = QLabel(f"of {self.page_total:,}")
        total.setProperty("role", "muted")
        tools.addWidget(total)
        rotate_left = QToolButton()
        rotate_left.setIcon(svg_icon("rotate_left", "#d5deed"))
        rotate_left.setToolTip("Rotate current page 90° counterclockwise")
        rotate_left.clicked.connect(lambda: self._rotate_current_page(-90))
        tools.addWidget(rotate_left)
        rotate_right = QToolButton()
        rotate_right.setIcon(svg_icon("rotate_right", "#d5deed"))
        rotate_right.setToolTip("Rotate current page 90° clockwise")
        rotate_right.clicked.connect(lambda: self._rotate_current_page(90))
        tools.addWidget(rotate_right)
        self._page_rotation_buttons = {"left": rotate_left, "right": rotate_right}
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setStyleSheet("color:#2b394e;max-height:20px;")
        tools.addWidget(divider)
        zoom_out = QToolButton()
        zoom_out.setText("−")
        zoom_out.setAccessibleName("Zoom out")
        zoom_out.setToolTip("Zoom out (Ctrl+Minus)")
        zoom_out.clicked.connect(lambda: self._set_zoom(self.zoom_percent - READER_ZOOM_STEP))
        tools.addWidget(zoom_out)
        self.zoom_combo = QComboBox()
        self.zoom_combo.addItems([f"{value}%" for value in READER_ZOOM_PRESETS])
        self.zoom_combo.setFixedWidth(98)
        self.zoom_combo.setAccessibleName("Zoom percentage")
        self._sync_zoom_combo()
        self.zoom_combo.currentTextChanged.connect(self._zoom_selected)
        tools.addWidget(self.zoom_combo)
        zoom_in = QToolButton()
        zoom_in.setText("+")
        zoom_in.setAccessibleName("Zoom in")
        zoom_in.setToolTip("Zoom in (Ctrl+Plus)")
        zoom_in.clicked.connect(lambda: self._set_zoom(self.zoom_percent + READER_ZOOM_STEP))
        tools.addWidget(zoom_in)
        reset_zoom = QToolButton()
        reset_zoom.setText("Reset")
        reset_zoom.setToolTip("Reset zoom to 100% (Ctrl+0)")
        reset_zoom.clicked.connect(lambda: self._set_zoom(100))
        tools.addWidget(reset_zoom)
        annotate = QToolButton()
        annotate.setText("Annotate")
        annotate.setToolTip("Highlight, underline, or add notes to this page")
        annotate.setMenu(self._build_annotation_menu(annotate))
        annotate.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._annotation_action_button = annotate
        tools.addWidget(annotate)
        self._study_toggle = QToolButton()
        self._study_toggle.setText("Study")
        self._study_toggle.setToolTip("Contents, bookmarks and PDF search (Ctrl+F)")
        self._study_toggle.setCheckable(True)
        self._study_toggle.toggled.connect(self._toggle_study_panel)
        tools.addWidget(self._study_toggle)
        annotations_toggle = QToolButton()
        annotations_toggle.setText("Annotations")
        annotations_toggle.setToolTip("Review annotations for this reference")
        annotations_toggle.setCheckable(True)
        annotations_toggle.toggled.connect(self._toggle_annotations_panel)
        self._annotations_toggle = annotations_toggle
        tools.addWidget(annotations_toggle)
        tools.addStretch(1)
        self.progress_label = QLabel(f"Page {self.active_page} saved")
        self.progress_label.setProperty("role", "small")
        tools.addWidget(self.progress_label)
        fullscreen_button = QToolButton()
        fullscreen_button.setText("Full screen")
        fullscreen_button.setIcon(svg_icon("fullscreen", "#d5deed", 17))
        fullscreen_button.setToolTip("Toggle full screen (F11; Esc to exit)")
        fullscreen_button.clicked.connect(self._enter_fullscreen)
        self._reader_fullscreen_button = fullscreen_button
        tools.addWidget(fullscreen_button)
        layout.addWidget(toolbar)

        viewer_shell = QFrame()
        viewer_shell.setStyleSheet(
            "QFrame { background:#090d14; border:1px solid #202c3d; border-radius:12px; }"
        )
        viewer_layout = QVBoxLayout(viewer_shell)
        viewer_layout.setContentsMargins(8, 8, 8, 8)
        self._fullscreen_control = QWidget()
        fullscreen_layout = QHBoxLayout(self._fullscreen_control)
        fullscreen_layout.setContentsMargins(6, 3, 6, 3)
        fullscreen_layout.setSpacing(6)
        zoom_out_full = QToolButton()
        zoom_out_full.setText("−")
        zoom_out_full.setToolTip("Zoom out (Ctrl+Minus)")
        zoom_out_full.clicked.connect(lambda: self._set_zoom(self.zoom_percent - READER_ZOOM_STEP))
        fullscreen_layout.addWidget(zoom_out_full)
        self._fullscreen_zoom_label = QLabel(f"{self.zoom_percent}%")
        self._fullscreen_zoom_label.setProperty("role", "small")
        fullscreen_layout.addWidget(self._fullscreen_zoom_label)
        zoom_in_full = QToolButton()
        zoom_in_full.setText("+")
        zoom_in_full.setToolTip("Zoom in (Ctrl+Plus)")
        zoom_in_full.clicked.connect(lambda: self._set_zoom(self.zoom_percent + READER_ZOOM_STEP))
        fullscreen_layout.addWidget(zoom_in_full)
        reset_full = QToolButton()
        reset_full.setText("Reset")
        reset_full.setToolTip("Reset zoom to 100% (Ctrl+0)")
        reset_full.clicked.connect(lambda: self._set_zoom(100))
        fullscreen_layout.addWidget(reset_full)
        self._fullscreen_study_toggle = QToolButton()
        self._fullscreen_study_toggle.setText("Study")
        self._fullscreen_study_toggle.setToolTip("Contents, bookmarks and PDF search")
        self._fullscreen_study_toggle.setCheckable(True)
        self._fullscreen_study_toggle.toggled.connect(self._toggle_study_panel)
        fullscreen_layout.addWidget(self._fullscreen_study_toggle)
        self._notes_full_toggle = QToolButton()
        self._notes_full_toggle.setText("Notes")
        self._notes_full_toggle.setCheckable(True)
        self._notes_full_toggle.setToolTip("Open the resizable personal notes workspace")
        self._notes_full_toggle.toggled.connect(self._toggle_notes)
        fullscreen_layout.addWidget(self._notes_full_toggle)
        fullscreen_layout.addStretch(1)
        rotate_left_full = QToolButton()
        rotate_left_full.setIcon(svg_icon("rotate_left", "#d5deed", 17))
        rotate_left_full.setToolTip("Rotate current page 90° counterclockwise")
        rotate_left_full.clicked.connect(lambda: self._rotate_current_page(-90))
        fullscreen_layout.addWidget(rotate_left_full)
        rotate_right_full = QToolButton()
        rotate_right_full.setIcon(svg_icon("rotate_right", "#d5deed", 17))
        rotate_right_full.setToolTip("Rotate current page 90° clockwise")
        rotate_right_full.clicked.connect(lambda: self._rotate_current_page(90))
        fullscreen_layout.addWidget(rotate_right_full)
        self._fullscreen_rotation_buttons = {"left": rotate_left_full, "right": rotate_right_full}
        exit_fullscreen = QPushButton("Exit Full Screen  ·  Esc")
        exit_fullscreen.setObjectName("quietButton")
        exit_fullscreen.clicked.connect(self._exit_fullscreen)
        fullscreen_layout.addWidget(exit_fullscreen)
        self._fullscreen_control.hide()
        viewer_layout.addWidget(self._fullscreen_control)
        reader_content = QWidget()
        reader_content_layout = QHBoxLayout(reader_content)
        reader_content_layout.setContentsMargins(0, 0, 0, 0)
        reader_content_layout.setSpacing(8)
        self._reader_area = ReaderScrollArea()
        self._reader_area.zoomRequested.connect(
            lambda delta, point: self._set_zoom(self.zoom_percent + delta, point)
        )
        self._reader_area.pinchRequested.connect(self._queue_pinch_zoom)
        self._reader_area.viewChanged.connect(self._schedule_detail_render)
        self._reader_area.horizontalScrollBar().valueChanged.connect(self._schedule_detail_render)
        self._reader_area.verticalScrollBar().valueChanged.connect(self._schedule_detail_render)
        self._reader_area.setWidgetResizable(False)
        self._reader_area.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._reader_area.setFrameShape(QFrame.Shape.NoFrame)
        page_host = QWidget()
        page_layout = QVBoxLayout(page_host)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._reader_image = AnnotationPageLabel()
        self._reader_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._reader_image.setStyleSheet("background:#ffffff;border:0;")
        self._reader_image.textSelected.connect(self._on_text_selected)
        self._reader_image.textSelectionCleared.connect(self._on_text_selection_cleared)
        self._reader_image.textSelectionUnavailable.connect(
            lambda: self.statusBar().showMessage(
                "This page has no selectable text layer. Scanned pages need OCR before text highlighting is available.",
                8000,
            )
        )
        self._reader_image.areaSelected.connect(self._on_area_selected)
        self._reader_image.noteActivated.connect(self._show_annotation_note)
        self._reader_image.penStrokeFinished.connect(self._save_pen_stroke)
        self._reader_image.pinPlaced.connect(self._pin_placed)
        self._reader_image.eraseRequested.connect(self._erase_annotations)
        self._reader_area.watch_page(page_host, self._reader_image)
        page_layout.addWidget(self._reader_image)
        self._reader_area.setWidget(page_host)
        reader_content_layout.addWidget(self._build_annotation_toolbar())
        reader_content_layout.addWidget(self._reader_area, 1)
        self._annotations_panel = self._build_annotations_panel()
        self._annotations_panel.hide()
        reader_content_layout.addWidget(self._annotations_panel)
        self._study_panel = ReaderStudyPanel(self.database, reference.id, self.active_document)
        self._study_panel.set_current_page(self.active_page)
        self._study_panel.close_button.clicked.connect(lambda: self._toggle_study_panel(False))
        self._study_panel.goToPage.connect(self._go_to_study_page)
        self._study_panel.searchMatch.connect(self._search_match_activated)
        self._study_panel.matchesChanged.connect(self._sync_search_overlay)
        self._study_panel.hide()
        reader_content_layout.addWidget(self._study_panel)
        self._split_notes = None
        self._reader_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._reader_splitter.setChildrenCollapsible(False)
        reader_content.setMinimumWidth(360)
        self._reader_splitter.addWidget(reader_content)
        self._reader_splitter.setStretchFactor(0, 1)
        viewer_layout.addWidget(self._reader_splitter, 1)
        layout.addWidget(viewer_shell, 1)
        self._render_current_page()
        return wrapper

    def _build_annotation_toolbar(self) -> QFrame:
        toolbar = QFrame()
        self._annotation_tool_bar = toolbar
        toolbar.setObjectName("annotationToolBar")
        toolbar.setFixedWidth(52)
        toolbar.setStyleSheet(
            "QFrame#annotationToolBar { background:#111925; border:1px solid #26344a; border-radius:10px; }"
        )
        layout = QVBoxLayout(toolbar)
        layout.setContentsMargins(5, 7, 5, 7)
        layout.setSpacing(5)
        self._annotation_tool_group = QButtonGroup(toolbar)
        self._annotation_tool_group.setExclusive(True)
        tool_specs = (
            ("select", "select", "Select text (normal reading tool)"),
            ("highlight", "highlight", "Highlight selected PDF text by word bounds"),
            ("area", "area", "Area selection for diagrams and page notes"),
            ("pen", "pen", "Draw a freehand pen stroke"),
            ("eraser", "eraser", "Erase a saved annotation or pen stroke; Ctrl+Z can undo"),
            ("pin", "pin", "Place a pin and attach a note"),
        )
        for tool_name, icon_name, tooltip in tool_specs:
            button = QToolButton()
            button.setObjectName("annotationTool")
            button.setIcon(svg_icon(icon_name, "#c6d2e4", 18))
            button.setIconSize(QSize(18, 18))
            button.setFixedSize(40, 38)
            button.setCheckable(True)
            button.setToolTip(tooltip)
            self._annotation_tool_group.addButton(button)
            self._annotation_tool_buttons[tool_name] = button
            button.clicked.connect(
                lambda checked=False, selected=tool_name: self._set_annotation_tool(selected)
            )
            layout.addWidget(button)
        self._annotation_tool_buttons[self._annotation_tool].setChecked(True)
        if self._reader_image:
            self._reader_image.set_active_tool(self._annotation_tool, self._annotation_color)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setStyleSheet("color:#2b394e;border:0;border-top:1px solid #2b394e;")
        layout.addWidget(separator)

        self._annotation_color_button = QToolButton()
        self._annotation_color_button.setText("●")
        self._annotation_color_button.setStyleSheet("QToolButton { color:#ffe36e; font-size:21px; padding:3px; }")
        self._annotation_color_button.setToolTip("Choose highlight and pen color")
        color_menu = QMenu(self._annotation_color_button)
        for color_name in ("yellow", "green", "blue"):
            action = color_menu.addAction(f"●  {color_name.capitalize()}")
            action.triggered.connect(
                lambda checked=False, selected=color_name: self._set_annotation_color(selected)
            )
        self._annotation_color_button.setMenu(color_menu)
        self._annotation_color_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layout.addWidget(self._annotation_color_button)
        self._set_annotation_color(self._annotation_color)

        undo = QToolButton()
        undo.setIcon(svg_icon("undo", "#aebbd0", 18))
        undo.setIconSize(QSize(18, 18))
        undo.setToolTip("Undo annotation action (Ctrl+Z)")
        undo.clicked.connect(self._undo_annotation)
        self._undo_button = undo
        layout.addWidget(undo)
        redo = QToolButton()
        redo.setIcon(svg_icon("redo", "#aebbd0", 18))
        redo.setIconSize(QSize(18, 18))
        redo.setToolTip("Redo annotation action (Ctrl+Shift+Z)")
        redo.clicked.connect(self._redo_annotation)
        self._redo_button = redo
        layout.addWidget(redo)
        layout.addStretch(1)
        self._update_history_buttons()
        return toolbar

    def _set_annotation_tool(self, tool: str) -> None:
        self._annotation_tool = tool
        if self._pending_area_note:
            self._pending_area_note = ""
        if self._reader_image:
            self._reader_image.set_active_tool(tool, self._annotation_color)
        labels = {
            "select": "Text selection tool active",
            "highlight": "Highlight tool active. Drag across PDF text.",
            "area": "Area selection active. Drag around a diagram or region to attach a note.",
            "pen": "Pen tool active. Drag to draw on the page.",
            "eraser": "Eraser active. Drag across an annotation to remove it.",
            "pin": "Pin tool active. Click a page location to attach a note.",
        }
        self.statusBar().showMessage(labels[tool], 3500)

    def _set_annotation_color(self, color: str) -> None:
        if color not in {"yellow", "green", "blue"}:
            return
        self._annotation_color = color
        hex_colors = {"yellow": "#ffe36e", "green": "#79e2a5", "blue": "#78b8ff"}
        if hasattr(self, "_annotation_color_button"):
            self._annotation_color_button.setStyleSheet(
                f"QToolButton {{ color:{hex_colors[color]}; font-size:21px; padding:3px; }}"
            )
            self._annotation_color_button.setToolTip(f"Annotation color: {color.capitalize()}")
        if self._reader_image:
            self._reader_image.set_active_tool(self._annotation_tool, color)

    def _record_annotation_history(self, operation: str, annotations: list[Annotation]) -> None:
        if not annotations:
            return
        reference_id = annotations[0].reference_id
        self._undo_stack.append(
            {"operation": operation, "reference_id": reference_id, "annotations": annotations}
        )
        if len(self._undo_stack) > 100:
            del self._undo_stack[:-100]
        self._redo_stack = [
            action for action in self._redo_stack if action["reference_id"] != reference_id
        ]
        self._update_history_buttons()

    def _sync_annotation_history_snapshot(self, previous: Annotation, current: Annotation) -> None:
        for stack in (self._undo_stack, self._redo_stack):
            for action in stack:
                if action["reference_id"] != current.reference_id:
                    continue
                if action["operation"] not in {"add", "delete"}:
                    continue
                action["annotations"] = [
                    current
                    if item.reference_id == previous.reference_id and item.id == previous.id
                    else item
                    for item in action["annotations"]
                ]

    def _update_history_buttons(self) -> None:
        reference_id = self.active_reference.id if self.active_reference else None
        if getattr(self, "_undo_button", None):
            self._undo_button.setEnabled(
                any(action["reference_id"] == reference_id for action in self._undo_stack)
            )
        if getattr(self, "_redo_button", None):
            self._redo_button.setEnabled(
                any(action["reference_id"] == reference_id for action in self._redo_stack)
            )

    def _restore_annotation(self, annotation: Annotation) -> Annotation:
        annotation_id = self.database.add_annotation(
            annotation.reference_id,
            annotation.page_number,
            annotation.kind,
            annotation.content,
            annotation.selected_text,
            annotation.color,
            annotation.positions,
            annotation.stroke_points,
        )
        restored = next(
            item
            for item in self.database.list_annotations(annotation.reference_id)
            if item.id == annotation_id
        )
        return restored

    def _undo_annotation(self) -> None:
        if not self._undo_stack or not self.active_reference:
            return
        action_index = next(
            (index for index in range(len(self._undo_stack) - 1, -1, -1)
             if self._undo_stack[index]["reference_id"] == self.active_reference.id),
            None,
        )
        if action_index is None:
            return
        action = self._undo_stack.pop(action_index)
        if action["operation"] == "add":
            annotations = list(action["annotations"])
            for annotation in annotations:
                self.database.delete_annotation(annotation.reference_id, annotation.id)
        elif action["operation"] == "delete":
            annotations = list(action["annotations"])
            annotations = [self._restore_annotation(item) for item in annotations]
            action["annotations"] = annotations
        else:
            annotations = list(action["annotations"])
            annotations = [self._restore_annotation(item) for item in annotations]
            action["annotations"] = annotations
        self._redo_stack.append(action)
        self._refresh_current_page_annotations()
        self._update_history_buttons()

    def _redo_annotation(self) -> None:
        if not self._redo_stack or not self.active_reference:
            return
        action_index = next(
            (index for index in range(len(self._redo_stack) - 1, -1, -1)
             if self._redo_stack[index]["reference_id"] == self.active_reference.id),
            None,
        )
        if action_index is None:
            return
        action = self._redo_stack.pop(action_index)
        if action["operation"] == "add":
            annotations = list(action["annotations"])
            annotations = [self._restore_annotation(item) for item in annotations]
            action["annotations"] = annotations
        elif action["operation"] == "delete":
            annotations = list(action["annotations"])
            for annotation in annotations:
                self.database.delete_annotation(annotation.reference_id, annotation.id)
        else:
            annotations = list(action["annotations"])
            for annotation in annotations:
                self.database.delete_annotation(annotation.reference_id, annotation.id)
        self._undo_stack.append(action)
        self._refresh_current_page_annotations()
        self._update_history_buttons()

    def _build_annotation_menu(self, parent: QWidget) -> QMenu:
        menu = QMenu(parent)
        highlight_menu = menu.addMenu("Highlight selected text")
        for label, color in (("Yellow", "yellow"), ("Green", "green"), ("Blue", "blue")):
            action = highlight_menu.addAction(label)
            action.triggered.connect(lambda checked=False, selected=color: self._save_highlight(selected))
        underline = menu.addAction("Underline selected text")
        underline.triggered.connect(self._save_underline)
        strikeout = menu.addAction("Strike out selected text")
        strikeout.triggered.connect(self._save_strikeout)
        text_note = menu.addAction("Add note to selected text…")
        text_note.triggered.connect(self._add_text_note)
        menu.addSeparator()
        page_note = menu.addAction("Add note to this page…")
        page_note.triggered.connect(self._add_page_note)
        area_note = menu.addAction("Add note to a page area…")
        area_note.triggered.connect(self._begin_area_note)
        menu.addSeparator()
        menu.addAction("Retry PDF saving", lambda: self._retry_pdf_sync())
        menu.addAction("Resolve PDF save conflict…", self._resolve_pdf_conflict)
        return menu

    def _build_annotations_panel(self) -> QFrame:
        panel = QFrame()
        panel.setFixedWidth(280)
        panel.setStyleSheet(
            "QFrame { background:#111925; border:1px solid #26344a; border-radius:10px; }"
        )
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        heading = QHBoxLayout()
        title = QLabel("Annotations")
        title.setStyleSheet("font-size:15px;font-weight:700;color:#edf2fa;border:0;")
        heading.addWidget(title)
        heading.addStretch(1)
        close = QToolButton()
        close.setText("×")
        close.setToolTip("Close annotations panel")
        close.clicked.connect(lambda: self._annotations_toggle.setChecked(False) if self._annotations_toggle else None)
        heading.addWidget(close)
        layout.addLayout(heading)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self._annotations_list_layout = QVBoxLayout(body)
        self._annotations_list_layout.setContentsMargins(0, 0, 0, 0)
        self._annotations_list_layout.setSpacing(7)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        return panel

    def _toggle_annotations_panel(self, show: bool) -> None:
        if show:
            self._toggle_study_panel(False)
        if self._annotations_panel:
            self._annotations_panel.setVisible(show)
        self._refresh_annotations_panel()

    def _toggle_notes(self, show: bool) -> None:
        if not self._reader_splitter or not self.active_reference:
            return
        if not show and self._split_notes and not self._split_notes.flush():
            show = True
        for button in (self._notes_normal_toggle, self._notes_full_toggle):
            if button:
                button.blockSignals(True)
                button.setChecked(show)
                button.blockSignals(False)
        if show and self._split_notes and not self._split_notes.isHidden():
            return
        area = self._reader_area
        scroll = (area.horizontalScrollBar().value(), area.verticalScrollBar().value()) if area else None
        if show:
            if not self._split_notes:
                self._split_notes = NotesWorkspace(self.note_store, self.active_reference.id, lambda: self.active_page)
                self._split_notes.setMinimumWidth(320)
                self._split_notes.closeRequested.connect(lambda: self._toggle_notes(False))
                self._split_notes.navigateToPdf.connect(self._open_note_pdf)
                self._reader_splitter.addWidget(self._split_notes)
            self._split_notes.show()
            try:
                ratio = max(0.35, min(0.75, float(self.analytics.setting("notes_split_ratio", "0.58"))))
            except ValueError:
                ratio = 0.58
            width = max(680, self._reader_splitter.width())
            self._reader_splitter.setSizes([round(width * ratio), round(width * (1 - ratio))])
        elif self._split_notes:
            sizes = self._reader_splitter.sizes()
            if len(sizes) == 2 and sum(sizes):
                self.analytics.set_setting("notes_split_ratio", str(sizes[0] / sum(sizes)))
            self._split_notes.hide()
        if scroll and area:
            def restore():
                if self._reader_area is area:
                    area.horizontalScrollBar().setValue(scroll[0])
                    area.verticalScrollBar().setValue(scroll[1])
            QTimer.singleShot(0, restore)

    def _toggle_study_panel(self, show: bool) -> None:
        if not self._study_panel:
            return
        for button in (self._study_toggle, self._fullscreen_study_toggle):
            if button:
                button.blockSignals(True)
                button.setChecked(show)
                button.blockSignals(False)
        if show and self._annotations_toggle and self._annotations_toggle.isChecked():
            self._annotations_toggle.setChecked(False)
        self._study_panel.setVisible(show)
        if show:
            self._study_panel.activate()

    def _go_to_study_page(self, page: int) -> None:
        if page != self.active_page:
            self._set_page(page)

    def _search_match_activated(self, match: dict) -> None:
        page = match["page"]
        if page != self.active_page:
            self._set_page(page)
        if match["positions"]:
            self._search_target = (page, tuple(match["positions"][0]))
            if self._reader_image and self._reader_image.has_page_geometry:
                QTimer.singleShot(0, self._scroll_to_search_match)

    def _sync_search_overlay(self) -> None:
        if self._reader_image and self._study_panel:
            matches, active = self._study_panel.page_matches(self.active_page)
            self._reader_image.set_search_matches(matches, active)

    def _scroll_to_search_match(self) -> None:
        if not self._search_target or not self._reader_image or not self._reader_area:
            return
        page, rect = self._search_target
        if page != self.active_page or not self._reader_image.has_page_geometry:
            return
        point = self._reader_image._page_rect_to_widget(rect).center()
        self._reader_area.ensureVisible(round(point.x()), round(point.y()), 40, 80)
        self._search_target = None

    def _refresh_annotations_panel(self) -> None:
        layout = self._annotations_list_layout
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        if not self.active_reference:
            return
        try:
            annotations = self.database.list_annotations(self.active_reference.id)
        except Exception as error:
            label = QLabel(f"Annotations couldn't be loaded.\n{error}")
            label.setWordWrap(True)
            label.setProperty("role", "small")
            layout.addWidget(label)
            return
        if not annotations:
            empty = QLabel("No annotations yet. Select text or use Annotate to add a note.")
            empty.setWordWrap(True)
            empty.setProperty("role", "small")
            empty.setStyleSheet("padding:8px;border:0;")
            layout.addWidget(empty)
        else:
            for annotation in annotations:
                card = QFrame()
                card.setStyleSheet(
                    "QFrame { background:#172131; border:1px solid #2a394e; border-radius:8px; }"
                )
                row = QHBoxLayout(card)
                row.setContentsMargins(7, 6, 5, 6)
                row.setSpacing(3)
                kind_label = {
                    "highlight": "Highlight",
                    "text_note": "Text note",
                    "page_note": "Page note",
                    "area_note": "Area note",
                    "underline": "Underline",
                    "strikeout": "Strikeout",
                    "pen": "Pen stroke",
                    "pin_note": "Pin note",
                }.get(annotation.kind, "Annotation")
                preview = annotation.content or annotation.selected_text or ""
                if len(preview) > 74:
                    preview = preview[:71] + "…"
                open_button = QPushButton(f"{kind_label}  ·  p. {annotation.page_number}\n{preview}")
                open_button.setToolTip(
                    f"{kind_label} on page {annotation.page_number}: "
                    f"{annotation.content or annotation.selected_text or ''}\nClick to open this page."
                )
                open_button.setStyleSheet(
                    "QPushButton { text-align:left; padding:7px 6px; background:transparent; "
                    "border:0; border-radius:5px; font-size:11px; }"
                    "QPushButton:hover { background:#222f42; }"
                )
                open_button.clicked.connect(
                    lambda checked=False, item=annotation: self._activate_annotation(item)
                )
                row.addWidget(open_button, 1)
                more = QToolButton()
                more.setText("···")
                more.setToolTip("Edit or remove annotation")
                menu = QMenu(more)
                if annotation.kind in {"text_note", "page_note", "area_note", "pin_note"}:
                    edit = menu.addAction("Edit note")
                    edit.triggered.connect(
                        lambda checked=False, item=annotation: self._edit_annotation(item)
                    )
                if annotation.kind == "highlight":
                    color_menu = menu.addMenu("Change highlight color")
                    for color_name in ("yellow", "green", "blue"):
                        color_action = color_menu.addAction(color_name.capitalize())
                        color_action.triggered.connect(
                            lambda checked=False, item=annotation, selected=color_name:
                                self._change_annotation_color(item, selected)
                        )
                delete = menu.addAction("Delete annotation")
                delete.triggered.connect(
                    lambda checked=False, item=annotation: self._delete_annotation(item)
                )
                more.setMenu(menu)
                more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                row.addWidget(more)
                layout.addWidget(card)
        layout.addStretch(1)

    def _refresh_current_page_annotations(self) -> None:
        if not self._reader_image or not self.active_reference:
            return
        self._page_render_cache.invalidate_page(self.active_page)
        try:
            self._reader_image.set_annotations(
                self.database.list_annotations(self.active_reference.id, self.active_page)
            )
        except Exception as error:
            self.statusBar().showMessage(f"Annotations couldn't be loaded: {error}", 6000)
        self._refresh_annotations_panel()
        self._queue_pdf_sync()

    def _queue_pdf_sync(self, *, immediate: bool = False) -> None:
        if not self.active_reference or not isinstance(self.active_document, PdfDocument):
            return
        # Local annotations are painted by the widget. Hide their native copies
        # in any subsequent raster render before the worker can save them.
        managed = self.active_document._managed_ids | managed_ids(self.database, self.active_reference.id)
        if managed != self.active_document._managed_ids:
            self._page_render_cache.clear()
            self.active_document.set_managed_annotations(managed)
        password = self.active_document.study_request().get("password")
        scheduled = self._pdf_sync.schedule(self.active_reference.id, password, immediate=immediate)
        self.statusBar().showMessage("Saving PDF annotations…" if scheduled else
                                     "Annotations are in the library only. Use Annotate → Retry PDF saving.")

    def _pdf_sync_completed(self, reference_id: int, ok: bool, message: str, conflict: bool) -> None:
        if not ok:
            self.statusBar().showMessage(
                f"PDF not saved. Changes remain in the library. {message} "
                "Use Annotate → Retry PDF saving or Resolve PDF save conflict.", 0
            )
            if self.active_reference and self.active_reference.id == reference_id and reference_id not in self._pdf_save_warnings:
                warning = QMessageBox(self)
                warning.setIcon(QMessageBox.Icon.Warning)
                warning.setWindowTitle("PDF annotations could not be saved")
                warning.setText("Your changes are still in the library.")
                warning.setInformativeText(
                    f"{message}\n\nUse Annotate → "
                    + ("Resolve PDF save conflict." if conflict else "Retry PDF saving.")
                )
                warning.setStandardButtons(QMessageBox.StandardButton.Ok)
                warning.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
                self._pdf_save_warnings[reference_id] = warning
                warning.finished.connect(lambda _result, key=reference_id: self._pdf_save_warnings.pop(key, None))
                warning.show()
            return
        warning = self._pdf_save_warnings.get(reference_id)
        if warning:
            warning.close()
        if self.active_reference and self.active_reference.id == reference_id and isinstance(self.active_document, PdfDocument):
            ids = managed_ids(self.database, reference_id)
            previous = self.active_document._managed_ids
            self.active_document.set_managed_annotations(previous | ids)
            self._page_render_cache.clear()
            if self._reader_image:
                self._reader_image.set_annotations(self.database.list_annotations(reference_id, self.active_page))
                self._refresh_annotations_panel()
                # Only imported annotations may already be baked into the
                # displayed raster. Local edits need an overlay repaint only.
                if ids - previous:
                    self._capture_zoom_anchor()
                    self._render_current_page(keep_current=True)
        self.statusBar().showMessage(message, 3500)

    def _flush_pdf_annotations(self) -> bool:
        if not self.active_reference or not isinstance(self.active_document, PdfDocument):
            return True
        reference_id = self.active_reference.id
        password = self.active_document.study_request().get("password")
        while True:
            self.setEnabled(False)
            try:
                success = self._pdf_sync.flush(reference_id, password)
            finally:
                self.setEnabled(True)
            if success:
                return True
            message = self._pdf_sync.errors.get(reference_id, ("The save did not finish.", False))[0]
            dialog = QMessageBox(self)
            dialog.setIcon(QMessageBox.Icon.Warning)
            dialog.setWindowTitle("PDF changes are still pending")
            dialog.setText("The original PDF could not be saved.")
            dialog.setInformativeText(f"{message}\n\nPending changes remain in the library for retry.")
            retry = dialog.addButton("Retry", QMessageBox.ButtonRole.AcceptRole)
            leave = dialog.addButton("Keep pending and close", QMessageBox.ButtonRole.DestructiveRole)
            dialog.addButton(QMessageBox.StandardButton.Cancel)
            dialog.exec()
            if dialog.clickedButton() == retry:
                self._pdf_sync.schedule(reference_id, password, immediate=True)
                continue
            return dialog.clickedButton() == leave

    def _retry_pdf_sync(self) -> None:
        self._queue_pdf_sync(immediate=True)

    def _resolve_pdf_conflict(self) -> None:
        if not self.active_reference or not isinstance(self.active_document, PdfDocument):
            return
        error = self._pdf_sync.errors.get(self.active_reference.id)
        if not error or not error[1]:
            self.statusBar().showMessage("There is no reported PDF conflict to resolve.", 5000)
            return
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setWindowTitle("Resolve PDF save conflict")
        dialog.setText(error[0])
        dialog.setInformativeText(
            "Choose the version to keep. Keeping the library version replaces conflicting PDF annotations. "
            "Keeping the PDF version backs up the library before discarding pending edits."
        )
        hub = dialog.addButton("Keep library changes", QMessageBox.ButtonRole.AcceptRole)
        pdf = dialog.addButton("Keep PDF changes", QMessageBox.ButtonRole.DestructiveRole)
        dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.exec()
        if dialog.clickedButton() not in (hub, pdf):
            return
        password = self.active_document.study_request().get("password")
        self._pdf_sync.schedule(self.active_reference.id, password, "hub" if dialog.clickedButton() == hub else "pdf",
                                immediate=True)
        self.statusBar().showMessage("Resolving PDF conflict…")

    def _annotation_saved(self, kind: str, content: str, selected_text: str | None = None,
                          color: str | None = None,
                          positions: list[tuple[float, float, float, float]] | None = None,
                          stroke_points: list[tuple[float, float]] | None = None) -> bool:
        if not self.active_reference:
            return False
        try:
            annotation_id = self.database.add_annotation(
                self.active_reference.id,
                self.active_page,
                kind,
                content,
                selected_text,
                color,
                positions,
                stroke_points,
            )
            saved = next(
                item
                for item in self.database.list_annotations(self.active_reference.id)
                if item.id == annotation_id
            )
        except Exception as error:
            QMessageBox.warning(self, "Annotation not saved", str(error))
            return False
        self._record_annotation_history("add", [saved])
        if self._reader_image:
            self._reader_image.clear_selection()
        self._selected_text = ""
        self._selected_rects = []
        self._pending_area_note = ""
        self._refresh_current_page_annotations()
        return True

    def _on_text_selection_cleared(self) -> None:
        self._selected_text = ""
        self._selected_rects = []

    def _on_text_selected(
        self, text: str, positions: object
    ) -> None:
        self._selected_text = text
        self._selected_rects = list(positions) if isinstance(positions, list) else []
        preview = text.replace("\n", " ")
        if len(preview) > 70:
            preview = preview[:67] + "…"
        self.statusBar().showMessage(
            f"Selected “{preview}”. Open Annotate to highlight, underline, or add a note.", 8000
        )
        if self._annotation_tool == "highlight":
            self._save_highlight(self._annotation_color)

    def _save_highlight(self, color: str) -> None:
        if not self._selected_text or not self._selected_rects:
            self.statusBar().showMessage("Drag across PDF text first, then choose Annotate.", 5000)
            return
        try:
            highlights = [item for item in self.database.list_annotations(self.active_reference.id, self.active_page)
                          if item.kind == "highlight"] if self.active_reference else []
        except Exception as error:
            QMessageBox.warning(self, "Highlight not saved", str(error))
            return
        covered = [rect for item in highlights for rect in item.positions]
        positions, selected_indices = [], []
        for index, rect in enumerate(self._selected_rects):
            parts = uncovered_parts(rect, covered)
            if parts:
                positions.extend(parts)
                selected_indices.append(index)
                covered.extend(parts)
        if not positions:
            if self._reader_image:
                self._reader_image.clear_selection()
            self._selected_text, self._selected_rects = "", []
            self.statusBar().showMessage("Text already highlighted. Change its color in Annotations.", 5000)
            return
        words = self._selected_text.split()
        text = (" ".join(words[i] for i in selected_indices)
                if len(words) == len(self._selected_rects) and len(selected_indices) < len(words)
                else self._selected_text)
        self._annotation_saved("highlight", text, text, color, positions)

    def _save_underline(self) -> None:
        if not self._selected_text or not self._selected_rects:
            self.statusBar().showMessage("Drag across PDF text first, then choose Annotate.", 5000)
            return
        self._annotation_saved(
            "underline", self._selected_text, self._selected_text, "blue", self._selected_rects
        )

    def _save_strikeout(self) -> None:
        if not self._selected_text or not self._selected_rects:
            self.statusBar().showMessage("Select PDF text before striking it out.", 5000)
            return
        self._annotation_saved("strikeout", self._selected_text, self._selected_text, "blue", self._selected_rects)

    def _add_text_note(self) -> None:
        if not self._selected_text or not self._selected_rects:
            self.statusBar().showMessage("Select PDF text before adding an attached note.", 5000)
            return
        excerpt = self._selected_text.replace("\n", " ")
        note, accepted = QInputDialog.getMultiLineText(
            self,
            "Note on selected text",
            f"Selected text: {excerpt[:180]}\n\nYour note:",
            "",
        )
        if accepted and note.strip():
            self._annotation_saved(
                "text_note", note, self._selected_text, None, self._selected_rects
            )

    def _add_page_note(self) -> None:
        note, accepted = QInputDialog.getMultiLineText(
            self, "Note on this page", f"Page {self.active_page} note:", ""
        )
        if accepted and note.strip():
            self._annotation_saved("page_note", note)

    def _begin_area_note(self) -> None:
        if not self._reader_image or not self._reader_image.has_page_geometry:
            self.statusBar().showMessage("Area notes need page geometry from the PDF text renderer.", 6000)
            return
        note, accepted = QInputDialog.getMultiLineText(
            self, "Note on a page area", f"Page {self.active_page}: enter your note, then drag over the area.", ""
        )
        if not accepted or not note.strip():
            return
        self._set_annotation_tool("area")
        self._pending_area_note = note.strip()
        self.statusBar().showMessage("Drag a rectangle over the diagram, equation, or figure.", 8000)

    def _save_pen_stroke(self, points: object) -> None:
        if not self.active_reference or not isinstance(points, list):
            return
        self._annotation_saved(
            "pen", "Pen stroke", color=self._annotation_color, stroke_points=points
        )

    def _pin_placed(self, point: object) -> None:
        if not self.active_reference or not self._reader_image or not isinstance(point, tuple):
            return
        note, accepted = QInputDialog.getMultiLineText(
            self, "Add pin note", f"Page {self.active_page} note:", ""
        )
        if not accepted or not note.strip():
            return
        half = 3.0
        x0 = max(0.0, point[0] - half)
        y0 = max(0.0, point[1] - half)
        x1 = min(self._reader_image._page_width, point[0] + half)
        y1 = min(self._reader_image._page_height, point[1] + half)
        self._annotation_saved("pin_note", note, positions=[(x0, y0, x1, y1)])

    def _erase_annotations(self, path: object) -> None:
        if not self.active_reference or not self._reader_image or not isinstance(path, list) or not path:
            return
        annotations = self.database.list_annotations(self.active_reference.id, self.active_page)
        radius = 7.0
        deleted = []
        for annotation in annotations:
            if self._eraser_hits(annotation, path, radius):
                deleted.append(annotation)
        if not deleted:
            return
        for annotation in deleted:
            self.database.delete_annotation(self.active_reference.id, annotation.id)
        self._record_annotation_history("delete", deleted)
        self._refresh_current_page_annotations()
        self.statusBar().showMessage("Saving erased annotations to PDF… Ctrl+Z restores them.")

    def _eraser_hits(self, annotation: Annotation, path: list[tuple[float, float]], radius: float) -> bool:
        if annotation.kind == "page_note" and self._reader_image:
            marker = self._reader_image._marker_position(annotation)
            if marker is not None:
                anchor = self._reader_image._pixel_point_to_page(marker)
                if self._path_near_point(path, anchor, radius):
                    return True
        for rect in annotation.positions:
            expanded = (rect[0] - radius, rect[1] - radius, rect[2] + radius, rect[3] + radius)
            if any(expanded[0] <= x <= expanded[2] and expanded[1] <= y <= expanded[3] for x, y in path):
                return True
            if any(self._segment_crosses_rect(path[i - 1], path[i], expanded) for i in range(1, len(path))):
                return True
        if annotation.stroke_points and any(
            self._path_near_point(path, point, radius) for point in annotation.stroke_points
        ):
            return True
        return False

    @staticmethod
    def _path_near_point(path: list[tuple[float, float]], point: tuple[float, float], radius: float) -> bool:
        if any((x - point[0]) ** 2 + (y - point[1]) ** 2 <= radius ** 2 for x, y in path):
            return True
        for index in range(1, len(path)):
            if MainWindow._segment_distance(point, path[index - 1], path[index]) <= radius:
                return True
        return False

    @staticmethod
    def _segment_distance(point: tuple[float, float], start: tuple[float, float], end: tuple[float, float]) -> float:
        dx, dy = end[0] - start[0], end[1] - start[1]
        length_squared = dx * dx + dy * dy
        if length_squared == 0:
            return ((point[0] - start[0]) ** 2 + (point[1] - start[1]) ** 2) ** 0.5
        ratio = max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_squared))
        nearest = (start[0] + ratio * dx, start[1] + ratio * dy)
        return ((point[0] - nearest[0]) ** 2 + (point[1] - nearest[1]) ** 2) ** 0.5

    @staticmethod
    def _segment_crosses_rect(
        start: tuple[float, float], end: tuple[float, float], rect: tuple[float, float, float, float]
    ) -> bool:
        # Liang-Barsky clipping tests the actual eraser segment against the target
        # rectangle; using only overlapping bounds could erase nearby unrelated marks.
        dx, dy = end[0] - start[0], end[1] - start[1]
        t0, t1 = 0.0, 1.0
        for p, q in (
            (-dx, start[0] - rect[0]),
            (dx, rect[2] - start[0]),
            (-dy, start[1] - rect[1]),
            (dy, rect[3] - start[1]),
        ):
            if p == 0:
                if q < 0:
                    return False
                continue
            ratio = q / p
            if p < 0:
                t0 = max(t0, ratio)
            else:
                t1 = min(t1, ratio)
            if t0 > t1:
                return False
        return True

    def _on_area_selected(self, rect: object) -> None:
        if not isinstance(rect, tuple):
            return
        note = self._pending_area_note
        if not note and self._annotation_tool == "area":
            note, accepted = QInputDialog.getMultiLineText(
                self, "Note on selected area", f"Page {self.active_page} note:", ""
            )
            if not accepted or not note.strip():
                if self._reader_image:
                    self._reader_image.clear_selection()
                return
        if note and note.strip():
            self._annotation_saved("area_note", note.strip(), positions=[rect])

    def _activate_annotation(self, annotation: Annotation) -> None:
        if annotation.page_number != self.active_page:
            self._set_page(annotation.page_number)
        if annotation.kind in {"text_note", "page_note", "area_note", "pin_note"}:
            self._show_annotation_note(annotation.id)

    def _show_annotation_note(self, annotation_id: int) -> None:
        if not self.active_reference:
            return
        annotation = next(
            (
                item
                for item in self.database.list_annotations(self.active_reference.id)
                if item.id == annotation_id
            ),
            None,
        )
        if not annotation:
            return
        if annotation.page_number != self.active_page:
            self._set_page(annotation.page_number)
        title = {
            "text_note": "Note on selected text",
            "page_note": "Page note",
            "area_note": "Area note",
            "pin_note": "Pinned note",
        }.get(annotation.kind, "Annotation")
        body = annotation.content
        if annotation.selected_text:
            body = f"Selected text:\n{annotation.selected_text}\n\n{annotation.content}"
        QMessageBox.information(self, title, f"Page {annotation.page_number}\n\n{body}")

    def _edit_annotation(self, annotation: Annotation) -> None:
        note, accepted = QInputDialog.getMultiLineText(
            self, "Edit note", f"Page {annotation.page_number} note:", annotation.content
        )
        if not accepted:
            return
        if not self.active_reference:
            return
        try:
            self.database.update_annotation(self.active_reference.id, annotation.id, content=note)
            updated = next(
                item
                for item in self.database.list_annotations(self.active_reference.id)
                if item.id == annotation.id
            )
        except Exception as error:
            QMessageBox.warning(self, "Note not updated", str(error))
            return
        self._sync_annotation_history_snapshot(annotation, updated)
        self._refresh_current_page_annotations()

    def _change_annotation_color(self, annotation: Annotation, color: str) -> None:
        if not self.active_reference:
            return
        try:
            self.database.update_annotation(self.active_reference.id, annotation.id, color=color)
            updated = next(
                item
                for item in self.database.list_annotations(self.active_reference.id)
                if item.id == annotation.id
            )
        except Exception as error:
            QMessageBox.warning(self, "Highlight color not changed", str(error))
            return
        self._sync_annotation_history_snapshot(annotation, updated)
        self._refresh_current_page_annotations()

    def _delete_annotation(self, annotation: Annotation) -> None:
        if not self.active_reference:
            return
        self.database.delete_annotation(self.active_reference.id, annotation.id)
        self._record_annotation_history("delete", [annotation])
        self._refresh_current_page_annotations()

    def _page_render_cache_key(self, page: int, zoom: int) -> tuple | None:
        if not self.active_reference or not self.active_document:
            return None
        try:
            path = self.active_reference.path
            stat = path.stat()
        except OSError:
            return None
        raster_zoom = 100 if zoom > DETAIL_ZOOM_THRESHOLD else zoom
        return (str(path.resolve()), stat.st_dev, stat.st_ino, stat.st_size,
                stat.st_mtime_ns, page, raster_zoom)

    def _render_current_page(self, *, keep_current: bool = False) -> None:
        if not self.active_document or not self._reader_image:
            return
        self._page_prefetch_timer.stop()
        self._page_prefetch_queue.clear()
        self._cancel_detail_render()
        self._render_generation += 1
        generation = self._render_generation
        if hasattr(self, "page_input"):
            self.page_input.blockSignals(True)
            self.page_input.setMaximum(max(1, self.page_total))
            self.page_input.setValue(self.active_page)
            self.page_input.blockSignals(False)
        if hasattr(self, "progress_label"):
            self.progress_label.setText(f"Rendering page {self.active_page:,}…")
        pixmap = self._reader_image.pixmap()
        has_previous_page = bool(keep_current and pixmap and not pixmap.isNull())
        self._reader_image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, has_previous_page)
        if has_previous_page:
            self._reader_image.clear_selection()
            self._selected_text = ""
            self._selected_rects = []
        else:
            self._reader_image.clear()
            self._reader_image.set_display_size(None)
            self._reader_image.set_page_geometry(None)
            self._reader_image.set_annotations([])
            self._selected_text = ""
            self._selected_rects = []
            self._reader_image.setText(f"Rendering page {self.active_page:,}…")
            self._reader_image.setStyleSheet(
                "QLabel { color:#aebbd0; background:#111925; border:1px solid #26344a; "
                "border-radius:12px; font-size:14px; }"
            )
            self._reader_image.setFixedSize(520, 140)
            if self._reader_area:
                page_host = self._reader_area.widget()
                if page_host:
                    page_host.adjustSize()
        cache_key = self._page_render_cache_key(self.active_page, self.zoom_percent)
        cached = self._page_render_cache.get(cache_key) if cache_key is not None else None
        if cached is not None:
            self._render_request_pending = False
            self._display_page_render(generation, self.active_page, self.zoom_percent, *cached, None)
            return
        if self._render_job_active:
            self._render_request_pending = True
            return
        self._render_request_pending = False
        self._start_page_render(generation, cache_key=cache_key)

    def _start_page_render(self, generation: int, *, page: int | None = None, zoom: int | None = None,
                           cache_key: tuple | None = None, prefetch: bool = False) -> None:
        if not self.active_document or self.current_page != "reader":
            return
        page = self.active_page if page is None else page
        zoom = self.zoom_percent if zoom is None else zoom
        cache_key = cache_key or self._page_render_cache_key(page, zoom)
        if prefetch and cache_key is None:
            return
        task = PdfRenderTask(
            self.active_document,
            page,
            zoom,
            generation,
            cache_key,
            prefetch=prefetch,
        )
        task.signals.finished.connect(self._on_page_rendered)
        self._render_job_active = True
        self._active_render_task = task
        self._render_pool.start(task, -1 if prefetch else 1)

    def _on_page_rendered(
        self,
        generation: int,
        page: int,
        zoom: int,
        image: object,
        geometry: object,
        geometry_error: object,
        error: object,
    ) -> None:
        task = self._active_render_task
        prefetch = bool(task and task.prefetch)
        same_document = bool(task and task.document is self.active_document)
        self._render_job_active = False
        self._active_render_task = None
        if (same_document and task.cache_key is not None and error is None
                and isinstance(image, QImage) and not image.isNull()
                and abs(page - self.active_page) <= 1):
            self._page_render_cache.put(task.cache_key, image, geometry, geometry_error)

        if prefetch:
            if self._render_request_pending and self.active_document and self.current_page == "reader":
                self._render_request_pending = False
                self._render_current_page(keep_current=True)
            else:
                self._start_next_page_prefetch()
            return

        # A gesture is still adjusting the target. Keep the current scaled preview
        # instead of launching another render for an intermediate zoom value.
        if self._pinch_value is not None:
            return

        if (generation != self._render_generation or page != self.active_page or zoom != self.zoom_percent
                or not same_document):
            if self.active_document and self.current_page == "reader":
                if self._displayed_page == self.active_page and self._displayed_zoom == self.zoom_percent:
                    self._render_request_pending = False
                    self._schedule_page_prefetch()
                else:
                    self._render_current_page(keep_current=True)
            return
        if not self.active_document or self.current_page != "reader" or not self._reader_image:
            return
        self._render_request_pending = False
        self._display_page_render(generation, page, zoom, image, geometry, geometry_error, error)

    def _display_page_render(self, generation: int, page: int, zoom: int, image: object,
                             geometry: object, geometry_error: object, error: object) -> None:
        if not self.active_document or self.current_page != "reader" or not self._reader_image:
            return
        if error is not None:
            self._reader_image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            message = str(error)
            self._reader_image.setText(f"Couldn't render page {page:,}.")
            QMessageBox.warning(self, "Unable to display page", message)
            return
        if not isinstance(image, QImage) or image.isNull() or image.width() <= 0 or image.height() <= 0:
            self._reader_image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            message = "The PDF renderer returned an empty page image. Try another page or reopen the reference."
            self._reader_image.setText(f"Couldn't render page {page:,}.")
            QMessageBox.warning(self, "Unable to display page", message)
            return
        pixmap = QPixmap.fromImage(image)
        if pixmap.isNull():
            self._reader_image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            self._reader_image.setText(f"Couldn't display page {page:,}.")
            QMessageBox.warning(
                self,
                "Unable to display page",
                "Qt couldn't prepare this PDF page for display. Try reopening the reference.",
            )
            return
        self._reader_image.setStyleSheet("background:#ffffff;border:0;")
        self._reader_image.setPixmap(pixmap)
        page_rotation = 0
        if self.active_reference:
            try:
                page_rotation = self.database.page_rotation(self.active_reference.id, page)
            except Exception as rotation_error:
                self.statusBar().showMessage(f"Page rotation couldn't be loaded: {rotation_error}", 6000)
        self._reader_image.set_page_rotation(page_rotation)
        display_size = None
        if zoom > DETAIL_ZOOM_THRESHOLD:
            width = geometry.width if isinstance(geometry, PageTextGeometry) else pixmap.width()
            height = geometry.height if isinstance(geometry, PageTextGeometry) else pixmap.height()
            scale_loader = getattr(self.active_document, "display_scale", None)
            scale = scale_loader((width, height)) if callable(scale_loader) and isinstance(
                geometry, PageTextGeometry
            ) else 1.0
            display_width = math.ceil(width * zoom / 100 * scale)
            display_height = math.ceil(height * zoom / 100 * scale)
            if display_width > 16777215 or display_height > 16777215:
                self._reader_image.clear()
                self._reader_image.setText("This page is too large to display at this zoom.")
                self._zoom_anchor = None
                return
            display_size = QSize(display_width, display_height)
        self._reader_image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self._reader_image.set_display_size(display_size)
        self._reader_image.setFixedSize(self._reader_image.page_display_size())
        self._displayed_zoom, self._displayed_page = zoom, page
        self._reader_image.set_page_geometry(
            geometry if isinstance(geometry, PageTextGeometry) else None
        )
        self._tracking_interact()
        self._sync_search_overlay()
        if self._search_target:
            QTimer.singleShot(0, self._scroll_to_search_match)
        if self.active_reference:
            try:
                self._reader_image.set_annotations(
                    self.database.list_annotations(self.active_reference.id, self.active_page)
                )
            except Exception as annotation_error:
                self.statusBar().showMessage(f"Annotations couldn't be loaded: {annotation_error}", 6000)
        if geometry_error and not isinstance(geometry, PageTextGeometry):
            self.statusBar().showMessage(
                f"This page is visible, but text or area selection is unavailable: {geometry_error}", 8000
            )
        self._refresh_annotations_panel()
        if self._reader_area:
            page_host = self._reader_area.widget()
            if page_host:
                # QScrollArea is intentionally not widget-resizable: the page needs its
                # rendered size so it can center horizontally and scroll vertically.
                # Without this, a new page can leave the host at its initial 7x17 size.
                page_host.adjustSize()
                self._reader_area.updateGeometry()
        if hasattr(self, "page_input"):
            self.page_input.blockSignals(True)
            self.page_input.setValue(self.active_page)
            self.page_input.setMaximum(max(1, self.page_total))
            self.page_input.blockSignals(False)
        if hasattr(self, "progress_label"):
            self.progress_label.setText(f"Page {page:,} saved")
        if self._reader_area:
            if self._zoom_anchor is not None:
                QTimer.singleShot(0, self._restore_zoom_anchor)
            else:
                self._reader_area.verticalScrollBar().setValue(0)
        self._schedule_detail_render()
        self._schedule_page_prefetch()

    def _schedule_page_prefetch(self) -> None:
        self._page_prefetch_timer.stop()
        self._page_prefetch_queue.clear()
        if (not self.active_document or self.current_page != "reader"
                or self._displayed_page != self.active_page or self._displayed_zoom != self.zoom_percent):
            return
        for page in (self.active_page + self._page_direction, self.active_page - self._page_direction):
            if not 1 <= page <= self.page_total:
                continue
            key = self._page_render_cache_key(page, self.zoom_percent)
            if key is not None and not self._page_render_cache.contains(key):
                self._page_prefetch_queue.append((self.active_document, page, self.zoom_percent, key))
        if self._page_prefetch_queue:
            self._page_prefetch_timer.start(PAGE_PREFETCH_DELAY_MS)

    def _start_next_page_prefetch(self) -> None:
        if self._pinch_value is not None:
            self._page_prefetch_queue.clear()
            return
        if self._render_job_active or not self._page_prefetch_queue:
            return
        if not self.active_document or self.current_page != "reader":
            self._page_prefetch_queue.clear()
            return
        while self._page_prefetch_queue:
            document, page, zoom, key = self._page_prefetch_queue.popleft()
            if document is not self.active_document or self._page_render_cache.contains(key):
                continue
            self._start_page_render(self._render_generation, page=page, zoom=zoom,
                                    cache_key=key, prefetch=True)
            return

    def _cancel_detail_render(self) -> None:
        self._detail_generation += 1
        self._detail_cancel.set()
        self._detail_timer.stop()

    def _schedule_detail_render(self, *args) -> None:
        if (not self._reader_image or not self._reader_area or not self.active_document
                or self._pinch_value is not None
                or self.zoom_percent <= DETAIL_ZOOM_THRESHOLD
                or self._displayed_zoom != self.zoom_percent or self._displayed_page != self.active_page):
            return
        self._cancel_detail_render()
        self._detail_timer.start(60)

    def _render_visible_details(self) -> None:
        label, area, document = self._reader_image, self._reader_area, self.active_document
        if (not label or not area or not document or not label.has_page_geometry
                or self._displayed_zoom != self.zoom_percent or self._displayed_page != self.active_page
                or not callable(getattr(document, "render_tiles", None))):
            return
        viewport = area.viewport()
        visible = QRect(label.mapFrom(viewport, QPoint(0, 0)), viewport.size()).intersected(label.rect())
        if visible.isEmpty():
            return
        size = label.base_display_size()
        visible = label.widget_rect_to_base_display(QRectF(visible)).intersected(
            QRectF(0, 0, size.width(), size.height())
        )
        rectangles = []
        for y in range(int(visible.top()) // DETAIL_TILE_SIZE * DETAIL_TILE_SIZE,
                       int(visible.bottom()) + 1, DETAIL_TILE_SIZE):
            for x in range(int(visible.left()) // DETAIL_TILE_SIZE * DETAIL_TILE_SIZE,
                           int(visible.right()) + 1, DETAIL_TILE_SIZE):
                rect = (x, y, min(DETAIL_TILE_SIZE, size.width() - x), min(DETAIL_TILE_SIZE, size.height() - y))
                if rect not in label._detail_tiles:
                    rectangles.append(rect)
                else:
                    label._detail_tiles.move_to_end(rect)
        if not rectangles:
            return
        self._detail_cancel = Event()
        task = DetailRenderTask(document, self.active_page, self.zoom_percent,
                                (label._page_width, label._page_height), rectangles,
                                self._detail_generation, self._detail_cancel)
        task.signals.tile.connect(self._on_detail_tile)
        task.signals.failed.connect(self._on_detail_failed)
        self._detail_pool.start(task)

    def _on_detail_tile(self, generation: int, rect, image) -> None:
        if generation == self._detail_generation and self._reader_image and not image.isNull():
            self._reader_image.set_detail_tile(rect, image)

    def _on_detail_failed(self, generation: int, message: str) -> None:
        if generation == self._detail_generation:
            self.statusBar().showMessage(f"High-resolution page detail couldn't be rendered: {message}", 8000)

    def _set_zoom(self, value: int, position=None, *, from_pinch: bool = False) -> None:
        if not from_pinch:
            self._cancel_pinch_zoom()
        target = max(MIN_READER_ZOOM, min(MAX_READER_ZOOM, value))
        if target == self.zoom_percent:
            return
        if self._mode_anchor:
            self._restore_mode_anchor(self._mode_transition, finish=True)
            self._mode_transition += 1
        self._capture_zoom_anchor(position)
        self.zoom_percent = target
        if hasattr(self, "zoom_combo"):
            self._sync_zoom_combo()
        if self._fullscreen_zoom_label:
            self._fullscreen_zoom_label.setText(f"{self.zoom_percent}%")
        self._render_current_page(keep_current=True)

    def _queue_pinch_zoom(self, factor: float, position) -> None:
        if self.current_page != "reader" or not self.active_document:
            return
        if not math.isfinite(factor) or factor <= 0:
            return
        if self._pinch_value is None:
            self._pinch_start_zoom = self.zoom_percent
            self._pinch_start_displayed_zoom = self._displayed_zoom or self.zoom_percent
            self._pinch_start_display_size = (
                self._reader_image.page_display_size() if self._reader_image else QSize()
            )
            self._pinch_previewed = False
            self._capture_zoom_anchor(position)
            self._cancel_detail_render()
            self._page_prefetch_timer.stop()
            self._page_prefetch_queue.clear()
        current = self._pinch_value if self._pinch_value is not None else self.zoom_percent
        self._pinch_value = max(MIN_READER_ZOOM, min(MAX_READER_ZOOM, current * factor))
        self._pinch_position = position
        # Preview at display refresh rate; defer PDF work until the gesture settles.
        if not self._pinch_render_timer.isActive():
            self._pinch_render_timer.start(PINCH_PREVIEW_INTERVAL_MS)
        self._pinch_end_timer.start(250)

    def _apply_pinch_zoom(self) -> None:
        self._pinch_render_timer.stop()
        if self._pinch_value is not None:
            self._preview_pinch_zoom()

    def _preview_pinch_zoom(self) -> None:
        if self._pinch_value is None:
            return
        target = max(MIN_READER_ZOOM, min(MAX_READER_ZOOM, round(self._pinch_value)))
        if target == self.zoom_percent:
            return
        if self._mode_anchor:
            self._restore_mode_anchor(self._mode_transition, finish=True)
            self._mode_transition += 1
        self._capture_zoom_anchor(self._pinch_position)
        self.zoom_percent = target
        if hasattr(self, "zoom_combo"):
            self._sync_zoom_combo()
        if self._fullscreen_zoom_label:
            self._fullscreen_zoom_label.setText(f"{target}%")

        label = self._reader_image
        pixmap = label.pixmap() if label else None
        if (label and pixmap and not pixmap.isNull()
                and self._displayed_page == self.active_page
                and self._pinch_start_display_size and not self._pinch_start_display_size.isEmpty()):
            base_zoom = max(1, self._pinch_start_displayed_zoom or self.zoom_percent)
            scale = target / base_zoom
            width = max(1, round(self._pinch_start_display_size.width() * scale))
            height = max(1, round(self._pinch_start_display_size.height() * scale))
            if width <= 16777215 and height <= 16777215:
                display_size = QSize(width, height)
                label.set_display_size(display_size)
                label.setFixedSize(display_size)
                self._displayed_zoom = target
                self._pinch_previewed = True
                if self._reader_area:
                    page_host = self._reader_area.widget()
                    if page_host:
                        page_host.adjustSize()
                    self._reader_area.updateGeometry()
                QTimer.singleShot(0, lambda: self._restore_zoom_anchor(keep=True))

    def _end_pinch_zoom(self) -> None:
        self._apply_pinch_zoom()
        changed = self._pinch_start_zoom is not None and self.zoom_percent != self._pinch_start_zoom
        previewed = self._pinch_previewed
        self._pinch_value = self._pinch_position = None
        self._pinch_start_zoom = None
        self._pinch_start_displayed_zoom = None
        self._pinch_start_display_size = None
        self._pinch_previewed = False
        if changed or previewed:
            # Reuse the page-render cache where possible, then sharpen the preview.
            self._render_current_page(keep_current=True)
        else:
            self._zoom_anchor = None
            self._schedule_detail_render()

    def _cancel_pinch_zoom(self) -> None:
        self._pinch_render_timer.stop()
        self._pinch_end_timer.stop()
        self._pinch_value = self._pinch_position = None
        self._pinch_start_zoom = None
        self._pinch_start_displayed_zoom = None
        self._pinch_start_display_size = None
        self._pinch_previewed = False

    def _sync_zoom_combo(self) -> None:
        text = f"{self.zoom_percent}%"
        blocked = self.zoom_combo.blockSignals(True)
        try:
            # Keep only the presets and the current custom value during gestures.
            presets = {f"{value}%" for value in READER_ZOOM_PRESETS}
            for i in range(self.zoom_combo.count() - 1, -1, -1):
                if self.zoom_combo.itemText(i) not in presets and self.zoom_combo.itemText(i) != text:
                    self.zoom_combo.removeItem(i)
            index = self.zoom_combo.findText(text)
            if index < 0:
                index = self.zoom_combo.count()
                for i in range(self.zoom_combo.count()):
                    if int(self.zoom_combo.itemText(i).rstrip("%")) > self.zoom_percent:
                        index = i
                        break
                self.zoom_combo.insertItem(index, text)
            self.zoom_combo.setCurrentIndex(index)
        finally:
            self.zoom_combo.blockSignals(blocked)

    def _capture_zoom_anchor(self, position=None) -> None:
        if self._zoom_anchor is not None or not self._reader_area or not self._reader_image:
            return
        pixmap = self._reader_image.pixmap()
        if not pixmap or pixmap.isNull():
            return
        viewport = self._reader_area.viewport()
        host = self._reader_area.widget()
        if not host:
            return
        point = viewport.rect().center()
        if position is not None:
            global_point = QPointF(position).toPoint()
            candidate = viewport.mapFromGlobal(global_point)
            if viewport.rect().contains(candidate):
                point = candidate
        center = host.mapFrom(viewport, point)
        page_width = max(1, host.width())
        page_height = max(1, host.height())
        self._zoom_anchor = (
            min(1.0, max(0.0, center.x() / page_width)),
            min(1.0, max(0.0, center.y() / page_height)),
            float(point.x()), float(point.y()),
        )

    def _restore_zoom_anchor(self, *, keep: bool = False) -> None:
        if self._zoom_anchor is None or not self._reader_area:
            return
        fraction_x, fraction_y, viewport_x, viewport_y = self._zoom_anchor
        host = self._reader_area.widget()
        if not host:
            self._zoom_anchor = None
            return
        self._reader_area.horizontalScrollBar().setValue(
            round(fraction_x * host.width() - viewport_x)
        )
        self._reader_area.verticalScrollBar().setValue(
            round(fraction_y * host.height() - viewport_y)
        )
        if not keep:
            self._zoom_anchor = None

    def _zoom_selected(self, text: str) -> None:
        if text.endswith("%"):
            try:
                self._set_zoom(int(text[:-1]))
            except ValueError:
                pass

    def _move_page(self, delta: int) -> None:
        if self.current_page != "reader" or not self.active_document:
            return
        page = max(1, min(self.page_total, self.active_page + delta))
        if page != self.active_page:
            self._set_page(page)

    def _rotate_current_page(self, delta: int) -> None:
        if (self.current_page != "reader" or not self.active_reference
                or not self._reader_image or delta not in {-90, 90}):
            return
        try:
            current = self.database.page_rotation(self.active_reference.id, self.active_page)
            rotation = self.database.save_page_rotation(
                self.active_reference.id, self.active_page, current + delta
            )
        except Exception as error:
            self.statusBar().showMessage(f"Page rotation couldn't be saved: {error}", 7000)
            return

        # Keep the point at the viewport centre anchored while the page's aspect
        # ratio changes. Reuse the cached raster and annotation coordinates.
        if self._displayed_page == self.active_page:
            self._capture_zoom_anchor()
            self._reader_image.set_page_rotation(rotation)
            self._reader_image.setFixedSize(self._reader_image.page_display_size())
            page_host = self._reader_area.widget() if self._reader_area else None
            if page_host:
                page_host.adjustSize()
            if self._reader_area:
                self._reader_area.updateGeometry()
            QTimer.singleShot(0, lambda: self._restore_zoom_anchor())

    def _jump_to_page(self) -> None:
        if hasattr(self, "page_input"):
            self._set_page(self.page_input.value())

    def _set_page(self, page: int) -> None:
        self._mode_transition += 1
        self._mode_anchor = None
        if not self.active_reference:
            return
        previous_page = self.active_page
        self._cancel_pinch_zoom()
        self._zoom_anchor = None
        self._search_target = None
        self.active_page = max(1, min(self.page_total, page))
        if self.active_page != previous_page:
            self._page_direction = 1 if self.active_page > previous_page else -1
        if self._study_panel:
            self._study_panel.set_current_page(self.active_page)
        try:
            self.database.save_progress(self.active_reference.id, self.active_page)
        except Exception as error:
            self.statusBar().showMessage(f"Reading position couldn't be saved: {error}", 6000)
        self._render_current_page(keep_current=True)

    def _open_reference(self, reference_id: int) -> None:
        if not self._flush_notes():
            return
        reference = self.database.get_reference(reference_id)
        if not reference:
            return
        if not reference.path.is_file():
            QMessageBox.warning(
                self,
                "PDF unavailable",
                "Reference Hub can't find this PDF. It may have been moved or deleted.\n\n"
                "Edit the reference to choose its new location, or remove the library entry.",
            )
            return
        try:
            document = PdfDocument(reference.path)
        except PdfError as error:
            if "password-protected" in str(error).lower():
                password, accepted = QInputDialog.getText(
                    self,
                    "Password required",
                    f"Enter the password for “{reference.title}”:",
                    QLineEdit.EchoMode.Password,
                )
                if not accepted:
                    return
                try:
                    document = PdfDocument(reference.path, password)
                except PdfError as password_error:
                    QMessageBox.warning(self, "Couldn't open PDF", str(password_error))
                    return
            else:
                QMessageBox.warning(self, "Couldn't open PDF", str(error))
                return

        if not self._flush_pdf_annotations():
            document.close()
            return
        self._release_document()
        self._notes_workspace = None
        self.active_reference = reference
        self.active_document = document
        document.set_managed_annotations(managed_ids(self.database, reference_id))
        self.page_total = document.page_count
        self.active_page = max(1, min(reference.last_page, self.page_total))
        self.database.mark_opened(reference_id)
        self.analytics.remember_page_count(reference_id, self.page_total)
        self.current_page = "reader"
        self._show_page()
        self._tracking_interact()
        self.statusBar().showMessage(f"Opened {reference.title}", 3500)
        self._queue_pdf_sync()

    def _close_reader(self) -> None:
        if not self._flush_notes():
            return
        if not self._flush_pdf_annotations():
            return
        self._exit_fullscreen()
        self._release_document()
        self.active_reference = None
        self.active_page = 1
        self.current_page = "library"
        self._show_page()

    def _release_document(self) -> None:
        self._cancel_pinch_zoom()
        self._cancel_detail_render()
        self._page_prefetch_timer.stop()
        self._page_prefetch_queue.clear()
        self._page_render_cache.clear()
        self._render_request_pending = False
        self._mode_transition += 1
        self._mode_anchor = None
        self._zoom_anchor = None
        try:
            self.reading_tracker.pause()
        except Exception as error:
            self.statusBar().showMessage(f"Reading activity couldn't be saved: {error}", 5000)
        if self._reader_splitter and self._split_notes and not self._split_notes.isHidden():
            sizes = self._reader_splitter.sizes()
            if len(sizes) == 2 and sum(sizes):
                self.analytics.set_setting("notes_split_ratio", str(sizes[0] / sum(sizes)))
        self._split_notes = None
        self._reader_splitter = None
        self._render_generation += 1
        if self._study_panel:
            self._study_panel.stop()
        self._study_panel = None
        self._search_target = None
        if self.active_reference and self.active_page >= 1:
            try:
                self.database.save_progress(self.active_reference.id, self.active_page)
            except Exception:
                pass
        if self.active_document:
            try:
                self.active_document.close()
            except Exception:
                pass
        self.active_document = None
        self._reader_image = None
        self._reader_area = None

    def _enter_fullscreen(self) -> None:
        if self._fullscreen_active or self.current_page != "reader" or not self.active_document:
            return
        self._capture_mode_anchor()
        self._fullscreen_was_maximized = self.isMaximized()
        self._fullscreen_active = True
        self._sidebar.hide()
        self._topbar.hide()
        self.statusBar().hide()
        if self._reader_title_bar:
            self._reader_title_bar.hide()
        if self._reader_toolbar:
            self._reader_toolbar.hide()
        if self._fullscreen_control:
            self._fullscreen_control.show()
        if self._fullscreen_zoom_label:
            self._fullscreen_zoom_label.setText(f"{self.zoom_percent}%")
        self.showFullScreen()
        self._queue_mode_restore()

    def _toggle_fullscreen(self) -> None:
        if self._fullscreen_active:
            self._exit_fullscreen()
        else:
            self._enter_fullscreen()

    def _exit_fullscreen(self) -> None:
        if not self._fullscreen_active:
            return
        self._capture_mode_anchor()
        self._fullscreen_active = False
        if self._fullscreen_control:
            self._fullscreen_control.hide()
        if self._reader_title_bar:
            self._reader_title_bar.show()
        if self._reader_toolbar:
            self._reader_toolbar.show()
        self._sidebar.show()
        self._topbar.show()
        self.statusBar().show()
        if self._fullscreen_was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self._queue_mode_restore()

    def _capture_mode_anchor(self) -> None:
        self._mode_transition += 1
        self._mode_anchor = None
        area, label = self._reader_area, self._reader_image
        if not area or not label or not label.has_page_geometry:
            return
        viewport = area.viewport()
        point = label.mapFrom(viewport, viewport.rect().center())
        size = label.page_display_size()
        if not size.isEmpty():
            self._mode_anchor = (label, min(1.0, max(0.0, point.x() / size.width())),
                                 min(1.0, max(0.0, point.y() / size.height())))

    def _queue_mode_restore(self) -> None:
        transition = self._mode_transition
        QTimer.singleShot(0, lambda: self._restore_mode_anchor(transition))
        QTimer.singleShot(120, lambda: self._restore_mode_anchor(transition, finish=True))

    def _restore_mode_anchor(self, transition: int, finish: bool = False) -> None:
        if transition != self._mode_transition or not self._mode_anchor:
            return
        label, fraction_x, fraction_y = self._mode_anchor
        area = self._reader_area
        if area and label is self._reader_image:
            viewport = area.viewport()
            size = label.page_display_size()
            point = label.mapTo(viewport, QPoint(round(fraction_x * size.width()),
                                                 round(fraction_y * size.height())))
            center = viewport.rect().center()
            horizontal, vertical = area.horizontalScrollBar(), area.verticalScrollBar()
            horizontal.setValue(horizontal.value() + point.x() - center.x())
            vertical.setValue(vertical.value() + point.y() - center.y())
        if finish:
            self._mode_anchor = None

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().keyPressEvent(event)

    def _add_reference(self) -> None:
        if self._fullscreen_active:
            self._exit_fullscreen()
        dialog = ReferenceDialog(self.database.categories(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.database.add_reference(dialog.title, dialog.file_path, dialog.category_id)
        except Exception as error:
            QMessageBox.warning(self, "Reference not added", str(error))
            return
        self.statusBar().showMessage("Reference added to your library", 3500)
        self.search_input.clear()
        self.current_page = "library"
        self.category_filter = None
        self._show_page()

    def _edit_reference(self, reference_id: int) -> None:
        reference = self.database.get_reference(reference_id)
        if not reference:
            return
        dialog = ReferenceDialog(self.database.categories(), self, reference)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        path_changed = dialog.file_path.expanduser().resolve() != Path(reference.file_path)
        if path_changed and self.active_reference and self.active_reference.id == reference_id:
            if not self._flush_pdf_annotations():
                return
        try:
            self.database.update_reference(
                reference_id, dialog.title, dialog.category_id, dialog.file_path
            )
        except Exception as error:
            QMessageBox.warning(self, "Changes not saved", str(error))
            return
        if self.active_reference and self.active_reference.id == reference_id:
            if path_changed:
                self._release_document()
                self.active_reference = None
                self.current_page = "library"
            else:
                self.active_reference = self.database.get_reference(reference_id)
        self._show_page()
        self.statusBar().showMessage("Reference details updated", 3000)

    def _remove_reference(self, reference_id: int) -> None:
        reference = self.database.get_reference(reference_id)
        if not reference:
            return
        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Icon.Question)
        confirm.setWindowTitle("Remove from library?")
        confirm.setText(f"Remove “{reference.title}” from Reference Hub?")
        confirm.setInformativeText("The original PDF file will stay in its current folder.")
        confirm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        confirm.button(QMessageBox.StandardButton.Yes).setText("Remove from library")
        confirm.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if confirm.exec() != QMessageBox.StandardButton.Yes:
            return
        if self.active_reference and self.active_reference.id == reference_id:
            if not self._flush_pdf_annotations():
                return
            if has_pending(self.database, reference_id):
                QMessageBox.warning(self, "Reference still has pending changes",
                                    "Save its PDF annotations before removing this reference.")
                return
            self._release_document()
            self.active_reference = None
            self.current_page = "library"
        if has_pending(self.database, reference_id):
            QMessageBox.warning(self, "Reference still has pending changes",
                                "Open this reference and save its PDF annotations before removing it.")
            return
        self.database.remove_reference(reference_id)
        self._show_page()
        self.statusBar().showMessage("Reference removed from library", 3000)

    def _add_category(self) -> None:
        name, accepted = QInputDialog.getText(self, "New subject", "Subject name:")
        if not accepted:
            return
        try:
            self.database.add_category(name)
            self._show_page()
            self.statusBar().showMessage("Subject created", 3000)
        except Exception as error:
            QMessageBox.warning(self, "Subject not created", str(error))

    def _rename_category(self, category_id: int, current_name: str) -> None:
        name, accepted = QInputDialog.getText(
            self, "Rename subject", "Subject name:", QLineEdit.EchoMode.Normal, current_name
        )
        if not accepted:
            return
        try:
            self.database.rename_category(category_id, name)
            if self.active_reference:
                self.active_reference = self.database.get_reference(self.active_reference.id)
            self._show_page()
            self.statusBar().showMessage("Subject renamed", 3000)
        except Exception as error:
            QMessageBox.warning(self, "Subject not renamed", str(error))

    def _remove_category(self, category_id: int) -> None:
        answer = QMessageBox.question(
            self,
            "Delete subject?",
            "Delete this subject? Only empty subjects can be removed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.database.remove_category(category_id)
            self._show_page()
            self.statusBar().showMessage("Subject deleted", 3000)
        except Exception as error:
            QMessageBox.information(self, "Subject still in use", str(error))

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if not self._flush_notes():
            event.ignore()
            return
        if not self._flush_pdf_annotations():
            event.ignore()
            return
        self._tracking_timer.stop()
        self._release_document()
        event.accept()
