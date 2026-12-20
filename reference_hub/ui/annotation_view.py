"""PDF page image widget with PDF-coordinate selection and annotation overlays."""

from __future__ import annotations

from collections.abc import Iterable
from collections import OrderedDict

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QToolTip

from reference_hub.services.pdf_service import PageTextGeometry, PdfWord
from reference_hub.services.highlight_geometry import uncovered_parts, visible_regions


ANNOTATION_TINTS = {
    "yellow": "#ffe36e",
    "green": "#79e2a5",
    "blue": "#78b8ff",
}


class AnnotationPageLabel(QLabel):
    """Keep the existing raster reader and add a selectable annotation overlay."""

    textSelected = Signal(str, object)
    textSelectionCleared = Signal()
    textSelectionUnavailable = Signal()
    areaSelected = Signal(object)
    noteActivated = Signal(int)
    penStrokeFinished = Signal(object)
    pinPlaced = Signal(object)
    eraseRequested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._page_width = 0.0
        self._page_height = 0.0
        self._words: tuple[PdfWord, ...] = ()
        self._text_lines: list[list[int]] = []
        self._word_line_ids: list[int] = []
        self._text_anchor: int | None = None
        self._annotations: list[object] = []
        self._visible_highlights: list = []
        self._display_size: QSize | None = None
        self._page_rotation = 0
        self._detail_tiles: OrderedDict[tuple[int, int, int, int], QPixmap] = OrderedDict()
        self._search_matches: list = []
        self._active_search_match: int | None = None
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
        self._index_text_lines()
        self.clear_selection()
        self.update()

    def set_display_size(self, size: QSize | None) -> None:
        """Use a virtual page size above normal zoom without allocating a full raster."""
        self._display_size = size
        self._detail_tiles.clear()
        self.update()

    def set_page_rotation(self, rotation: int) -> None:
        """Rotate the reader view clockwise without changing stored PDF coordinates."""
        normalized = int(rotation) % 360
        if normalized not in {0, 90, 180, 270}:
            raise ValueError("Page rotation must be a multiple of 90 degrees.")
        if normalized != self._page_rotation:
            self._page_rotation = normalized
            self.update()

    def base_display_size(self) -> QSize:
        """Page raster size before applying the reader-only rotation."""
        if self._display_size:
            return self._display_size
        pixmap = self.pixmap()
        return pixmap.size() if pixmap else QSize()

    def page_display_size(self) -> QSize:
        size = self.base_display_size()
        if self._page_rotation in {90, 270} and not size.isEmpty():
            return QSize(size.height(), size.width())
        return size

    def set_detail_tile(self, rect: tuple[int, int, int, int], image: QImage) -> None:
        self._detail_tiles[rect] = QPixmap.fromImage(image)
        self._detail_tiles.move_to_end(rect)
        while len(self._detail_tiles) > 48:
            self._detail_tiles.popitem(last=False)
        self.update(self._base_display_rect_to_widget(QRectF(*rect)).toAlignedRect())

    def set_annotations(self, annotations: Iterable[object]) -> None:
        self._annotations = list(annotations)
        self._visible_highlights = visible_regions([
            (getattr(annotation, "color", None) or "yellow",
             self._highlight_regions(getattr(annotation, "positions", []) or []))
            for annotation in self._annotations if getattr(annotation, "kind", "") == "highlight"
        ])
        self.update()

    def set_search_matches(self, matches: list, active: int | None = None) -> None:
        self._search_matches = matches
        self._active_search_match = active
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
        self._text_anchor = None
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
        self._text_anchor = None
        self._selected_rects = []
        self._selected_text = ""
        self._selection_mode = "text"
        self.textSelectionCleared.emit()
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
            if self._active_tool in {"select", "highlight"} and not self._is_area_selection():
                self.clear_selection()
                if not self._words and self.has_page_geometry:
                    QToolTip.showText(
                        event.globalPosition().toPoint(),
                        "This page has no selectable text layer. Scanned pages need OCR for text highlighting.",
                        self,
                    )
                    self.textSelectionUnavailable.emit()
                elif self._words:
                    self._text_anchor = self._word_at(self._pixel_point_to_page(event.position()))
                    if self._text_anchor is not None:
                        self._select_text_to(self._text_anchor)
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
        if self._text_anchor is not None:
            self._select_text_to(self._nearest_word(self._pixel_point_to_page(event.position())))
            event.accept()
            return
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
        if event.button() == Qt.MouseButton.LeftButton and self._text_anchor is not None:
            self._select_text_to(self._nearest_word(self._pixel_point_to_page(event.position())))
            self._text_anchor = None
            if self._selected_rects:
                self.textSelected.emit(self._selected_text, self.selected_rects)
            self.update()
            event.accept()
            return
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

        self._drag_start = None
        self._drag_end = None
        self._live_points = []
        self.update()
        event.accept()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        base = self.pixmap()
        base_size = self.base_display_size()
        if (base and not base.isNull() and base_size.width() > 0 and base_size.height() > 0
                and (self._display_size or self._page_rotation)):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            if self._page_rotation == 90:
                painter.translate(base_size.height(), 0)
                painter.rotate(90)
            elif self._page_rotation == 180:
                painter.translate(base_size.width(), base_size.height())
                painter.rotate(180)
            elif self._page_rotation == 270:
                painter.translate(0, base_size.width())
                painter.rotate(270)
            painter.drawPixmap(QRectF(0, 0, base_size.width(), base_size.height()), base,
                               QRectF(base.rect()))
            for rect, tile in self._detail_tiles.items():
                x, y, width, height = rect
                painter.drawPixmap(QRectF(x, y, width, height), tile, QRectF(tile.rect()))
            painter.end()
        else:
            super().paintEvent(event)
        if not self.has_page_geometry:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for index, positions in enumerate(self._search_matches):
            color = QColor("#ff963d" if index == self._active_search_match else "#ffe36e")
            color.setAlpha(155 if index == self._active_search_match else 85)
            for rect in self._highlight_regions(positions):
                painter.fillRect(self._page_rect_to_widget(rect), color)
        highlights = list(self._visible_highlights)
        if self._active_tool == "highlight" and self._selected_rects:
            covered = [rect for _, rect in highlights]
            for rect in self._highlight_regions(self._selected_rects):
                parts = uncovered_parts(rect, covered)
                highlights.extend((self._active_color, part) for part in parts)
                covered.extend(parts)
        for name, rect in highlights:
            color = QColor(ANNOTATION_TINTS.get(name, "#ffe36e"))
            color.setAlpha(100)
            painter.fillRect(self._page_rect_to_widget(rect), color)

        for annotation in self._annotations:
            kind = getattr(annotation, "kind", "")
            positions = getattr(annotation, "positions", []) or []
            if kind in {"underline", "strikeout"}:
                color = QColor(ANNOTATION_TINTS.get(getattr(annotation, "color", None), "#f18ea5"))
                color.setAlpha(235)
                painter.setPen(QPen(color, 2.0))
                for rect in positions:
                    mapped = self._page_rect_to_widget(rect)
                    y = mapped.center().y() if kind == "strikeout" else mapped.bottom() - 1
                    painter.drawLine(QPointF(mapped.left(), y), QPointF(mapped.right(), y))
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

        for rect in self._highlight_regions(self._selected_rects if self._active_tool != "highlight" else []):
            mapped = self._page_rect_to_widget(rect)
            tint = QColor(ANNOTATION_TINTS.get(self._active_color, "#ffe36e")
                          if self._active_tool == "highlight" else "#6f91ff")
            tint.setAlpha(100 if self._active_tool == "highlight" else 72)
            painter.fillRect(mapped, tint)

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

    def _page_rect_to_widget(self, rect: tuple[float, float, float, float]) -> QRectF:
        base_size = self.base_display_size()
        if base_size.isEmpty() or not self.has_page_geometry:
            return QRectF()
        sx = base_size.width() / self._page_width
        sy = base_size.height() / self._page_height
        x0, y0, x1, y1 = rect
        return self._base_display_rect_to_widget(
            QRectF(x0 * sx, y0 * sy, (x1 - x0) * sx, (y1 - y0) * sy)
        )

    def _base_display_rect_to_widget(self, rect: QRectF) -> QRectF:
        corners = [
            self._base_display_point_to_widget(rect.left(), rect.top()),
            self._base_display_point_to_widget(rect.right(), rect.top()),
            self._base_display_point_to_widget(rect.left(), rect.bottom()),
            self._base_display_point_to_widget(rect.right(), rect.bottom()),
        ]
        xs = [point.x() for point in corners]
        ys = [point.y() for point in corners]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def _pixel_rect_to_page(self, rect: QRectF) -> tuple[float, float, float, float]:
        size = self.page_display_size()
        if size.isEmpty() or not self.has_page_geometry:
            return (0.0, 0.0, 0.0, 0.0)
        points = [
            self._pixel_point_to_page(QPointF(rect.left(), rect.top())),
            self._pixel_point_to_page(QPointF(rect.right(), rect.top())),
            self._pixel_point_to_page(QPointF(rect.left(), rect.bottom())),
            self._pixel_point_to_page(QPointF(rect.right(), rect.bottom())),
        ]
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        return (min(xs), min(ys), max(xs), max(ys))

    def _pixel_point_to_page(self, point: QPointF) -> tuple[float, float]:
        size = self.page_display_size()
        base_size = self.base_display_size()
        if size.isEmpty() or base_size.isEmpty() or not self.has_page_geometry:
            return (0.0, 0.0)
        view_x, view_y = point.x(), point.y()
        if self._page_rotation == 90:
            base_x, base_y = view_y, base_size.height() - view_x
        elif self._page_rotation == 180:
            base_x, base_y = base_size.width() - view_x, base_size.height() - view_y
        elif self._page_rotation == 270:
            base_x, base_y = base_size.width() - view_y, view_x
        else:
            base_x, base_y = view_x, view_y
        x = max(0.0, min(self._page_width, base_x * self._page_width / base_size.width()))
        y = max(0.0, min(self._page_height, base_y * self._page_height / base_size.height()))
        return (x, y)

    def _page_point_to_widget(self, point: tuple[float, float]) -> QPointF:
        base_size = self.base_display_size()
        if base_size.isEmpty() or not self.has_page_geometry:
            return QPointF()
        return self._base_display_point_to_widget(
            point[0] * base_size.width() / self._page_width,
            point[1] * base_size.height() / self._page_height,
        )

    def _base_display_point_to_widget(self, x: float, y: float) -> QPointF:
        size = self.base_display_size()
        if self._page_rotation == 90:
            return QPointF(size.height() - y, x)
        if self._page_rotation == 180:
            return QPointF(size.width() - x, size.height() - y)
        if self._page_rotation == 270:
            return QPointF(y, size.width() - x)
        return QPointF(x, y)

    def widget_rect_to_base_display(self, rect: QRectF) -> QRectF:
        """Convert a visible widget rectangle to the unrotated raster coordinate space."""
        size = self.base_display_size()
        if size.isEmpty():
            return QRectF()

        def inverse(x: float, y: float) -> QPointF:
            if self._page_rotation == 90:
                return QPointF(y, size.height() - x)
            if self._page_rotation == 180:
                return QPointF(size.width() - x, size.height() - y)
            if self._page_rotation == 270:
                return QPointF(size.width() - y, x)
            return QPointF(x, y)

        corners = [
            inverse(rect.left(), rect.top()), inverse(rect.right(), rect.top()),
            inverse(rect.left(), rect.bottom()), inverse(rect.right(), rect.bottom()),
        ]
        xs = [point.x() for point in corners]
        ys = [point.y() for point in corners]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def _page_scale(self) -> float:
        size = self.base_display_size()
        if size.isEmpty() or not self.has_page_geometry:
            return 1.0
        return (size.width() / self._page_width + size.height() / self._page_height) / 2

    def _drag_pixel_rect(self) -> QRectF | None:
        if self._drag_start is None or self._drag_end is None:
            return None
        rect = QRectF(self._drag_start, self._drag_end).normalized()
        return rect if rect.width() >= 4 and rect.height() >= 4 else None

    def _is_area_selection(self) -> bool:
        return self._active_tool == "area" or self._selection_mode == "area"

    def _uses_rectangle_gesture(self) -> bool:
        return self._is_area_selection()

    def _drag_preview_rect(self) -> QRectF | None:
        if not self._uses_rectangle_gesture():
            return None
        return self._drag_pixel_rect()

    @staticmethod
    def _word_rect(word: PdfWord) -> tuple[float, float, float, float]:
        return (word.x0, word.y0, word.x1, word.y1)

    @staticmethod
    def _highlight_regions(rects: Iterable[tuple[float, float, float, float]]) -> list[tuple[float, float, float, float]]:
        """Join neighboring word boxes on one line for a continuous highlight."""
        regions: list[tuple[float, float, float, float]] = []
        for x0, y0, x1, y1 in rects:
            if regions:
                left, top, right, bottom = regions[-1]
                height = max(bottom - top, y1 - y0, 1.0)
                center_delta = abs((top + bottom - y0 - y1) / 2)
                gap = x0 - right
                if center_delta <= height * 0.35 and -height * 0.3 <= gap <= max(3.0, height * 0.65):
                    regions[-1] = (min(left, x0), min(top, y0), max(right, x1), max(bottom, y1))
                    continue
            regions.append((x0, y0, x1, y1))
        return regions

    def _index_text_lines(self) -> None:
        """Keep extraction order and identify line breaks for cursor selection."""
        self._text_lines = []
        self._word_line_ids = []
        for index, word in enumerate(self._words):
            new_line = not self._text_lines
            if not new_line:
                previous = self._words[self._text_lines[-1][-1]]
                height = max(word.y1 - word.y0, previous.y1 - previous.y0, 1.0)
                center_delta = abs((word.y0 + word.y1 - previous.y0 - previous.y1) / 2)
                new_line = (center_delta > height * 0.48 or word.x0 < previous.x0
                            or word.x0 - previous.x1 > max(24.0, height * 3))
            if new_line:
                self._text_lines.append([])
            self._text_lines[-1].append(index)
            self._word_line_ids.append(len(self._text_lines) - 1)

    @staticmethod
    def _distance_to_word(point: tuple[float, float], word: PdfWord) -> float:
        x, y = point
        dx = max(word.x0 - x, 0.0, x - word.x1)
        dy = max(word.y0 - y, 0.0, y - word.y1)
        return dx * dx + dy * dy

    def _word_at(self, point: tuple[float, float]) -> int | None:
        """Start selection only on text, with a small tolerance at glyph edges."""
        if not self._words:
            return None
        index = min(range(len(self._words)), key=lambda i: self._distance_to_word(point, self._words[i]))
        return index if self._distance_to_word(point, self._words[index]) <= 4.0 else None

    def _nearest_word(self, point: tuple[float, float]) -> int | None:
        if not self._text_lines:
            return None
        x, y = point
        lines = []
        for line in self._text_lines:
            words = [self._words[index] for index in line]
            top = min(word.y0 for word in words)
            bottom = max(word.y1 for word in words)
            left = min(word.x0 for word in words)
            right = max(word.x1 for word in words)
            lines.append((abs(y - (top + bottom) / 2), max(left - x, 0.0, x - right),
                          max(bottom - top, 1.0), line))
        closest_y = min(line[0] for line in lines)
        candidates = [line for line in lines if line[0] <= closest_y + max(2.0, line[2] * 0.2)]
        line = min(candidates, key=lambda item: (item[1], item[0]))[3]
        return min(line, key=lambda i: self._distance_to_word(point, self._words[i]))

    def _select_text_to(self, index: int | None) -> None:
        if self._text_anchor is None or index is None:
            return
        first, last = sorted((self._text_anchor, index))
        lines: list[list[str]] = []
        previous_line = None
        self._selected_rects = []
        for i in range(first, last + 1):
            line_id = self._word_line_ids[i]
            if line_id != previous_line:
                lines.append([])
                previous_line = line_id
            word = self._words[i]
            lines[-1].append(word.text)
            self._selected_rects.append(self._word_rect(word))
        self._selected_text = "\n".join(" ".join(line) for line in lines)
        self.update()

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
