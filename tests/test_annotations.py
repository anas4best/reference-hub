from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QEventLoop, QPointF, QRect, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from reference_hub.database import LibraryDatabase
from reference_hub.services.pdf_service import PageTextGeometry, PdfDocument, PdfWord, engine_available
from reference_hub.services.highlight_geometry import subtract_rect, visible_regions
import reference_hub.services.pdf_service as pdf_service
from reference_hub.ui.annotation_view import AnnotationPageLabel
import reference_hub.ui.main_window as main_window


@pytest.fixture(scope="session")
def annotation_qapp():
    application = QApplication.instance() or QApplication([])
    yield application
    application.quit()


def make_pdf(path: Path, pages: list[tuple[int, int, bytes]] | None = None) -> Path:
    """Write a small valid three-page PDF with portrait and landscape pages."""
    pages = pages or [
        (300, 400, b"BT /F1 18 Tf 40 330 Td (State-space representation for control design) Tj ET"),
        (500, 300, b"BT /F1 18 Tf 40 230 Td (Landscape diagram and transfer function) Tj ET"),
        (300, 400, b"BT /F1 16 Tf 40 320 Td (Page three engineering notes) Tj ET"),
    ]
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    page_ids = []
    for index, (width, height, content) in enumerate(pages):
        page_id = 4 + index * 2
        stream_id = page_id + 1
        page_ids.append(page_id)
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>"
            ).encode("ascii")
        )
        objects.append(
            f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
            + content
            + b"\nendstream"
        )
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("ascii")
    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(data))
        data.extend(f"{index} 0 obj\n".encode("ascii"))
        data.extend(body)
        data.extend(b"\nendobj\n")
    xref_offset = len(data)
    data.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    data.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    data.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def send_drag(widget: AnnotationPageLabel, start: QPointF, end: QPointF, app: QApplication) -> None:
    def send(event_type, local, button, buttons) -> None:
        global_pos = QPointF(widget.mapToGlobal(local.toPoint()))
        event = QMouseEvent(
            event_type,
            local,
            global_pos,
            button,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(widget, event)

    send(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    send(QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    send(QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    app.processEvents()


def wait_for_render(window: main_window.MainWindow, app: QApplication, expected_page: int) -> None:
    loop = QEventLoop()
    poll = QTimer()
    timeout = QTimer()
    done = {"value": False}

    def check() -> None:
        label = window._reader_image
        pixmap = label.pixmap() if label else None
        if (
            not window._render_job_active
            and window.active_page == expected_page
            and pixmap is not None
            and not pixmap.isNull()
            and label.has_page_geometry
        ):
            done["value"] = True
            loop.quit()

    poll.timeout.connect(check)
    poll.start(10)
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(8_000)
    loop.exec()
    poll.stop()
    timeout.stop()
    app.processEvents()
    assert done["value"], f"page {expected_page} was not rendered with geometry"


def render_label(label: AnnotationPageLabel) -> QImage:
    image = QImage(label.size(), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    label.render(image)
    return image


@pytest.mark.skipif(not engine_available() or pdf_service.fitz is None, reason="PyMuPDF required")
def test_highlight_autosave_keeps_displayed_page(tmp_path, monkeypatch, annotation_qapp):
    source = make_pdf(tmp_path / "Flicker.pdf", [
        (600, 850, b"BT /F1 18 Tf 40 780 Td (State space representation) Tj "
         b"0 -28 Td (Control system model) Tj ET")
    ])
    db = LibraryDatabase(tmp_path / "library.sqlite3")
    ref = db.add_reference("Study", source, db.categories()[0]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db.path))
    window = main_window.MainWindow()
    window.show()
    window._open_reference(ref)
    try:
        wait_for_render(window, annotation_qapp, 1)
        assert window._pdf_sync.flush(ref)
        for zoom in (100, 150, 300):
            window._set_zoom(zoom)
            wait_for_render(window, annotation_qapp, 1)
            label = window._reader_image
            words = window.active_document.text_geometry(1).words
            assert len(words) == 6
            render_calls = []
            original_render = window._render_current_page
            monkeypatch.setattr(window, "_render_current_page", lambda **kw: render_calls.append(kw))
            key = label.pixmap().cacheKey()
            bar = window._reader_area.verticalScrollBar()
            bar.setValue(bar.maximum() // 2)
            scroll = bar.value()
            window._set_annotation_tool("highlight")
            def center(index):
                word = words[index]
                return label._page_point_to_widget(((word.x0 + word.x1) / 2, (word.y0 + word.y1) / 2))
            for first, last in ((0, 0), (0, 2), (2, 5), (0, 0)):
                send_drag(label, center(first), center(last), annotation_qapp)
                assert window._pdf_sync.flush(ref)
                annotation_qapp.processEvents()
                assert not render_calls
                assert label.pixmap().cacheKey() == key and label.has_page_geometry
                assert window.active_page == 1 and window.zoom_percent == zoom
                assert bar.value() == scroll
                assert label._visible_highlights
            window._set_annotation_tool("select")
            send_drag(label, center(3), center(5), annotation_qapp)
            selection = label.selected_text
            assert selection
            window._retry_pdf_sync()
            assert window._pdf_sync.flush(ref)
            annotation_qapp.processEvents()
            assert label.selected_text == selection
            assert label.pixmap().cacheKey() == key and not render_calls
            monkeypatch.setattr(window, "_render_current_page", original_render)
    finally:
        window.close()
        window._render_pool.waitForDone(8000)


def test_highlight_geometry_never_paints_an_overlap_twice() -> None:
    assert subtract_rect((0, 0, 10, 10), (2, 2, 8, 8)) == [
        (0, 0, 10, 2), (0, 8, 10, 10), (0, 2, 2, 8), (8, 2, 10, 8)
    ]
    regions = visible_regions([
        ("yellow", [(0, 0, 10, 10)]),
        ("green", [(5, 0, 15, 10)]),
        ("green", [(5, 0, 15, 10)]),
    ])
    assert sorted(regions) == [("green", (5, 0, 15, 10)), ("yellow", (0, 0, 5, 10))]
    for index, (_, (x0, y0, x1, y1)) in enumerate(regions):
        for _, (a0, b0, a1, b1) in regions[index + 1:]:
            assert min(x1, a1) <= max(x0, a0) or min(y1, b1) <= max(y0, b0)


def test_repeated_highlights_do_not_darken_real_pdf(tmp_path: Path, monkeypatch, annotation_qapp) -> None:
    source = make_pdf(tmp_path / "Study.pdf", [
        (300, 400, b"BT /F1 18 Tf 40 330 Td (State space representation) Tj 0 -24 Td (Control system model) Tj ET"),
        (300, 400, b"BT /F1 18 Tf 40 330 Td (Second page) Tj ET"),
    ])
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    reference_id = database.add_reference("Study", source, database.categories()[0]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(database_path))
    window = main_window.MainWindow()
    window.show()
    try:
        window._open_reference(reference_id)
        wait_for_render(window, annotation_qapp, 1)
        window._set_annotation_tool("highlight")
        label = window._reader_image
        words = window.active_document.text_geometry(1).words
        assert [word.text for word in words] == ["State", "space", "representation", "Control", "system", "model"]

        def center(word):
            return label._page_point_to_widget(((word.x0 + word.x1) / 2, (word.y0 + word.y1) / 2))

        def select(first, last):
            send_drag(label, center(words[first]), center(words[last]), annotation_qapp)

        select(0, 0)
        assert len(database.list_annotations(reference_id, 1)) == 1
        baseline = render_label(label)
        for _ in range(4):
            select(0, 0)
            assert len(database.list_annotations(reference_id, 1)) == 1
            assert render_label(label) == baseline

        # Legacy duplicate layers must also render exactly once.
        saved = database.list_annotations(reference_id, 1)[0]
        label.set_annotations([saved, saved])
        assert render_label(label) == baseline
        label.set_annotations([saved])

        window._set_annotation_color("green")
        select(0, 0)
        assert len(database.list_annotations(reference_id, 1)) == 1
        assert render_label(label) == baseline
        select(0, 2)
        select(1, 5)
        highlights = database.list_annotations(reference_id, 1)
        assert len(highlights) == 3
        assert [item.color for item in highlights] == ["yellow", "green", "green"]
        for index, item in enumerate(highlights):
            for other in highlights[index + 1:]:
                for a in item.positions:
                    for b in other.positions:
                        assert min(a[2], b[2]) <= max(a[0], b[0]) or min(a[3], b[3]) <= max(a[1], b[1])
        before_navigation = render_label(label)
        window._set_page(2)
        wait_for_render(window, annotation_qapp, 2)
        window._set_page(1)
        wait_for_render(window, annotation_qapp, 1)
        assert render_label(window._reader_image) == before_navigation
        window._set_zoom(150)
        wait_for_render(window, annotation_qapp, 1)
        assert window._reader_image._visible_highlights
        assert len(database.list_annotations(reference_id, 1)) == 3
    finally:
        window.close()
        window._render_pool.waitForDone(8_000)

    reopened = main_window.MainWindow()
    reopened.show()
    try:
        reopened._open_reference(reference_id)
        wait_for_render(reopened, annotation_qapp, 1)
        assert len(reopened._reader_image._visible_highlights) > 0
        assert len(reopened.database.list_annotations(reference_id, 1)) == 3
        assert hashlib.sha256(source.read_bytes()).hexdigest() != digest
        assert not list(source.parent.glob(source.name + ".reference-hub-*.bak"))
    finally:
        reopened.close()
        reopened._render_pool.waitForDone(8_000)


def test_poppler_page_geometry_and_image_rendering_for_real_local_pdf(tmp_path: Path) -> None:
    if not engine_available():
        pytest.skip("PDF rendering needs PyMuPDF or Poppler")
    source = make_pdf(tmp_path / "Engineering books" / "Flight – Theory sample.pdf")
    original_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    document = PdfDocument(source)
    try:
        assert document.page_count == 3
        first = document.text_geometry(1)
        landscape = document.text_geometry(2)
        assert (first.width, first.height) == (300.0, 400.0)
        assert landscape.width > landscape.height
        assert "State-space" in " ".join(word.text for word in first.words)
        image_100 = document.render(1, 100)
        image_150 = document.render(1, 150)
        assert not image_100.isNull() and not image_150.isNull()
        assert image_150.width() > image_100.width()
        assert document.text_geometry(3).words
    finally:
        document.close()
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_digest


def test_poppler_text_geometry_ignores_invalid_xml_control_characters(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "control character.pdf"
    source.write_bytes(b"%PDF-1.4\n%%EOF\n")
    monkeypatch.setattr(pdf_service, "fitz", None)
    monkeypatch.setattr(pdf_service.shutil, "which", lambda name: f"/usr/bin/{name}")
    outputs = iter(
        (
            type("Result", (), {"returncode": 0, "stdout": "Pages: 1\n"})(),
            type(
                "Result",
                (),
                {
                    "returncode": 0,
                    "stdout": (
                        '<doc><page width="300" height="400">'
                        '<word xMin="10" yMin="20" xMax="40" yMax="30">Bad\x03Text</word>'
                        '<word xMin="45" yMin="20" xMax="60" yMax="30">valid</word>'
                        '</page></doc>'
                    ),
                },
            )(),
        )
    )
    monkeypatch.setattr(pdf_service.subprocess, "run", lambda *args, **kwargs: next(outputs))

    document = PdfDocument(source)
    geometry = document.text_geometry(1)

    assert [word.text for word in geometry.words] == ["BadText", "valid"]
    assert (geometry.width, geometry.height) == (300.0, 400.0)
    document.close()


def test_page_widget_selects_word_boxes_and_maps_annotations_at_zoom(annotation_qapp) -> None:
    label = AnnotationPageLabel()
    image = QImage(600, 800, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    label.setPixmap(QPixmap.fromImage(image))
    label.setFixedSize(image.size())
    label.set_page_geometry(
        PageTextGeometry(
            300,
            400,
            (
                PdfWord("State-space", 50, 100, 105, 120),
                PdfWord("representation", 110, 100, 185, 120),
                PdfWord("unselected", 50, 145, 130, 165),
            ),
        )
    )
    label.set_active_tool("highlight", "green")
    label.show()
    annotation_qapp.processEvents()
    selections: list[tuple[str, object]] = []
    label.textSelected.connect(lambda text, rects: selections.append((text, rects)))
    send_drag(label, QPointF(105, 210), QPointF(295, 210), annotation_qapp)
    assert selections
    text, rects = selections[-1]
    assert text == "State-space representation"
    assert rects == [(50, 100, 105, 120), (110, 100, 185, 120)]

    mapped_100 = label._page_rect_to_widget(rects[0])
    assert mapped_100.x() == pytest.approx(100)
    assert mapped_100.width() == pytest.approx(110)
    enlarged = QImage(900, 1200, QImage.Format.Format_RGB32)
    enlarged.fill(QColor("white"))
    label.setPixmap(QPixmap.fromImage(enlarged))
    label.setFixedSize(enlarged.size())
    mapped_150 = label._page_rect_to_widget(rects[0])
    assert mapped_150.x() == pytest.approx(150)
    assert mapped_150.width() == pytest.approx(165)
    label.close()


@pytest.mark.parametrize(
    ("rotation", "expected_point", "expected_size"),
    [
        (0, (2, 3), (20, 10)),
        (90, (7, 2), (10, 20)),
        (180, (18, 7), (20, 10)),
        (270, (3, 18), (10, 20)),
    ],
)
def test_page_rotation_keeps_annotation_coordinates_aligned(
    annotation_qapp, rotation, expected_point, expected_size
) -> None:
    label = AnnotationPageLabel()
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.fillRect(QRect(0, 0, 5, 5), QColor("red"))
    painter.end()
    label.setPixmap(QPixmap.fromImage(image))
    label.set_page_geometry(PageTextGeometry(20, 10, ()))
    label.set_page_rotation(rotation)
    label.setFixedSize(label.page_display_size())

    assert (label.width(), label.height()) == expected_size
    mapped = label._page_point_to_widget((2, 3))
    assert (mapped.x(), mapped.y()) == pytest.approx(expected_point)
    assert label._pixel_point_to_page(mapped) == pytest.approx((2, 3))
    tile_rect = label._base_display_rect_to_widget(QRectF(1, 2, 4, 3))
    base_visible = label.widget_rect_to_base_display(tile_rect)
    assert (base_visible.x(), base_visible.y(), base_visible.width(), base_visible.height()) == pytest.approx(
        (1, 2, 4, 3)
    )

    if rotation:
        target = QImage(label.size(), QImage.Format.Format_RGB32)
        target.fill(QColor("white"))
        label.render(target)
        # The source's red upper-left patch follows the page through rotation.
        assert target.pixelColor(round(mapped.x()), round(mapped.y())).red() > 200
    label.close()


def test_highlight_selection_uses_word_bounds_for_word_sentence_and_multiple_lines(annotation_qapp) -> None:
    words = (
        PdfWord("State-space", 20, 40, 70, 56),
        PdfWord("representation", 75, 40, 165, 56),
        PdfWord("for", 170, 40, 190, 56),
        PdfWord("control", 195, 40, 245, 56),
        PdfWord("systems", 250, 40, 315, 56),
        PdfWord("is", 20, 65, 34, 81),
        PdfWord("important", 38, 65, 100, 81),
    )
    label = AnnotationPageLabel()
    image = QImage(700, 800, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    label.setPixmap(QPixmap.fromImage(image))
    label.setFixedSize(image.size())
    label.set_page_geometry(PageTextGeometry(350, 400, words))
    label.set_active_tool("highlight", "blue")
    label.show()
    annotation_qapp.processEvents()

    selected: list[tuple[str, object]] = []
    label.textSelected.connect(lambda text, rects: selected.append((text, rects)))
    def center(word: PdfWord) -> QPointF:
        return QPointF(word.x0 + word.x1, word.y0 + word.y1)

    send_drag(label, center(words[0]), center(words[0]), annotation_qapp)
    assert selected[-1] == ("State-space", [(20, 40, 70, 56)])

    send_drag(label, center(words[0]), center(words[4]), annotation_qapp)
    assert selected[-1][0] == "State-space representation for control systems"
    assert selected[-1][1] == [(word.x0, word.y0, word.x1, word.y1) for word in words[:5]]

    send_drag(label, center(words[0]), center(words[6]), annotation_qapp)
    assert selected[-1][0] == "State-space representation for control systems\nis important"
    assert selected[-1][1] == [(word.x0, word.y0, word.x1, word.y1) for word in words]
    # Crossing the line break selects the end of the first line and the start
    # of the next, even when the endpoints form a very narrow rectangle.
    send_drag(label, center(words[3]), center(words[5]), annotation_qapp)
    assert selected[-1][0] == "control systems\nis"
    assert selected[-1][1] == [(word.x0, word.y0, word.x1, word.y1) for word in words[3:6]]
    send_drag(label, center(words[5]), center(words[3]), annotation_qapp)
    assert selected[-1][0] == "control systems\nis"
    label.close()


def test_highlight_drag_previews_only_text_and_rejects_blank_start(annotation_qapp) -> None:
    label = AnnotationPageLabel()
    image = QImage(400, 400, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    label.setPixmap(QPixmap.fromImage(image))
    label.setFixedSize(image.size())
    words = (
        PdfWord("First", 20, 40, 50, 55),
        PdfWord("line", 55, 40, 80, 55),
        PdfWord("next", 20, 65, 50, 80),
        PdfWord("line", 55, 65, 80, 80),
    )
    label.set_page_geometry(PageTextGeometry(400, 400, words))
    label.set_active_tool("highlight", "green")
    label.show()
    annotation_qapp.processEvents()
    selections = []
    label.textSelected.connect(lambda text, rects: selections.append((text, rects)))

    def mouse(event_type, point, button, buttons):
        event = QMouseEvent(event_type, point, QPointF(label.mapToGlobal(point.toPoint())),
                            button, buttons, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(label, event)

    mouse(QEvent.Type.MouseButtonPress, QPointF(65, 47), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    mouse(QEvent.Type.MouseMove, QPointF(35, 72), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    assert label._drag_preview_rect() is None
    assert label.selected_rects == [(55, 40, 80, 55), (20, 65, 50, 80)]
    assert label.grab().toImage().pixelColor(52, 60) == QColor("white")
    assert not selections
    mouse(QEvent.Type.MouseButtonRelease, QPointF(35, 72), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    assert selections[-1][0] == "line\nnext"

    send_drag(label, QPointF(150, 100), QPointF(35, 72), annotation_qapp)
    assert len(selections) == 1 and not label.selected_rects
    unavailable = []
    label.textSelectionUnavailable.connect(lambda: unavailable.append(True))
    label.set_page_geometry(PageTextGeometry(400, 400, ()))
    send_drag(label, QPointF(35, 47), QPointF(65, 72), annotation_qapp)
    assert unavailable == [True] and len(selections) == 1
    label.close()


@pytest.mark.parametrize("engine", ["default", "poppler"])
def test_real_two_column_pdf_selection_stays_in_its_text_block(tmp_path, monkeypatch, annotation_qapp, engine) -> None:
    if engine == "poppler":
        if not all(pdf_service.shutil.which(tool) for tool in ("pdfinfo", "pdftoppm", "pdftotext")):
            pytest.skip("Poppler is unavailable")
        monkeypatch.setattr(pdf_service, "fitz", None)
    if not engine_available():
        pytest.skip("PDF rendering needs PyMuPDF or Poppler")
    stream = (
        b"BT /F1 12 Tf 45 720 Td (Left first line) Tj 0 -18 Td (Left second line) Tj "
        b"0 -18 Td (Left third line) Tj ET "
        b"BT /F1 12 Tf 330 720 Td (Right first line) Tj 0 -18 Td (Right second line) Tj "
        b"0 -18 Td (Right third line) Tj ET"
    )
    source = make_pdf(tmp_path / "two columns.pdf", [(600, 800, stream)])
    document = PdfDocument(source)
    try:
        geometry = document.text_geometry(1)
        image = document.render(1, 100)
        label = AnnotationPageLabel()
        label.setPixmap(QPixmap.fromImage(image))
        label.setFixedSize(image.size())
        label.set_page_geometry(geometry)
        label.set_active_tool("highlight")
        label.show()
        annotation_qapp.processEvents()
        first = next(word for word in geometry.words if word.text == "first" and word.x0 < 200)
        third = next(word for word in geometry.words if word.text == "third" and word.x0 < 200)

        def center(word):
            return label._page_point_to_widget(((word.x0 + word.x1) / 2, (word.y0 + word.y1) / 2))

        send_drag(label, center(first), center(third), annotation_qapp)
        assert label.selected_text == "first line\nLeft second line\nLeft third"
        assert all(rect[2] < 200 for rect in label.selected_rects)
        label.close()
    finally:
        document.close()


def test_highlight_and_underline_are_painted_over_the_page_image(annotation_qapp) -> None:
    label = AnnotationPageLabel()
    image = QImage(600, 800, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    label.setPixmap(QPixmap.fromImage(image))
    label.setFixedSize(image.size())
    label.set_page_geometry(PageTextGeometry(300, 400, ()))
    label.set_annotations(
        [
            SimpleNamespace(
                id=1,
                kind="highlight",
                positions=[(50, 100, 105, 120)],
                color="yellow",
            ),
            SimpleNamespace(
                id=2,
                kind="underline",
                positions=[(50, 145, 105, 165)],
                color="blue",
            ),
        ]
    )
    label.show()
    annotation_qapp.processEvents()
    rendered = QImage(600, 800, QImage.Format.Format_RGB32)
    rendered.fill(QColor("white"))
    label.render(rendered)
    highlight_pixel = rendered.pixelColor(155, 220)
    assert highlight_pixel.red() == 255 and highlight_pixel.green() < 255
    # The underline is drawn at the bottom of its PDF-point rectangle.
    underline_pixel = rendered.pixelColor(155, 329)
    assert underline_pixel.blue() > underline_pixel.red()
    assert rendered.pixelColor(500, 500) == QColor("white")
    label.close()


def test_reader_annotation_workflow_persists_and_keeps_progress(tmp_path: Path, monkeypatch, annotation_qapp) -> None:
    source = make_pdf(tmp_path / "books with spaces" / "Control Systems (revision).pdf")
    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    category_id = database.categories()[0]["id"]
    reference_id = database.add_reference("Control Systems", source, category_id)
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(database_path))

    window = main_window.MainWindow()
    window.show()
    window._open_reference(reference_id)
    wait_for_render(window, annotation_qapp, 1)
    label = window._reader_image
    geometry = window.active_document.text_geometry(1)
    image = label.pixmap()
    scale_x = image.width() / geometry.width
    scale_y = image.height() / geometry.height
    selected_words = geometry.words[:2]

    def word_center(word: PdfWord) -> QPointF:
        return QPointF((word.x0 + word.x1) * scale_x / 2, (word.y0 + word.y1) * scale_y / 2)

    start = word_center(selected_words[0])
    end = word_center(selected_words[1])
    send_drag(label, start, end, annotation_qapp)
    assert window._selected_text == "State-space representation"
    blank = label._page_point_to_widget((250, 250))
    send_drag(label, blank, blank, annotation_qapp)
    assert not window._selected_text and not window._selected_rects
    send_drag(label, start, end, annotation_qapp)

    window._save_highlight("yellow")
    saved = window.database.list_annotations(reference_id)
    assert len(saved) == 1 and saved[0].kind == "highlight"
    assert saved[0].positions == [
        (word.x0, word.y0, word.x1, word.y1) for word in selected_words
    ]
    window._change_annotation_color(saved[0], "green")
    assert window.database.list_annotations(reference_id)[0].color == "green"
    window._delete_annotation(window.database.list_annotations(reference_id)[0])
    assert window.database.list_annotations(reference_id) == []

    # The note form is kept in the existing Qt UI; stub only its dialog response.
    monkeypatch.setattr(
        main_window.QInputDialog,
        "getMultiLineText",
        lambda *args, **kwargs: ("Review controllability before the exam.", True),
    )
    # Re-select to exercise the text-attached note path.
    send_drag(label, start, end, annotation_qapp)
    window._add_text_note()
    note = window.database.list_annotations(reference_id)[0]
    assert note.kind == "text_note" and note.selected_text == "State-space representation"
    window._edit_annotation(note)
    assert window.database.list_annotations(reference_id)[0].content == "Review controllability before the exam."

    send_drag(label, start, end, annotation_qapp)
    window._save_underline()
    underline = next(item for item in window.database.list_annotations(reference_id) if item.kind == "underline")
    window._delete_annotation(underline)
    assert all(item.kind != "underline" for item in window.database.list_annotations(reference_id))
    send_drag(label, start, end, annotation_qapp)
    window._save_underline()
    send_drag(label, start, end, annotation_qapp)
    window._save_highlight("blue")
    window._set_page(2)
    wait_for_render(window, annotation_qapp, 2)
    window._add_page_note()
    window._begin_area_note()
    assert window._pending_area_note and window._annotation_tool == "area"
    send_drag(window._reader_image, QPointF(60, 90), QPointF(320, 260), annotation_qapp)
    assert window._reader_image._selection_mode == "text" and window._annotation_tool == "area"
    page_two_items = window.database.list_annotations(reference_id, 2)
    assert {item.kind for item in page_two_items} == {"page_note", "area_note"}
    area_note = next(item for item in page_two_items if item.kind == "area_note")
    x0, y0, x1, y1 = area_note.positions[0]
    assert 0 <= x0 < x1 <= 500 and 0 <= y0 < y1 <= 300

    window.page_input.setValue(3)
    window._jump_to_page()
    wait_for_render(window, annotation_qapp, 3)
    assert window.database.get_reference(reference_id).last_page == 3
    assert window._reader_image.pixmap().width() > 0
    window._annotations_toggle.click()
    annotation_qapp.processEvents()
    assert window._annotations_panel.isVisible()
    assert window.active_page == 3 and window.zoom_percent == 100
    window._set_page(1)
    wait_for_render(window, annotation_qapp, 1)
    assert {item.kind for item in window._reader_image._annotations} == {
        "highlight", "text_note", "underline"
    }
    window._set_zoom(125)
    wait_for_render(window, annotation_qapp, 1)
    assert {item.kind for item in window._reader_image._annotations} == {
        "highlight", "text_note", "underline"
    }
    assert window.zoom_percent == 125 and window.active_page == 1
    window._set_page(2)
    wait_for_render(window, annotation_qapp, 2)
    page_note = next(item for item in window._reader_image._annotations if item.kind == "page_note")
    captured: list[str] = []
    monkeypatch.setattr(main_window.QMessageBox, "information", lambda *args: captured.append(str(args[1:])))
    marker = window._reader_image._marker_position(page_note)
    send_drag(window._reader_image, marker, marker + QPointF(4, 4), annotation_qapp)
    assert captured and "Review controllability" in captured[0]
    window.close()
    window._render_pool.waitForDone(8_000)
    assert LibraryDatabase(database_path).get_reference(reference_id).last_page == 2
    reopened = LibraryDatabase(database_path)
    assert len(reopened.list_annotations(reference_id)) == 5
    assert hashlib.sha256(source.read_bytes()).hexdigest() != source_digest
    assert not list(source.parent.glob(source.name + ".reference-hub-*.bak"))

    # Reopening the application restores saved notes and isolates another reference.
    second_source = make_pdf(tmp_path / "other.pdf")
    second_id = reopened.add_reference("Other PDF", second_source, category_id)
    second_window = main_window.MainWindow()
    second_window.show()
    second_window._open_reference(reference_id)
    wait_for_render(second_window, annotation_qapp, 2)
    assert len(second_window.database.list_annotations(reference_id)) == 5
    second_window._open_reference(second_id)
    wait_for_render(second_window, annotation_qapp, 1)
    assert second_window.database.list_annotations(second_id) == []
    second_window._open_reference(reference_id)
    wait_for_render(second_window, annotation_qapp, 2)
    persisted_note = next(
        item for item in second_window.database.list_annotations(reference_id) if item.kind == "text_note"
    )
    second_window._annotations_toggle.click()
    annotation_qapp.processEvents()
    note_row = next(
        button
        for button in second_window._annotations_panel.findChildren(main_window.QPushButton)
        if button.text().startswith("Text note  ·  p. 1")
    )
    note_row.click()
    wait_for_render(second_window, annotation_qapp, 1)
    assert second_window.active_page == persisted_note.page_number
    second_window._delete_annotation(persisted_note)
    assert len(second_window.database.list_annotations(reference_id)) == 4
    second_window.close()
    second_window._render_pool.waitForDone(8_000)
    assert len(LibraryDatabase(database_path).list_annotations(reference_id)) == 4
