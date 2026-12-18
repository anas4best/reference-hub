from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QEventLoop, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QKeyEvent
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QToolButton

from reference_hub.database import LibraryDatabase
import reference_hub.ui.main_window as main_window


@pytest.fixture(scope="session")
def qapp():
    application = QApplication.instance() or QApplication([])
    yield application
    application.quit()


def test_global_search_from_dashboard_shows_matching_references(tmp_path: Path, monkeypatch, qapp) -> None:
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    category_id = database.categories()[0]["id"]
    (tmp_path / "aerodynamics.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (tmp_path / "robotics.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    database.add_reference("Fundamentals of Aerodynamics", tmp_path / "aerodynamics.pdf", category_id)
    database.add_reference("Introduction to Robotics", tmp_path / "robotics.pdf", category_id)
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(database_path))

    window = main_window.MainWindow()
    window.search_input.setText("Aerodynamics")
    qapp.processEvents()

    assert window.current_page == "library"
    labels = [label.text() for label in window.content_stack.currentWidget().findChildren(QLabel)]
    assert "Fundamentals of Aerodynamics" in labels
    assert "Introduction to Robotics" not in labels

    window.search_input.setText("no matching title")
    qapp.processEvents()
    labels = [label.text() for label in window.content_stack.currentWidget().findChildren(QLabel)]
    assert "No matching references" in labels
    window.search_input.clear()
    qapp.processEvents()
    labels = [label.text() for label in window.content_stack.currentWidget().findChildren(QLabel)]
    assert "Fundamentals of Aerodynamics" in labels
    assert "Introduction to Robotics" in labels
    window.close()


def test_library_category_switch_filters_references(tmp_path: Path, monkeypatch, qapp) -> None:
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    categories = database.categories()
    (tmp_path / "controls.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (tmp_path / "robotics.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    database.add_reference("Modern Control Theory", tmp_path / "controls.pdf", categories[1]["id"])
    database.add_reference("Robot Dynamics", tmp_path / "robotics.pdf", categories[2]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(database_path))

    window = main_window.MainWindow()
    window._navigate("library", categories[1]["id"])
    labels = [label.text() for label in window.content_stack.currentWidget().findChildren(QLabel)]
    assert "Modern Control Theory" in labels
    assert "Robot Dynamics" not in labels

    category_switch = next(
        button
        for button in window.content_stack.currentWidget().findChildren(QPushButton)
        if button.text() == categories[2]["name"]
    )
    category_switch.click()
    qapp.processEvents()
    labels = [label.text() for label in window.content_stack.currentWidget().findChildren(QLabel)]
    assert window.category_filter == categories[2]["id"]
    assert "Robot Dynamics" in labels
    assert "Modern Control Theory" not in labels
    window.close()


def test_dashboard_summary_and_recent_rows_keep_actions_and_subject_cards(tmp_path: Path, monkeypatch, qapp) -> None:
    database_path = tmp_path / "dashboard.sqlite3"
    database = LibraryDatabase(database_path)
    category_id = database.categories()[0]["id"]
    reference_ids = []
    for title in ("Flight dynamics", "Control theory"):
        path = tmp_path / f"{title}.pdf"
        path.write_bytes(b"%PDF-1.4\n%%EOF\n")
        reference_id = database.add_reference(title, path, category_id)
        database.save_progress(reference_id, 23)
        database.mark_opened(reference_id)
        reference_ids.append(reference_id)
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(database_path))
    window = main_window.MainWindow()
    window.show()
    qapp.processEvents()
    dashboard = window.content_stack.currentWidget()
    metrics = dashboard.findChildren(QFrame, "metricCard")
    assert any(
        [label.text() for label in card.findChildren(QLabel)] == ["References", "2", "In your library"]
        for card in metrics
    )
    rows = dashboard.findChildren(QFrame, "recentReferenceRow")
    assert len(rows) == 2
    for row in rows:
        labels = [label.text() for label in row.findChildren(QLabel)]
        assert any("Last read on page 23" in label for label in labels)
    subjects = dashboard.findChildren(QFrame, "subjectCard")
    assert len(subjects) == len(database.categories())
    assert all("QFrame#subjectCard:hover" in card.styleSheet() for card in subjects)
    opened = []
    monkeypatch.setattr(window, "_open_reference", lambda reference_id: opened.append(reference_id))
    for row in rows:
        row.findChild(QPushButton, "recentOpenButton").click()
    assert set(opened) == set(reference_ids)
    window.close()


