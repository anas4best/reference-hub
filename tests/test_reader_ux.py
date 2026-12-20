from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
from threading import Event
from time import sleep

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent, QNativeGestureEvent, QPointingDevice, QWheelEvent
from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit

from reference_hub.database import LibraryDatabase
from reference_hub.services.pdf_service import PageTextGeometry, PdfDocument, PdfWord
from reference_hub.services.pdf_service import fitz
import reference_hub.ui.main_window as main_window


@pytest.fixture(scope="session")
def qapp():
    application = QApplication.instance() or QApplication([])
    yield application
    application.quit()


class SmallFakeDocument:
    page_count = 3

    def render(self, page: int, zoom: int) -> QImage:
        image = QImage(200 * zoom // 100, 300 * zoom // 100, QImage.Format.Format_RGB32)
        image.fill(QColor(248 - page * 4, 250, 255))
        return image

    def text_geometry(self, page: int) -> PageTextGeometry:
        return PageTextGeometry(
            200,
            300,
            (PdfWord("State-space", 20, 40, 86, 58), PdfWord("model", 91, 40, 132, 58)),
        )

    def close(self) -> None:
        pass


class TallFakeDocument(SmallFakeDocument):
    def render(self, page: int, zoom: int) -> QImage:
        image = QImage(800 * zoom // 100, 1200 * zoom // 100, QImage.Format.Format_RGB32)
        image.fill(QColor(246, 248, 252))
        return image

    def text_geometry(self, page: int) -> PageTextGeometry:
        return PageTextGeometry(800, 1200, ())


class CountingFakeDocument(SmallFakeDocument):
    def __init__(self, render_delay: float = 0) -> None:
        self.render_calls = []
        self.render_delay = render_delay

    def render(self, page: int, zoom: int) -> QImage:
        self.render_calls.append((page, zoom))
        if self.render_delay:
            sleep(self.render_delay)
        return super().render(page, zoom)


def wait_for_render(window, app: QApplication, page: int, timeout_ms: int = 5000) -> None:
    from PySide6.QtCore import QEventLoop

    loop = QEventLoop()
    poll = QTimer()
    timeout = QTimer()
    done = {"value": False}

    def check() -> None:
        label = window._reader_image
        pixmap = label.pixmap() if label else None
        if (
            not window._render_job_active
            and window.active_page == page
            and pixmap is not None
            and not pixmap.isNull()
        ):
            done["value"] = True
            loop.quit()

    poll.timeout.connect(check)
    poll.start(10)
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(timeout_ms)
    loop.exec()
    poll.stop()
    timeout.stop()
    app.processEvents()
    assert done["value"], f"page {page} did not render"


def make_reader(tmp_path: Path, monkeypatch, app: QApplication, document=None):
    source = tmp_path / "Engineering notes (UX sample).pdf"
    source.write_bytes(b"%PDF-1.4\nsource stays unchanged\n%%EOF\n")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    db_path = tmp_path / "reader-ux.sqlite3"
    db = LibraryDatabase(db_path)
    ref_id = db.add_reference("Reader UX sample", source, db.categories()[0]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db_path))
    window = main_window.MainWindow()
    window.show()
    window.active_reference = window.database.get_reference(ref_id)
    window.active_document = document or SmallFakeDocument()
    window.page_total = window.active_document.page_count
    window.active_page = 1
    window.current_page = "reader"
    window._show_page()
    wait_for_render(window, app, 1)
    return window, source, source_hash, ref_id, db_path


def test_page_cache_reuses_recent_pages_and_prefetches_neighbors(tmp_path, monkeypatch, qapp):
    document = CountingFakeDocument()
    window, _, _, _, _ = make_reader(tmp_path, monkeypatch, qapp, document)
    assert document.render_calls == [(1, 100)]

    window._set_page(2)
    wait_for_render(window, qapp, 2)
    assert document.render_calls == [(1, 100), (2, 100)]

    loop = QEventLoop()
    poll = QTimer()
    timeout = QTimer()
    timeout.setSingleShot(True)
    page_three_key = window._page_render_cache_key(3, window.zoom_percent)
    poll.timeout.connect(lambda: loop.quit() if window._page_render_cache.contains(page_three_key) else None)
    timeout.timeout.connect(loop.quit)
    poll.start(10)
    timeout.start(3000)
    loop.exec()
    poll.stop()
    timeout.stop()
    assert window._page_render_cache.contains(page_three_key)
    assert document.render_calls.count((3, 100)) == 1
    assert window._page_render_cache.bytes_used <= window._page_render_cache.limit_bytes

    window._set_page(1)
    wait_for_render(window, qapp, 1)
    window._set_page(2)
    wait_for_render(window, qapp, 2)
    assert document.render_calls.count((1, 100)) == 1
    assert document.render_calls.count((2, 100)) == 1
    page_two_key = window._page_render_cache_key(2, 100)
    window._refresh_current_page_annotations()
    assert not window._page_render_cache.contains(page_two_key)
    window._set_page(1)
    wait_for_render(window, qapp, 1)
    window._set_page(2)
    wait_for_render(window, qapp, 2)
    assert document.render_calls.count((2, 100)) == 2
    window.close()
    window._render_pool.waitForDone(5000)


def test_page_render_cache_evicts_least_recently_used_within_memory_limit():
    cache = main_window.PageRenderCache(limit_bytes=800)
    image = QImage(10, 10, QImage.Format.Format_RGB32)
    keys = [("doc", 1, 2, 3, 4, page, 100) for page in (1, 2, 3)]
    cache.put(keys[0], image, None, None)
    cache.put(keys[1], image, None, None)
    assert cache.bytes_used == 800
    assert cache.get(keys[0]) is not None  # make page 1 most recently used
    cache.put(keys[2], image, None, None)
    assert cache.contains(keys[0]) and not cache.contains(keys[1]) and cache.contains(keys[2])
    assert cache.bytes_used <= cache.limit_bytes
    cache.invalidate_page(1)
    assert not cache.contains(keys[0]) and cache.bytes_used == 400


def test_page_rotation_controls_persist_and_rotate_without_rerendering(
    tmp_path, monkeypatch, qapp
):
    document = CountingFakeDocument()
    window, _, _, reference_id, _ = make_reader(tmp_path, monkeypatch, qapp, document)
    label = window._reader_image
    initial_size = label.page_display_size()
    initial_render_count = len(document.render_calls)

    window._page_rotation_buttons["right"].click()
    qapp.processEvents()
    assert window.database.page_rotation(reference_id, 1) == 90
    assert label._page_rotation == 90
    assert label.page_display_size().width() == initial_size.height()
    assert label.page_display_size().height() == initial_size.width()
    assert len(document.render_calls) == initial_render_count

    window._page_rotation_buttons["right"].click()
    window._page_rotation_buttons["right"].click()
    assert window.database.page_rotation(reference_id, 1) == 270
    window._page_rotation_buttons["right"].click()
    assert window.database.page_rotation(reference_id, 1) == 0
    window._page_rotation_buttons["left"].click()
    assert window.database.page_rotation(reference_id, 1) == 270

    window._set_page(2)
    wait_for_render(window, qapp, 2)
    assert label._page_rotation == 0
    window._set_page(1)
    wait_for_render(window, qapp, 1)
    assert label._page_rotation == 270
    assert window.zoom_percent == 100

    window._enter_fullscreen()
    qapp.processEvents()
    assert window._fullscreen_control.isVisible()
    window._fullscreen_rotation_buttons["right"].click()
    qapp.processEvents()
    assert window.database.page_rotation(reference_id, 1) == 0
    assert label._page_rotation == 0
    assert window.active_page == 1 and window.zoom_percent == 100
    window._fullscreen_rotation_buttons["left"].click()
    qapp.processEvents()
    assert window.database.page_rotation(reference_id, 1) == 270
    window._exit_fullscreen()
    window.close()
    window._render_pool.waitForDone(5000)

    reopened = main_window.MainWindow()
    reopened.show()
    reopened.active_reference = reopened.database.get_reference(reference_id)
    reopened.active_document = SmallFakeDocument()
    reopened.page_total = reopened.active_document.page_count
    reopened.active_page = 1
    reopened.current_page = "reader"
    reopened._show_page()
    wait_for_render(reopened, qapp, 1)
    assert reopened._reader_image._page_rotation == 270
    assert reopened.database.page_rotation(reference_id, 1) == 270
    reopened.close()
    reopened._render_pool.waitForDone(5000)


def test_rapid_page_changes_keep_previous_image_and_discard_stale_display(tmp_path, monkeypatch, qapp):
    document = CountingFakeDocument(render_delay=0.08)
    window, _, _, _, _ = make_reader(tmp_path, monkeypatch, qapp, document)
    displayed_pages = []
    original_display = window._display_page_render

    def record_display(generation, page, zoom, image, geometry, geometry_error, error):
        displayed_pages.append(page)
        return original_display(generation, page, zoom, image, geometry, geometry_error, error)

    monkeypatch.setattr(window, "_display_page_render", record_display)
    old_pixmap_key = window._reader_image.pixmap().cacheKey()
    window._set_page(2)
    assert window._reader_image.pixmap().cacheKey() == old_pixmap_key
    assert window._reader_image.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    window._set_page(3)
    assert window._reader_image.pixmap().cacheKey() == old_pixmap_key
    wait_for_render(window, qapp, 3)
    assert displayed_pages == [3]
    assert window._displayed_page == 3
    window.close()
    window._render_pool.waitForDone(5000)


def test_pinch_scales_immediately_and_renders_only_the_final_zoom(tmp_path, monkeypatch, qapp):
    document = CountingFakeDocument()
    window, _, _, _, _ = make_reader(tmp_path, monkeypatch, qapp, document)
    label = window._reader_image
    original_pixmap_key = label.pixmap().cacheKey()
    original_size = label.page_display_size()
    original_render_count = len(document.render_calls)
    viewport = window._reader_area.viewport()
    local = QPointF(100, 120)

    def pinch(amount):
        global_position = QPointF(viewport.mapToGlobal(local.toPoint()))
        event = QNativeGestureEvent(
            Qt.NativeGestureType.ZoomNativeGesture,
            QPointingDevice.primaryPointingDevice(), 2, local, local, global_position,
            amount, QPointF(),
        )
        QApplication.sendEvent(viewport, event)

    pinch(0.08)
    loop = QEventLoop()
    poll = QTimer()
    timeout = QTimer()
    timeout.setSingleShot(True)
    poll.timeout.connect(lambda: loop.quit() if window._pinch_previewed else None)
    timeout.timeout.connect(loop.quit)
    poll.start(2)
    timeout.start(300)
    loop.exec()
    poll.stop()
    timeout.stop()

    assert window._pinch_previewed
    assert window.zoom_percent > 100
    assert label.pixmap().cacheKey() == original_pixmap_key
    assert len(document.render_calls) == original_render_count
    expected_width = round(original_size.width() * window.zoom_percent / 100)
    assert label.page_display_size().width() == expected_width
    assert label._page_rect_to_widget((20, 40, 86, 58)).x() == pytest.approx(
        20 * window.zoom_percent / 100, abs=1
    )

    pinch(0.02)
    loop = QEventLoop()
    QTimer.singleShot(80, loop.quit)
    loop.exec()
    assert len(document.render_calls) == original_render_count
    pinch(0.02)
    loop = QEventLoop()
    QTimer.singleShot(80, loop.quit)
    loop.exec()
    assert len(document.render_calls) == original_render_count

    pinch(0.05)
    pinch(0.05)
    pinch(0.05)
    loop = QEventLoop()
    QTimer.singleShot(30, loop.quit)
    loop.exec()
    final_zoom = window.zoom_percent
    assert len(document.render_calls) == original_render_count

    loop = QEventLoop()
    QTimer.singleShot(280, loop.quit)
    loop.exec()
    wait_for_render(window, qapp, 1)
    assert window.zoom_percent == final_zoom
    assert document.render_calls.count((1, final_zoom)) == 1
    assert label.pixmap().width() == 200 * final_zoom // 100

    window._enter_fullscreen()
    qapp.processEvents()
    assert window._fullscreen_active
    fullscreen_render_count = len(document.render_calls)
    pinch(0.07)
    loop = QEventLoop()
    poll = QTimer()
    timeout = QTimer()
    timeout.setSingleShot(True)
    poll.timeout.connect(lambda: loop.quit() if window._pinch_previewed else None)
    timeout.timeout.connect(loop.quit)
    poll.start(2)
    timeout.start(300)
    loop.exec()
    poll.stop()
    timeout.stop()
    fullscreen_zoom = window.zoom_percent
    assert fullscreen_zoom > final_zoom
    assert len(document.render_calls) == fullscreen_render_count
    loop = QEventLoop()
    QTimer.singleShot(280, loop.quit)
    loop.exec()
    wait_for_render(window, qapp, 1)
    assert document.render_calls.count((1, fullscreen_zoom)) == 1
    window._exit_fullscreen()
    window.close()
    window._render_pool.waitForDone(5000)


def test_page_navigation_during_pinch_keeps_latest_zoom_without_intermediate_renders(
    tmp_path, monkeypatch, qapp
):
    document = CountingFakeDocument()
    window, _, _, _, _ = make_reader(tmp_path, monkeypatch, qapp, document)
    viewport = window._reader_area.viewport()
    local = QPointF(90, 110)
    global_position = QPointF(viewport.mapToGlobal(local.toPoint()))
    event = QNativeGestureEvent(
        Qt.NativeGestureType.ZoomNativeGesture,
        QPointingDevice.primaryPointingDevice(), 2, local, local, global_position,
        0.10, QPointF(),
    )
    QApplication.sendEvent(viewport, event)

    loop = QEventLoop()
    poll = QTimer()
    timeout = QTimer()
    timeout.setSingleShot(True)
    poll.timeout.connect(lambda: loop.quit() if window._pinch_previewed else None)
    timeout.timeout.connect(loop.quit)
    poll.start(2)
    timeout.start(300)
    loop.exec()
    poll.stop()
    timeout.stop()
    target_zoom = window.zoom_percent
    assert target_zoom > 100
    assert len(document.render_calls) == 1

    window._set_page(2)
    wait_for_render(window, qapp, 2)
    assert window.active_page == window._displayed_page == 2
    assert window.zoom_percent == target_zoom
    assert document.render_calls.count((2, target_zoom)) == 1
    window.close()
    window._render_pool.waitForDone(5000)


def send_mouse(widget, event_type, position: QPointF, button, buttons) -> None:
    global_pos = QPointF(widget.mapToGlobal(position.toPoint()))
    event = QMouseEvent(
        event_type,
        position,
        global_pos,
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def drag(widget, start: QPointF, end: QPointF, app: QApplication) -> None:
    send_mouse(widget, QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    send_mouse(widget, QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    send_mouse(widget, QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    app.processEvents()


def click(widget, point: QPointF, app: QApplication) -> None:
    send_mouse(widget, QEvent.Type.MouseButtonPress, point, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    send_mouse(widget, QEvent.Type.MouseButtonRelease, point, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    app.processEvents()


def send_key(widget, key: Qt.Key, modifiers: Qt.KeyboardModifier, app: QApplication) -> None:
    QApplication.sendEvent(
        widget,
        QKeyEvent(QEvent.Type.KeyPress, key, modifiers, "", False, 1),
    )
    QApplication.sendEvent(
        widget,
        QKeyEvent(QEvent.Type.KeyRelease, key, modifiers, "", False, 1),
    )
    app.processEvents()


def test_fixed_annotation_tools_pen_pin_eraser_undo_and_redo(
    tmp_path: Path, monkeypatch, qapp
) -> None:
    window, source, source_hash, ref_id, db_path = make_reader(tmp_path, monkeypatch, qapp)
    label = window._reader_image
    label.set_page_geometry(window.active_document.text_geometry(1))

    assert window._annotation_tool_bar.isVisible()
    assert set(window._annotation_tool_buttons) == {"select", "highlight", "area", "pen", "eraser", "pin"}
    window._annotation_tool_buttons["select"].click()
    assert window._annotation_tool == "select"

    window._set_annotation_color("green")
    window._annotation_tool_buttons["highlight"].click()
    drag(label, label._page_point_to_widget((30, 49)), label._page_point_to_widget((110, 49)), qapp)
    highlights = [item for item in window.database.list_annotations(ref_id) if item.kind == "highlight"]
    assert len(highlights) == 1 and highlights[0].color == "green"
    send_key(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier, qapp)
    assert all(item.kind != "highlight" for item in window.database.list_annotations(ref_id))
    send_key(
        window,
        Qt.Key.Key_Z,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        qapp,
    )
    assert any(item.kind == "highlight" for item in window.database.list_annotations(ref_id))
    restored_highlight = next(
        item for item in window.database.list_annotations(ref_id) if item.kind == "highlight"
    )
    window._change_annotation_color(restored_highlight, "blue")
    window._undo_annotation()
    assert all(item.kind != "highlight" for item in window.database.list_annotations(ref_id))
    window._redo_annotation()
    assert next(item for item in window.database.list_annotations(ref_id) if item.kind == "highlight").color == "blue"

    window._annotation_tool_buttons["pen"].click()
    pen_path = [
        QPointF(25, 125),
        QPointF(42, 138),
        QPointF(64, 132),
        QPointF(78, 154),
        QPointF(95, 185),
    ]
    send_mouse(label, QEvent.Type.MouseButtonPress, pen_path[0], Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    for point in pen_path[1:-1]:
        send_mouse(label, QEvent.Type.MouseMove, point, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        assert label._drag_preview_rect() is None
    send_mouse(label, QEvent.Type.MouseButtonRelease, pen_path[-1], Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    qapp.processEvents()
    pen = next(item for item in window.database.list_annotations(ref_id) if item.kind == "pen")
    assert len(pen.stroke_points) >= 4 and pen.color == "green" and pen.positions == []
    assert any(
        (pen.stroke_points[i][0] - pen.stroke_points[0][0]) * (pen.stroke_points[i + 1][1] - pen.stroke_points[0][1])
        != (pen.stroke_points[i + 1][0] - pen.stroke_points[0][0]) * (pen.stroke_points[i][1] - pen.stroke_points[0][1])
        for i in range(1, len(pen.stroke_points) - 1)
    )
    window._undo_annotation()
    assert all(item.kind != "pen" for item in window.database.list_annotations(ref_id))
    window._redo_annotation()
    assert any(item.kind == "pen" for item in window.database.list_annotations(ref_id))

    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *args, **kwargs: ("Inspect this point.", True))
    window._annotation_tool_buttons["pin"].click()
    click(label, QPointF(155, 245), qapp)
    pin = next(item for item in window.database.list_annotations(ref_id) if item.kind == "pin_note")
    assert pin.content == "Inspect this point." and len(pin.positions) == 1
    window._undo_annotation()
    assert all(item.kind != "pin_note" for item in window.database.list_annotations(ref_id))
    window._redo_annotation()
    assert any(item.kind == "pin_note" for item in window.database.list_annotations(ref_id))

    window._annotation_tool_buttons["area"].click()
    drag(label, QPointF(145, 95), QPointF(180, 116), qapp)
    area_note = next(item for item in window.database.list_annotations(ref_id) if item.kind == "area_note")
    assert len(area_note.positions) == 1 and window._annotation_tool == "area"

    window._set_zoom(150)
    wait_for_render(window, qapp, 1)
    scaled_point = window._reader_image._page_point_to_widget(pen.stroke_points[-1])
    assert scaled_point.x() == pytest.approx(pen.stroke_points[-1][0] * 1.5)
    assert scaled_point.y() == pytest.approx(pen.stroke_points[-1][1] * 1.5)
    window._set_zoom(100)
    wait_for_render(window, qapp, 1)

    window._annotation_tool_buttons["eraser"].click()
    drag(label, QPointF(24, 124), QPointF(96, 186), qapp)
    assert all(item.kind != "pen" for item in window.database.list_annotations(ref_id))
    assert any(item.kind == "highlight" for item in window.database.list_annotations(ref_id))
    assert any(item.kind == "pin_note" for item in window.database.list_annotations(ref_id))
    assert any(item.kind == "area_note" for item in window.database.list_annotations(ref_id))
    window._undo_annotation()
    assert any(item.kind == "pen" for item in window.database.list_annotations(ref_id))
    window._redo_annotation()
    assert all(item.kind != "pen" for item in window.database.list_annotations(ref_id))

    window._annotation_tool_buttons["select"].click()
    assert label._active_tool == "select" and window._annotation_tool_buttons["select"].isChecked()
    window.close()
    window._render_pool.waitForDone(5000)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
    reopened = LibraryDatabase(db_path)
    assert reopened.get_reference(ref_id).last_page == 1
    assert {item.kind for item in reopened.list_annotations(ref_id)} == {"highlight", "pin_note", "area_note"}


def test_zoom_wheel_reset_anchor_and_page_shortcuts_skip_text_inputs(
    tmp_path: Path, monkeypatch, qapp
) -> None:
    window, _, _, ref_id, _ = make_reader(tmp_path, monkeypatch, qapp, TallFakeDocument())
    window._set_page(2)
    wait_for_render(window, qapp, 2)
    assert window.active_page == 2
    label = window._reader_image

    wheel = QWheelEvent(
        QPointF(80, 90),
        QPointF(label.mapToGlobal(QPoint(80, 90))),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(label, wheel)
    qapp.processEvents()
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 110 and window.active_page == 2

    # Preserve the page point at the viewport center as the raster is rescaled.
    area = window._reader_area
    area.verticalScrollBar().setValue(min(240, area.verticalScrollBar().maximum()))
    area.horizontalScrollBar().setValue(min(60, area.horizontalScrollBar().maximum()))
    viewport = area.viewport()
    host = area.widget()
    center = host.mapFrom(viewport, viewport.rect().center())
    before = (
        center.x() / max(1, host.width()),
        center.y() / max(1, host.height()),
    )
    window._set_zoom(150)
    wait_for_render(window, qapp, 2)
    host = area.widget()
    center = host.mapFrom(viewport, viewport.rect().center())
    after = (
        center.x() / max(1, host.width()),
        center.y() / max(1, host.height()),
    )
    assert after[0] == pytest.approx(before[0], abs=0.03)
    assert after[1] == pytest.approx(before[1], abs=0.03)
    assert window.active_page == 2

    normal_reset = next(
        button for button in window._reader_toolbar.findChildren(main_window.QToolButton)
        if button.toolTip().startswith("Reset zoom")
    )
    normal_reset.click()
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 100 and window.active_page == 2

    window._set_zoom(500)
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 500
    assert window._reader_image.page_display_size().width() == 4000
    window._set_zoom(10)
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 60

    window._set_zoom(100)
    wait_for_render(window, qapp, 2)
    editor = QLineEdit(window)
    editor.setText("note editor")
    editor.setCursorPosition(1)
    editor.show()
    editor.setFocus()
    qapp.processEvents()
    send_key(editor, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier, qapp)
    assert editor.cursorPosition() == 2 and window.active_page == 2
    editor.hide()
    window.page_input.setFocus()
    qapp.processEvents()
    assert all(not shortcut.isEnabled() for shortcut in window._reader_shortcuts)
    send_key(window.page_input, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier, qapp)
    assert window.active_page == 2

    window._annotation_tool_buttons["select"].setFocus()
    qapp.processEvents()
    send_key(window, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier, qapp)
    assert window.active_page == 3
    wait_for_render(window, qapp, 3)
    send_key(window, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier, qapp)
    assert window.active_page == 2
    wait_for_render(window, qapp, 2)
    send_key(window, Qt.Key.Key_PageUp, Qt.KeyboardModifier.NoModifier, qapp)
    assert window.active_page == 1
    wait_for_render(window, qapp, 1)
    send_key(window, Qt.Key.Key_PageDown, Qt.KeyboardModifier.NoModifier, qapp)
    assert window.active_page == 2
    wait_for_render(window, qapp, 2)
    send_key(window, Qt.Key.Key_Plus, Qt.KeyboardModifier.ControlModifier, qapp)
    assert window.zoom_percent == 110
    wait_for_render(window, qapp, 2)
    send_key(window, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier, qapp)
    assert window.zoom_percent == 100
    wait_for_render(window, qapp, 2)
    send_key(window, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier, qapp)
    assert window.zoom_percent == 100
    wait_for_render(window, qapp, 2)
    window._enter_fullscreen()
    assert window.isFullScreen() and window._annotation_tool_bar.isVisible()
    label = window._reader_image
    fullscreen_wheel = QWheelEvent(
        QPointF(80, 90),
        QPointF(label.mapToGlobal(QPoint(80, 90))),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(label, fullscreen_wheel)
    qapp.processEvents()
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 110 and window.active_page == 2
    window._exit_fullscreen()
    assert window.database.get_reference(ref_id).last_page == 2
    window.close()
    window._render_pool.waitForDone(5000)


def test_real_pdf_zoom_controls_and_highlight_alignment(tmp_path, monkeypatch, qapp):
    if fitz is None:
        pytest.skip("PyMuPDF is required")
    source = tmp_path / "Zoom sample.pdf"
    with fitz.open() as document:
        document.new_page(width=300, height=400).insert_text((40, 80), "State space model")
        document.new_page(width=500, height=300).insert_text((40, 80), "Second page")
        document.save(str(source))
    db_path = tmp_path / "zoom.sqlite3"
    db = LibraryDatabase(db_path)
    ref = db.add_reference("Zoom sample", source, db.categories()[0]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db_path))
    window = main_window.MainWindow()
    window.show()
    window._open_reference(ref)
    wait_for_render(window, qapp, 1)
    word = window._reader_image._words[0]
    rect = (word.x0, word.y0, word.x1, word.y1)
    db.add_annotation(ref, 1, "highlight", selected_text=word.text, color="yellow", positions=[rect])
    window._refresh_current_page_annotations()
    buttons = window._reader_toolbar.findChildren(main_window.QToolButton)
    zoom_in = next(b for b in buttons if b.toolTip().startswith("Zoom in"))
    zoom_out = next(b for b in buttons if b.toolTip().startswith("Zoom out"))
    reset = next(b for b in buttons if b.toolTip().startswith("Reset zoom"))
    for button, percent in ((zoom_in, 110), (zoom_out, 100), (zoom_in, 110), (zoom_in, 120)):
        button.click()
        wait_for_render(window, qapp, 1)
        label = window._reader_image
        assert window.zoom_percent == percent and window.zoom_combo.currentText() == f"{percent}%"
        assert label.pixmap().width() == round(300 * percent / 100)
        mapped = label._page_rect_to_widget(rect)
        assert mapped.x() == pytest.approx(rect[0] * percent / 100, abs=1)
        assert mapped.width() == pytest.approx((rect[2] - rect[0]) * percent / 100, abs=1)
        assert label._annotations[0].positions == [rect]
    for percent in (150, 200):
        window.zoom_combo.setCurrentText(f"{percent}%")
        wait_for_render(window, qapp, 1)
        assert window.zoom_percent == percent
        assert window._reader_image.pixmap().width() == 300 * percent // 100
        assert window._reader_image._page_rect_to_widget(rect).x() == pytest.approx(rect[0] * percent / 100, abs=1)
    window._set_zoom(120)
    wait_for_render(window, qapp, 1)
    window._set_page(2)
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 120 and window._reader_image.pixmap().width() == 600
    window._set_page(1)
    wait_for_render(window, qapp, 1)
    assert window._reader_image._annotations[0].positions == [rect]
    reset.click()
    wait_for_render(window, qapp, 1)
    assert window.zoom_percent == 100 and window.zoom_combo.currentText() == "100%"
    viewport = window._reader_area.viewport()
    local = QPointF(50, 80)
    pinch = QNativeGestureEvent(
        Qt.NativeGestureType.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(),
        2, local, local, QPointF(viewport.mapToGlobal(local.toPoint())), 0.25, QPointF(),
    )
    QApplication.sendEvent(viewport, pinch)
    loop = QEventLoop()
    QTimer.singleShot(100, loop.quit)
    loop.exec()
    assert window.zoom_percent == 131
    assert window._reader_image.page_display_size().width() == 393
    assert window._reader_image.pixmap().width() == 300  # scaled preview uses the existing raster
    assert window._reader_image._page_rect_to_widget(rect).width() == pytest.approx(
        (rect[2] - rect[0]) * 1.31, abs=1
    )
    loop = QEventLoop()
    QTimer.singleShot(180, loop.quit)
    loop.exec()
    wait_for_render(window, qapp, 1)
    assert window._reader_image.pixmap().width() == 393
    reset.click()
    wait_for_render(window, qapp, 1)
    window._set_zoom(120)
    wait_for_render(window, qapp, 1)
    window._close_reader()
    window._open_reference(ref)
    wait_for_render(window, qapp, 1)
    assert window.zoom_combo.currentText() == "120%"
    viewport = window._reader_area.viewport()
    wheel = QWheelEvent(
        QPointF(5, 5), QPointF(viewport.mapToGlobal(QPoint(5, 5))),
        QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(viewport, wheel)
    wait_for_render(window, qapp, 1)
    assert window.zoom_percent == 110 and window.zoom_combo.currentText() == "110%"
    window.close()
    window._render_pool.waitForDone(5000)


def test_native_pinch_wheel_and_buttons_coexist(tmp_path, monkeypatch, qapp):
    window, _, _, _, _ = make_reader(tmp_path, monkeypatch, qapp, TallFakeDocument())
    window._set_page(2)
    wait_for_render(window, qapp, 2)
    window._set_zoom(150)
    wait_for_render(window, qapp, 2)
    area = window._reader_area
    viewport = area.viewport()
    area.verticalScrollBar().setValue(250)

    def pinch(widget, value):
        local = QPointF(120, 150)
        global_pos = QPointF(widget.mapToGlobal(local.toPoint()))
        event = QNativeGestureEvent(
            Qt.NativeGestureType.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(),
            2, local, local, global_pos, value, QPointF(),
        )
        QApplication.sendEvent(widget, event)

    def settle(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    pinch(window._reader_image, 0.10)
    pinch(window._reader_image, 0.10)
    settle(100)
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 189
    pinch(viewport, -0.10)
    settle(100)
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 166
    settle(260)

    def wheel(modifiers, delta):
        point = QPointF(150, 180)
        event = QWheelEvent(point, QPointF(viewport.mapToGlobal(point.toPoint())),
                            QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
                            modifiers, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(viewport, event)

    before = area.verticalScrollBar().value()
    wheel(Qt.KeyboardModifier.NoModifier, -120)
    qapp.processEvents()
    assert area.verticalScrollBar().value() > before
    assert window.zoom_percent == 166
    label = window._reader_image
    local = QPointF(200, 400)
    event = QWheelEvent(local, QPointF(label.mapToGlobal(local.toPoint())), QPoint(), QPoint(0, -120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    before = area.verticalScrollBar().value()
    QApplication.sendEvent(label, event)
    qapp.processEvents()
    assert area.verticalScrollBar().value() > before
    smooth = QWheelEvent(
        QPointF(150, 180), QPointF(viewport.mapToGlobal(QPoint(150, 180))),
        QPoint(0, -24), QPoint(0, 0), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.ScrollUpdate, False,
    )
    before = area.verticalScrollBar().value()
    QApplication.sendEvent(viewport, smooth)
    qapp.processEvents()
    assert area.verticalScrollBar().value() > before
    # Ctrl-wheel keeps the document point under the pointer when the page scrolls.
    point = QPoint(150, 180)
    host = area.widget()
    page_point = host.mapFrom(viewport, point)
    fraction = (page_point.x() / host.width(), page_point.y() / host.height())
    wheel(Qt.KeyboardModifier.ControlModifier, 120)
    wait_for_render(window, qapp, 2)
    qapp.processEvents()
    assert window.zoom_percent == 176
    host = area.widget()
    restored = host.mapFrom(viewport, point)
    assert restored.x() / host.width() == pytest.approx(fraction[0], abs=0.01)
    assert restored.y() / host.height() == pytest.approx(fraction[1], abs=0.01)
    reset = next(b for b in window._reader_toolbar.findChildren(main_window.QToolButton)
                 if b.toolTip().startswith("Reset zoom"))
    reset.click()
    wait_for_render(window, qapp, 2)
    assert window.zoom_percent == 100
    pinch(viewport, 0.1)
    reset.click()
    settle(300)
    assert window.zoom_percent == 100
    pinch(viewport, 0.1)
    window._set_page(3)
    settle(300)
    wait_for_render(window, qapp, 3)
    assert window.zoom_percent == 100
    window.close()
    window._render_pool.waitForDone(5000)


def test_high_zoom_tiles_match_full_resolution_pdf(tmp_path):
    if fitz is None:
        pytest.skip("PyMuPDF is required")
    source = tmp_path / "Rotated study.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page(width=240, height=320)
        page.draw_rect(fitz.Rect(25, 35, 160, 210), color=(0, 0, 1), fill=(0.3, 0.8, 0.5))
        page.insert_text((40, 80), "State space model", fontsize=14)
        page.set_rotation(90)
        pdf.save(str(source))
    document = PdfDocument(source)
    try:
        geometry = document.text_geometry(1)
        for zoom in (300, 500, 800, 990, 1000):
            full = document.render(1, zoom)
            rect = (round(80 * zoom / 100), round(40 * zoom / 100), 250, 210)
            tiles = list(document.render_tiles(1, zoom, (geometry.width, geometry.height), [rect], Event()))
            assert len(tiles) == 1
            assert tiles[0][1] == full.copy(*rect)
        cancelled = Event()
        cancelled.set()
        assert list(document.render_tiles(1, 1000, (geometry.width, geometry.height), [rect], cancelled)) == []
    finally:
        document.close()


def test_high_zoom_poppler_fallback_tiles(tmp_path, monkeypatch):
    if fitz is None or not all(shutil.which(tool) for tool in ("pdfinfo", "pdftoppm", "pdftotext")):
        pytest.skip("PyMuPDF and Poppler tools are required")
    import reference_hub.services.pdf_service as pdf_service

    source = tmp_path / "Fallback.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page(width=240, height=320)
        page.draw_rect(fitz.Rect(25, 35, 160, 210), fill=(0.3, 0.8, 0.5))
        page.insert_text((40, 80), "State space model")
        pdf.save(str(source))
    monkeypatch.setattr(pdf_service, "fitz", None)
    document = PdfDocument(source)
    try:
        geometry = document.text_geometry(1)
        scale = document.display_scale((geometry.width, geometry.height))
        assert scale == pytest.approx(1180 / 320)
        full = document.render(1, 300)
        rect = (500, 500, 250, 210)
        tiles = list(document.render_tiles(1, 300, (geometry.width, geometry.height), [rect], Event()))
        assert len(tiles) == 1 and tiles[0][1] == full.copy(*rect)
    finally:
        document.close()


def test_large_page_high_zoom_uses_bounded_overview(tmp_path):
    if fitz is None:
        pytest.skip("PyMuPDF is required")
    source = tmp_path / "Large format.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page(width=3000, height=4000)
        page.insert_text((500, 600), "Large format study", fontsize=40)
        pdf.save(str(source))
    document = PdfDocument(source)
    try:
        preview = document.render_preview(1)
        assert 0 < preview.width() * preview.height() <= 4_010_000
        tiles = list(document.render_tiles(1, 1000, (3000, 4000), [(4096, 5120, 1024, 1024)], Event()))
        assert tiles[0][1].size().width() == 1024
        assert tiles[0][1].size().height() == 1024
    finally:
        document.close()


def test_high_zoom_modes_controls_and_position(tmp_path, monkeypatch, qapp):
    if fitz is None:
        pytest.skip("PyMuPDF is required")
    source = tmp_path / "High zoom.pdf"
    with fitz.open() as pdf:
        for number in range(2):
            page = pdf.new_page(width=240, height=320)
            page.insert_text((35, 70), f"Study page {number + 1}", fontsize=14)
        pdf.save(str(source))
    db_path = tmp_path / "high-zoom.sqlite3"
    db = LibraryDatabase(db_path)
    ref = db.add_reference("High zoom", source, db.categories()[0]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db_path))
    window = main_window.MainWindow()
    window.show()

    def settle(ms=160):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def wait_for_detail():
        loop = QEventLoop()
        poll = QTimer()
        timeout = QTimer()
        poll.timeout.connect(lambda: loop.quit() if window._reader_image._detail_tiles else None)
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        poll.start(10)
        timeout.start(8000)
        loop.exec()
        poll.stop()
        timeout.stop()
        assert window._reader_image._detail_tiles

    def center_fraction():
        area, label = window._reader_area, window._reader_image
        viewport = area.viewport()
        point = label.mapFrom(viewport, viewport.rect().center())
        size = label.page_display_size()
        return point.x() / size.width(), point.y() / size.height()

    try:
        window._open_reference(ref)
        wait_for_render(window, qapp, 1)
        word = window._reader_image._words[0]
        bounds = (word.x0, word.y0, word.x1, word.y1)
        db.add_annotation(ref, 1, "highlight", selected_text=word.text, color="yellow", positions=[bounds])
        window._refresh_current_page_annotations()
        for fullscreen in (False, True):
            if fullscreen:
                window._enter_fullscreen()
                settle()
            controls = window._fullscreen_control if fullscreen else window._reader_toolbar
            zoom_out = next(b for b in controls.findChildren(main_window.QToolButton)
                            if b.toolTip().startswith("Zoom out"))
            zoom_in = next(b for b in controls.findChildren(main_window.QToolButton)
                           if b.toolTip().startswith("Zoom in"))

            def wheel(delta):
                viewport = window._reader_area.viewport()
                point = QPointF(100, 100)
                global_point = QPointF(viewport.mapToGlobal(point.toPoint()))
                event = QWheelEvent(point, global_point, QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
                                    Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
                QApplication.sendEvent(viewport, event)

            def pinch(factor):
                viewport = window._reader_area.viewport()
                point = QPointF(100, 100)
                event = QNativeGestureEvent(Qt.NativeGestureType.ZoomNativeGesture,
                                            QPointingDevice.primaryPointingDevice(), 2, point, point,
                                            QPointF(viewport.mapToGlobal(point.toPoint())), factor - 1, QPointF())
                QApplication.sendEvent(viewport, event)
                settle(100)
                wait_for_render(window, qapp, 1)

            for percent in (200, 300, 500, 800, 1000):
                window._set_zoom(percent)
                wait_for_render(window, qapp, 1)
                label = window._reader_image
                assert label.page_display_size().width() == 240 * percent // 100
                assert window.zoom_combo.currentText() == f"{percent}%"
                assert window._fullscreen_zoom_label.text() == f"{percent}%"
                assert label._page_rect_to_widget(bounds).x() == pytest.approx(bounds[0] * percent / 100)
                assert label._annotations[0].positions == [bounds]
                if percent > 200:
                    assert label.pixmap().width() == 240
                    wait_for_detail()
                zoom_out.click()
                wait_for_render(window, qapp, 1)
                assert window.zoom_percent == percent - 10
                zoom_in.click()
                wait_for_render(window, qapp, 1)
                assert window.zoom_percent == percent
                wheel(-120)
                wait_for_render(window, qapp, 1)
                assert window.zoom_percent == percent - 10
                wheel(120)
                wait_for_render(window, qapp, 1)
                assert window.zoom_percent == percent
                pinch(0.99)
                assert window.zoom_percent == round(
                    percent * 0.99 ** main_window.NATIVE_PINCH_SENSITIVITY
                )
                pinch(1 / 0.99)
                assert window.zoom_percent == percent
            zoom_out.click()
            wait_for_render(window, qapp, 1)
            assert window.zoom_percent == 990
            zoom_in.click()
            wait_for_render(window, qapp, 1)
            assert window.zoom_percent == 1000
            zoom_in.click()
            assert window.zoom_percent == 1000
            area = window._reader_area
            viewport = area.viewport()
            point = QPointF(100, 100)
            global_point = QPointF(viewport.mapToGlobal(point.toPoint()))
            wheel = QWheelEvent(point, global_point, QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                                Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(viewport, wheel)
            wait_for_render(window, qapp, 1)
            assert window.zoom_percent == 990
            pinch = QNativeGestureEvent(Qt.NativeGestureType.ZoomNativeGesture,
                                        QPointingDevice.primaryPointingDevice(), 2, point, point,
                                        global_point, 0.01, QPointF())
            QApplication.sendEvent(viewport, pinch)
            settle(300)
            wait_for_render(window, qapp, 1)
            assert window.zoom_percent == 1000
            before = area.verticalScrollBar().value()
            scroll = QWheelEvent(point, global_point, QPoint(0, -24), QPoint(), Qt.MouseButton.NoButton,
                                 Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.ScrollUpdate, False)
            QApplication.sendEvent(viewport, scroll)
            assert area.verticalScrollBar().value() > before

        area = window._reader_area
        area.horizontalScrollBar().setValue(area.horizontalScrollBar().maximum() // 2)
        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum() // 2)
        settle()
        for _ in range(3):
            before = center_fraction()
            window._exit_fullscreen()
            settle()
            assert center_fraction() == pytest.approx(before, abs=0.002)
            assert window.zoom_percent == 1000 and window.active_page == 1
            before = center_fraction()
            window._enter_fullscreen()
            settle()
            assert center_fraction() == pytest.approx(before, abs=0.002)
            assert window.zoom_percent == 1000 and window.active_page == 1
        window._set_page(2)
        wait_for_render(window, qapp, 2)
        assert window.zoom_percent == 1000 and db.get_reference(ref).last_page == 2
    finally:
        window.close()
        window._render_pool.waitForDone(8000)
