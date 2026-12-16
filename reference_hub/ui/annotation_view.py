"""PDF page image widget with PDF-coordinate selection and annotation overlays."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPen, QWheelEvent
from PySide6.QtWidgets import QLabel

from reference_hub.services.pdf_service import PageTextGeometry, PdfWord


ANNOTATION_TINTS = {
    "yellow": "#ffe36e",
    "green": "#79e2a5",
    "blue": "#78b8ff",
}


class AnnotationPageLabel(QLabel):
    """Keep the existing raster reader and add a selectable annotation overlay."""

    textSelected = Signal(str, object)
    areaSelected = Signal(object)
    noteActivated = Signal(int)
    penStrokeFinished = Signal(object)
    pinPlaced = Signal(object)
    eraseRequested = Signal(object)
    zoomRequested = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._page_width = 0.0
        self._page_height = 0.0
        self._words: tuple[PdfWord, ...] = ()
        self._annotations: list[object] = []
        self._selection_mode = "text"
        self._drag_start: QPointF | None = None
        self._drag_end: QPointF | None = None
        self._selected_rects: list[tuple[float, float, float, float]] = []
        self._selected_text = ""
        self._active_tool = "select"
        self._active_color = "yellow"
        self._live_points: list[QPointF] = []
        self.setMouseTracking(True)

    @property
    def selected_text(self) -> str:
        return self._selected_text

    @property
    def selected_rects(self) -> list[tuple[float, float, float, float]]:
        return list(self._selected_rects)

    @property
    def has_page_geometry(self) -> bool:
        return self._page_width > 0 and self._page_height > 0

    def set_page_geometry(self, geometry: PageTextGeometry | None) -> None:
        self._page_width = geometry.width if geometry else 0.0
        self._page_height = geometry.height if geometry else 0.0
        self._words = geometry.words if geometry else ()
        self.clear_selection()
        self.update()

    def set_annotations(self, annotations: Iterable[object]) -> None:
        self._annotations = list(annotations)
        self.update()

    def set_area_selection_mode(self) -> None:
        self.clear_selection()
        self._selection_mode = "area"
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_active_tool(self, tool: str, color: str | None = None) -> None:
        if tool not in {"select", "highlight", "area", "pen", "eraser", "pin"}:
            raise ValueError(f"Unsupported PDF tool: {tool}")
        self._active_tool = tool
        if color:
            self._active_color = color
        self._selection_mode = "text"
        self._drag_start = None
        self._drag_end = None
        self._live_points = []
        self._update_cursor()
        self.update()

    def _update_cursor(self) -> None:
        cursor = {
            "select": Qt.CursorShape.IBeamCursor if self._words else Qt.CursorShape.ArrowCursor,
            "highlight": Qt.CursorShape.IBeamCursor if self._words else Qt.CursorShape.ArrowCursor,
            "area": Qt.CursorShape.CrossCursor,
            "pen": Qt.CursorShape.CrossCursor,
            "eraser": Qt.CursorShape.CrossCursor,
            "pin": Qt.CursorShape.PointingHandCursor,
        }[self._active_tool]
        self.setCursor(cursor)

    def clear_selection(self) -> None:
        self._drag_start = None
        self._drag_end = None
        self._selected_rects = []
        self._selected_text = ""
        self._selection_mode = "text"
        self._update_cursor()
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            if self._selection_mode == "text" and self._active_tool in {"select", "highlight", "area"}:
                annotation_id = self._note_at(event.position())
                if annotation_id is not None:
                    self.noteActivated.emit(annotation_id)
                    event.accept()
                    return
            if self._active_tool == "pin" and self._selection_mode != "area":
                self.pinPlaced.emit(self._pixel_point_to_page(event.position()))
                event.accept()
                return
            self._drag_start = event.position()
            if self._uses_rectangle_gesture():
                self._drag_end = event.position()
            else:
                self._drag_end = None
            self._live_points = (
                [event.position()]
                if self._active_tool in {"pen", "eraser"} and self._selection_mode != "area"
                else []
            )
            self._selected_rects = []
            self._selected_text = ""
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._drag_start is not None:
            if self._uses_rectangle_gesture():
                self._drag_end = event.position()
            elif self._active_tool in {"pen", "eraser"} and self._selection_mode != "area":
                if not self._live_points or (self._live_points[-1] - event.position()).manhattanLength() >= 2:
                    self._live_points.append(event.position())
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() != Qt.MouseButton.LeftButton or self._drag_start is None:
            super().mouseReleaseEvent(event)
            return
        if self._uses_rectangle_gesture():
            self._drag_end = event.position()

        if self._is_area_selection():
            pixel_rect = self._drag_pixel_rect()
            self._drag_start = None
            self._drag_end = None
            if self._active_tool != "area":
                self._selection_mode = "text"
            if pixel_rect is not None:
                page_rect = self._pixel_rect_to_page(pixel_rect)
                self._selected_rects = [page_rect]
                self.areaSelected.emit(page_rect)
            self._live_points = []
            self._update_cursor()
            self.update()
            event.accept()
            return

        if self._active_tool in {"pen", "eraser"}:
            if len(self._live_points) == 1 and self._live_points[0] != event.position():
                self._live_points.append(event.position())
            points = [self._pixel_point_to_page(point) for point in self._live_points]
            tool = self._active_tool
            self._drag_start = None
            self._drag_end = None
            self._live_points = []
            if len(points) >= 2:
                if tool == "pen":
                    self.penStrokeFinished.emit(points)
                else:
                    self.eraseRequested.emit(points)
            self.update()
            event.accept()
            return

        pixel_rect = self._drag_pixel_rect()
        self._drag_start = None
        self._drag_end = None
        self._live_points = []
        if pixel_rect is None or pixel_rect.width() < 4 or pixel_rect.height() < 4:
            self._selection_mode = "text"
            self._update_cursor()
            self.update()
            event.accept()
            return
        page_rect = self._pixel_rect_to_page(pixel_rect)
        selected = [word for word in self._words if self._intersects(page_rect, self._word_rect(word))]
        if selected:
            self._selected_text, self._selected_rects = self._line_selection(selected)
            self.textSelected.emit(self._selected_text, self.selected_rects)
        self.update()
        event.accept()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().paintEvent(event)
        if not self.has_page_geometry:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for annotation in self._annotations:
            kind = getattr(annotation, "kind", "")
            positions = getattr(annotation, "positions", []) or []
            if kind == "highlight":
                color = QColor(ANNOTATION_TINTS.get(getattr(annotation, "color", None), "#ffe36e"))
                color.setAlpha(100)
                painter.setPen(QPen(color.darker(118), 1))
                painter.setBrush(color)
                for rect in positions:
                    painter.drawRoundedRect(self._page_rect_to_widget(rect), 2.0, 2.0)
            elif kind == "underline":
                color = QColor(ANNOTATION_TINTS.get(getattr(annotation, "color", None), "#f18ea5"))
                color.setAlpha(235)
                painter.setPen(QPen(color, 2.0))
                for rect in positions:
                    mapped = self._page_rect_to_widget(rect)
                    painter.drawLine(QPointF(mapped.left(), mapped.bottom() - 1), QPointF(mapped.right(), mapped.bottom() - 1))
            elif kind == "pen":
                points = getattr(annotation, "stroke_points", []) or []
                if len(points) >= 2:
                    color = QColor(ANNOTATION_TINTS.get(getattr(annotation, "color", None), "#ffe36e"))
                    painter.setPen(QPen(color, self._page_scale() * 1.7, Qt.PenStyle.SolidLine,
                                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    path = QPainterPath(self._page_point_to_widget(points[0]))
                    for point in points[1:]:
                        path.lineTo(self._page_point_to_widget(point))
                    painter.drawPath(path)
            elif kind in {"text_note", "area_note", "page_note", "pin_note"}:
                if kind == "area_note":
                    color = QColor("#52d6bd")
                    color.setAlpha(200)
                    painter.setPen(QPen(color, 1.5, Qt.PenStyle.DashLine))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    for rect in positions:
                        painter.drawRoundedRect(self._page_rect_to_widget(rect), 3.0, 3.0)
                marker = self._marker_position(annotation)
                if marker is not None:
                    painter.setPen(QPen(QColor("#111925"), 1.5))
                    marker_color = "#f3bd75" if kind == "page_note" else "#f18ea5" if kind == "pin_note" else "#72d8c2"
                    painter.setBrush(QColor(marker_color))
                    painter.drawEllipse(marker, 6.5, 6.5)
                    painter.setPen(QPen(QColor("#111925"), 1.3))
                    painter.drawLine(QPointF(marker.x() - 2, marker.y()), QPointF(marker.x() + 2, marker.y()))
                    painter.drawLine(QPointF(marker.x() - 2, marker.y() + 2), QPointF(marker.x() + 2, marker.y() + 2))

        for rect in self._selected_rects:
            mapped = self._page_rect_to_widget(rect)
            tint = QColor("#6f91ff")
            tint.setAlpha(72)
            painter.setPen(QPen(QColor("#5175e6"), 1.0, Qt.PenStyle.DashLine))
            painter.setBrush(tint)
            painter.drawRect(mapped)

        drag = self._drag_preview_rect()
        if drag is not None:
            tint = QColor("#88a7ff")
            tint.setAlpha(52)
            painter.setPen(QPen(QColor("#6e8fe9"), 1.0, Qt.PenStyle.DashLine))
            painter.setBrush(tint)
            painter.drawRect(drag)
        if len(self._live_points) >= 2 and self._active_tool in {"pen", "eraser"}:
            preview = QPainterPath(self._live_points[0])
            for point in self._live_points[1:]:
                preview.lineTo(point)
            color = ANNOTATION_TINTS.get(self._active_color, "#ffe36e") if self._active_tool == "pen" else "#f18ea5"
            painter.setPen(QPen(QColor(color), 2.0, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(preview)
        painter.end()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt override
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoomRequested.emit(10 if delta > 0 else -10)
            event.accept()
            return
        super().wheelEvent(event)

    def _page_rect_to_widget(self, rect: tuple[float, float, float, float]) -> QRectF:
        pixmap = self.pixmap()
        if not pixmap or not self.has_page_geometry:
            return QRectF()
        sx = pixmap.width() / self._page_width
        sy = pixmap.height() / self._page_height
        x0, y0, x1, y1 = rect
        return QRectF(x0 * sx, y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy)

    def _pixel_rect_to_page(self, rect: QRectF) -> tuple[float, float, float, float]:
        pixmap = self.pixmap()
        if not pixmap or not self.has_page_geometry:
            return (0.0, 0.0, 0.0, 0.0)
        sx = self._page_width / pixmap.width()
        sy = self._page_height / pixmap.height()
        left = max(0.0, min(self._page_width, rect.left() * sx))
        top = max(0.0, min(self._page_height, rect.top() * sy))
        right = max(0.0, min(self._page_width, rect.right() * sx))
        bottom = max(0.0, min(self._page_height, rect.bottom() * sy))
        return (min(left, right), min(top, bottom), max(left, right), max(top, bottom))

    def _pixel_point_to_page(self, point: QPointF) -> tuple[float, float]:
        pixmap = self.pixmap()
        if not pixmap or not self.has_page_geometry:
            return (0.0, 0.0)
        x = max(0.0, min(self._page_width, point.x() * self._page_width / pixmap.width()))
        y = max(0.0, min(self._page_height, point.y() * self._page_height / pixmap.height()))
        return (x, y)

    def _page_point_to_widget(self, point: tuple[float, float]) -> QPointF:
        pixmap = self.pixmap()
        if not pixmap or not self.has_page_geometry:
            return QPointF()
        return QPointF(point[0] * pixmap.width() / self._page_width,
                       point[1] * pixmap.height() / self._page_height)

    def _page_scale(self) -> float:
        pixmap = self.pixmap()
        if not pixmap or not self.has_page_geometry:
            return 1.0
        return (pixmap.width() / self._page_width + pixmap.height() / self._page_height) / 2

    def _drag_pixel_rect(self) -> QRectF | None:
        if self._drag_start is None or self._drag_end is None:
            return None
        rect = QRectF(self._drag_start, self._drag_end).normalized()
        return rect if rect.width() >= 4 and rect.height() >= 4 else None

    def _is_area_selection(self) -> bool:
        return self._active_tool == "area" or self._selection_mode == "area"

    def _uses_rectangle_gesture(self) -> bool:
        return self._active_tool in {"select", "highlight", "area"} or self._selection_mode == "area"

    def _drag_preview_rect(self) -> QRectF | None:
        if not self._uses_rectangle_gesture():
            return None
        return self._drag_pixel_rect()

    @staticmethod
    def _word_rect(word: PdfWord) -> tuple[float, float, float, float]:
        return (word.x0, word.y0, word.x1, word.y1)

    @staticmethod
    def _intersects(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
        return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]

    @staticmethod
    def _line_selection(words: list[PdfWord]) -> tuple[str, list[tuple[float, float, float, float]]]:
        ordered = sorted(words, key=lambda word: ((word.y0 + word.y1) / 2, word.x0))
        lines: list[list[PdfWord]] = []
        for word in ordered:
            center = (word.y0 + word.y1) / 2
            height = word.y1 - word.y0
            line = next(
                (
                    candidate
                    for candidate in lines
                    if abs(center - sum((item.y0 + item.y1) / 2 for item in candidate) / len(candidate))
                    <= max(height, max(item.y1 - item.y0 for item in candidate)) * 0.48
                ),
                None,
            )
            if line is None:
                lines.append([word])
            else:
                line.append(word)
        lines.sort(key=lambda line: min(item.y0 for item in line))
        word_rects: list[tuple[float, float, float, float]] = []
        text_lines: list[str] = []
        for line in lines:
            line.sort(key=lambda word: word.x0)
            word_rects.extend(AnnotationPageLabel._word_rect(word) for word in line)
            text_lines.append(" ".join(word.text for word in line))
        return "\n".join(text_lines), word_rects

    def _marker_position(self, annotation: object) -> QPointF | None:
        if not self.has_page_geometry:
            return None
        kind = getattr(annotation, "kind", "")
        positions = getattr(annotation, "positions", []) or []
        if kind == "page_note":
            index = sum(
                1 for item in self._annotations
                if getattr(item, "kind", "") == "page_note" and getattr(item, "id", 0) < getattr(annotation, "id", 0)
            )
            page_x = max(12.0, self._page_width - 18.0)
            page_y = 20.0 + (index % 8) * 18.0
        elif positions:
            bounds = positions[0]
            page_x = min(self._page_width - 8.0, max(8.0, bounds[2]))
            page_y = min(self._page_height - 8.0, max(8.0, bounds[1]))
        else:
            return None
        marker = self._page_rect_to_widget((page_x - 0.1, page_y - 0.1, page_x + 0.1, page_y + 0.1))
        return QPointF(marker.center())

    def _note_at(self, point: QPointF) -> int | None:
        candidates = []
        for annotation in self._annotations:
            if getattr(annotation, "kind", "") not in {"text_note", "page_note", "area_note", "pin_note"}:
                continue
            marker = self._marker_position(annotation)
            if marker is not None:
                distance = ((marker.x() - point.x()) ** 2 + (marker.y() - point.y()) ** 2) ** 0.5
                if distance <= 12:
                    candidates.append((distance, int(getattr(annotation, "id"))))
        return min(candidates)[1] if candidates else None