class FakeDocument:
    page_count = 3

    def render(self, page: int, zoom: int) -> QImage:
        if page == 1:
            time.sleep(0.05)
        image = QImage(200 * zoom // 100, 300 * zoom // 100, QImage.Format.Format_RGB32)
        image.fill(QColor(245 - page * 10, 248, 255))
        return image

    def close(self) -> None:
        pass


def test_fullscreen_preserves_page_zoom_and_progress(tmp_path: Path, monkeypatch, qapp) -> None:
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    source = tmp_path / "fullscreen.pdf"
    source.write_bytes(b"%PDF-1.4\n%%EOF\n")
    reference_id = database.add_reference("Full screen sample", source, database.categories()[0]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(database_path))

    window = main_window.MainWindow()
    window.show()
    window.active_reference = window.database.get_reference(reference_id)
    window.active_document = FakeDocument()
    window.page_total = 3
    window.active_page = 1
    window.zoom_percent = 125
    window.current_page = "reader"
    window._show_page()
    # A newer request should win if the first page is still rendering.
    window._set_page(2)

    def wait_for_render(page: int) -> None:
        loop = QEventLoop()
        poll = QTimer()
        timeout = QTimer()
        done = {"value": False}

        def check() -> None:
            label = window._reader_image
            pixmap = label.pixmap() if label else None
            if (
                not window._render_job_active
                and pixmap is not None
                and not pixmap.isNull()
                and window.active_page == page
            ):
                done["value"] = True
                loop.quit()

        poll.timeout.connect(check)
        poll.start(10)
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(2_000)
        loop.exec()
        poll.stop()
        timeout.stop()
        assert done["value"]

    wait_for_render(2)
    width_at_125 = window._reader_image.pixmap().width()
    zoom_in = next(button for button in window.findChildren(QToolButton) if button.toolTip().startswith("Zoom in"))
    zoom_out = next(button for button in window.findChildren(QToolButton) if button.toolTip().startswith("Zoom out"))
    zoom_in.click()
    wait_for_render(2)
    assert window.zoom_percent == 135 and window._reader_image.pixmap().width() > width_at_125
    zoom_out.click()
    wait_for_render(2)
    assert window.zoom_percent == 125

    window._reader_fullscreen_button.click()
    qapp.processEvents()
    assert window.isFullScreen()
    assert not window._reader_toolbar.isVisible()
    assert not window.statusBar().isVisible()
    assert window._fullscreen_control.isVisible()
    assert window._annotation_tool_bar.isVisible()
    assert (window.active_page, window.zoom_percent) == (2, 125)

    fullscreen_zoom_in = next(
        button for button in window._fullscreen_control.findChildren(QToolButton)
        if button.toolTip().startswith("Zoom in")
    )
    fullscreen_reset = next(
        button for button in window._fullscreen_control.findChildren(QToolButton)
        if button.toolTip().startswith("Reset zoom")
    )
    fullscreen_zoom_in.click()
    qapp.processEvents()
    assert window.active_page == 2 and window.zoom_percent == 135
    fullscreen_reset.click()
    qapp.processEvents()
    assert window.active_page == 2 and window.zoom_percent == 100

    next_page = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_PageDown, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(window, next_page)
    qapp.processEvents()
    assert window.database.get_reference(reference_id).last_page == 3
    wait_for_render(3)
    exit_button = next(
        button
        for button in window._fullscreen_control.findChildren(QPushButton)
        if button.text().startswith("Exit Full Screen")
    )
    exit_button.click()
    qapp.processEvents()
    assert not window.isFullScreen()
    assert window._reader_toolbar.isVisible() and window.statusBar().isVisible()
    assert (window.active_page, window.zoom_percent) == (3, 100)

    f11 = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F11, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(window, f11)
    qapp.processEvents()
    assert window.isFullScreen()
    escape = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(window, escape)
    qapp.processEvents()
    assert not window.isFullScreen()
    assert window.database.get_reference(reference_id).last_page == 3
    window.close()


def test_page_change_is_saved_before_background_render_finishes(tmp_path: Path, monkeypatch, qapp) -> None:
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    source = tmp_path / "quick-close.pdf"
    source.write_bytes(b"%PDF-1.4\n%%EOF\n")
    reference_id = database.add_reference("Quick close sample", source, database.categories()[0]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(database_path))

    window = main_window.MainWindow()
    window.show()
    window.active_reference = window.database.get_reference(reference_id)
    window.active_document = FakeDocument()
    window.page_total = 3
    window.active_page = 1
    window.current_page = "reader"
    window._show_page()
    window._set_page(3)

    # Progress is committed synchronously; the worker may still be rendering.
    assert LibraryDatabase(database_path).get_reference(reference_id).last_page == 3
    window.close()
    assert LibraryDatabase(database_path).get_reference(reference_id).last_page == 3
    window._render_pool.waitForDone(2_000)
    qapp.processEvents()
