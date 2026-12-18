from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from reference_hub.database import LibraryDatabase
from reference_hub.services.pdf_service import PdfDocument, PdfWord, fitz
from reference_hub.services.pdf_study_worker import page_matches
import reference_hub.ui.main_window as main_window


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def pdfs(tmp_path: Path):
    if fitz is None:
        pytest.skip("PyMuPDF is required for outline fixtures")
    outlined = tmp_path / "Engineering outline.pdf"
    plain = tmp_path / "No outline.pdf"
    for path, outline in ((outlined, True), (plain, False)):
        with fitz.open() as doc:
            for page in range(4):
                doc.new_page().insert_text((72, 72), f"Control systems page {page + 1}. Control response.")
            if outline:
                doc.set_toc([[1, "Introduction", 1], [2, "Models", 2], [1, "Feedback", 4]])
            doc.save(str(path))
    return outlined, plain


def wait_for(app, predicate, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            app.processEvents()
            return
        time.sleep(0.005)
    raise AssertionError("Timed out waiting for the reader")


def wait_page(app, window, page):
    wait_for(app, lambda: window.active_page == page and not window._render_job_active
             and window._reader_image is not None and window._reader_image.has_page_geometry)


def test_bookmark_migration_preserves_existing_data(tmp_path):
    path = tmp_path / "old.sqlite3"
    source = tmp_path / "book.pdf"
    source.write_bytes(b"%PDF-1.4\n%%EOF")
    db = LibraryDatabase(path)
    ref = db.add_reference("Book", source, db.categories()[0]["id"])
    db.save_progress(ref, 3)
    db.add_annotation(ref, 2, "page_note", "Existing note")
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE bookmarks")
    migrated = LibraryDatabase(path)
    assert migrated.get_reference(ref).last_page == 3
    assert migrated.list_annotations(ref)[0].content == "Existing note"
    assert migrated.add_bookmark(ref, 2)
    assert not migrated.add_bookmark(ref, 2)
    assert LibraryDatabase(path).list_bookmarks(ref) == [2]


def test_casefold_search_snippets_and_geometry():
    words = (PdfWord("Straße", 1, 2, 30, 12), PdfWord("CONTROL", 35, 2, 75, 12),
             PdfWord("control", 1, 15, 30, 25))
    matches = page_matches(words, "control", 2)
    assert len(matches) == 2 and matches[0]["match"] == "CONTROL"
    assert matches[1]["positions"] == [(1, 15, 30, 25)]
    assert page_matches(words, "STRASSE", 2)[0]["match"] == "Straße"
    assert page_matches(words, "  ", 2) == []


def test_study_worker_reports_missing_pdf(tmp_path):
    import json
    import subprocess
    import sys

    request = {"path": str(tmp_path / "missing.pdf"), "operation": "search", "query": "word"}
    result = subprocess.run([sys.executable, "-m", "reference_hub.services.pdf_study_worker"],
                            input=json.dumps(request) + "\n", text=True, capture_output=True, timeout=10)
    assert result.returncode != 0
    assert any(json.loads(line)["type"] == "error" for line in result.stdout.splitlines() if line.startswith("{"))


def test_study_tools_in_reader_and_restart(tmp_path, monkeypatch, app, pdfs):
    outlined, plain = pdfs
    db_path = tmp_path / "library.sqlite3"
    db = LibraryDatabase(db_path)
    category = db.categories()[0]["id"]
    first = db.add_reference("Outline", outlined, category)
    second = db.add_reference("Plain", plain, category)
    db.add_annotation(first, 2, "page_note", "An existing note")
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db_path))
    window = main_window.MainWindow()
    window.show()
    window._open_reference(first)
    wait_page(app, window, 1)
    window._study_toggle.click()
    panel = window._study_panel
    wait_for(app, lambda: panel.outline_loaded)
    assert panel.tree.topLevelItemCount() == 2
    chapter = panel.tree.topLevelItem(0)
    assert chapter.childCount() == 1
    chapter.setExpanded(False)
    assert not chapter.isExpanded()
    chapter.setExpanded(True)
    panel.tree.itemClicked.emit(chapter.child(0), 0)
    wait_page(app, window, 2)
    assert window._reader_image._annotations[0].content == "An existing note"
    panel.tabs.setCurrentIndex(1)
    panel.add_button.click()
    panel.add_button.click()
    assert db.list_bookmarks(first) == [2]
    window._set_page(4)
    wait_page(app, window, 4)
    panel.add_button.click()
    assert db.list_bookmarks(first) == [2, 4]
    panel.bookmarks.setCurrentRow(0)
    panel.bookmarks.itemClicked.emit(panel.bookmarks.item(0))
    wait_page(app, window, 2)
    panel.bookmarks.setCurrentRow(1)
    panel.remove_button.click()
    assert db.list_bookmarks(first) == [2]
    window._enter_fullscreen()
    assert window.isFullScreen() and panel.isVisible()
    panel.tabs.setCurrentIndex(2)
    panel.query.setText("control")
    panel.start_search()
    wait_for(app, lambda: panel.search_worker is None)
    assert len(panel.results) == 8
    assert {result["page"] for result in panel.results} == {1, 2, 3, 4}
    assert "Control" in panel.results[0]["match"]
    for expected in range(8):
        panel.next.click()
        result = panel.results[expected]
        wait_page(app, window, result["page"])
        assert window._reader_image._search_matches
    panel.previous.click()
    wait_page(app, window, 4)
    window._set_zoom(150)
    wait_page(app, window, 4)
    assert window._reader_image._search_matches
    window._exit_fullscreen()
    panel.query.setText("no such phrase")
    panel.start_search()
    wait_for(app, lambda: panel.search_worker is None)
    assert "No matches" in panel.search_status.text()
    panel.query.clear()
    panel.start_search()
    assert "Enter text" in panel.search_status.text()
    window._close_reader()
    window._open_reference(second)
    wait_page(app, window, 1)
    window._study_toggle.click()
    plain_panel = window._study_panel
    wait_for(app, lambda: plain_panel.outline_loaded)
    assert "no built-in" in plain_panel.outline_status.text()
    assert db.list_bookmarks(second) == []
    window.close()

    reopened = main_window.MainWindow()
    reopened.show()
    reopened._open_reference(first)
    wait_page(app, reopened, db.get_reference(first).last_page)
    assert reopened.database.list_bookmarks(first) == [2]
    reopened.close()


def test_large_pdf_search_worker(tmp_path):
    if fitz is None:
        pytest.skip("PyMuPDF is required")
    path = tmp_path / "large.pdf"
    with fitz.open() as doc:
        for i in range(300):
            doc.new_page().insert_text((72, 72), f"Repeated engineering term {i}")
        doc.save(str(path))
    # The same worker is used by the asynchronous reader process.
    import subprocess
    import sys
    import json
    request = {"path": str(path), "operation": "search", "query": "ENGINEERING"}
    result = subprocess.run([sys.executable, "-m", "reference_hub.services.pdf_study_worker"],
                            input=json.dumps(request) + "\n", text=True, capture_output=True, timeout=30, check=True)
    messages = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    assert sum(len(m["items"]) for m in messages if m["type"] == "matches") == 300
    assert messages[-1]["type"] == "done"
