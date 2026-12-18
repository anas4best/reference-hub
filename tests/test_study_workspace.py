from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from reference_hub.database import LibraryDatabase
from reference_hub.services.personal_notes import NoteConflict, NoteStore
from reference_hub.services.reading_analytics import AnalyticsStore, ReadingTracker
from reference_hub.services.pdf_service import fitz
from reference_hub.ui.notes_workspace import PlainTextEditor
import reference_hub.ui.notes_workspace as notes_ui
import reference_hub.ui.main_window as main_window


class Clock:
    def __init__(self):
        self.seconds = 0.0
        self.start = datetime(2026, 12, 18, 23, 59, 55, tzinfo=timezone.utc)

    def monotonic(self):
        return self.seconds

    def now(self):
        return self.start + timedelta(seconds=self.seconds)

    def step(self, seconds):
        self.seconds += seconds


@pytest.fixture
def library(tmp_path):
    db = LibraryDatabase(tmp_path / "library.sqlite3")
    pdf = tmp_path / "Engineering.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ref = db.add_reference("Engineering", pdf, db.categories()[0]["id"])
    return db, ref


def test_tracking_idle_unique_pages_recovery_and_goals(library):
    db, ref = library
    store, clock = AnalyticsStore(db), Clock()
    tracker = ReadingTracker(store, idle_seconds=12, monotonic=clock.monotonic, now=clock.now)
    tracker.interact(ref, 1)
    clock.step(5)
    tracker.advance()
    tracker.interact(ref, 2)
    clock.step(5)
    tracker.interact(ref, 1)
    tracker.advance()
    clock.step(5)
    tracker.advance()
    clock.step(7)
    tracker.advance()
    assert tracker.session is None
    report = store.report(None, clock.now().date())
    assert report["seconds"] == pytest.approx(22)
    assert report["pages"] == 2 and report["sessions"] == 1
    assert report["references"][0]["unique_pages"] == 2
    assert len(report["activity"]) == 2
    tracker.interact(ref, 2)
    clock.step(5)
    tracker.advance()
    clock.step(500)
    tracker.advance()
    assert tracker.session is None
    report = AnalyticsStore(LibraryDatabase(db.path)).report(None, clock.now().date())
    assert report["seconds"] == pytest.approx(27)
    assert report["pages"] == 3 and report["references"][0]["unique_pages"] == 2
    assert report["subjects"][db.categories()[0]["name"]]["pages"] == 3
    store.set_goal("daily", "pages", 2, True)
    store.set_goal("weekly", "minutes", 10, False)
    assert len(store.goal_progress(clock.now().date())) == 2
    store.set_goal("weekly", "minutes", 20, True)
    assert next(g for g in store.goals() if g["period"] == "weekly")["target"] == 20
    store.set_completed(ref, True)
    assert store.report(None, clock.now().date())["completed"] == 1
    assert store.report(None, clock.now().date())["reading"] == 0
    tracker.interact(ref, 3)
    clock.step(5)
    tracker.advance()
    # Simulate a process crash. A new tracker finalizes at the last checkpoint.
    ReadingTracker(store, monotonic=clock.monotonic, now=clock.now)
    with sqlite3.connect(db.path) as conn:
        ended, last = conn.execute("SELECT ended_at,last_activity_at FROM reading_sessions ORDER BY id DESC LIMIT 1").fetchone()
    assert ended == last


def test_empty_analytics_and_no_inferred_completion(library):
    db, ref = library
    store = AnalyticsStore(db)
    assert store.report(None)["tracking_since"] is None
    store.remember_page_count(ref, 100)
    tracker = ReadingTracker(store)
    tracker.interact(ref, 100)
    tracker.pause()
    report = store.report(7)
    assert report["completed"] == 0
    assert report["references"][0]["unique_pages"] == 1


def test_plain_text_files_conflicts_and_reference_removal(library):
    db, ref = library
    store = NoteStore(db)
    content = "# State space\n\n| a | b |\n|---|---|\n| α | β |\n\n$$ x^2 $$\n\n```python\nprint('✓')\n```"
    note = store.create(ref, "State space", 3, content)
    assert (store.root / note.relative_path).suffix == ".txt"
    assert (store.root / note.relative_path).is_file()
    text, version = store.read(note)
    assert text == content
    version = store.save(note, content + "\nEdited", version)
    store.rename(note.id, "Renamed")
    assert NoteStore(LibraryDatabase(db.path)).list(ref)[0].title == "Renamed"
    (store.root / note.relative_path).write_text("External edit", encoding="utf-8")
    with pytest.raises(NoteConflict):
        store.save(note, "Local edit", version)
    store.save_draft(note.id, "Local edit", version)
    assert store.read_draft(note.id) == ("Local edit", version)
    db.remove_reference(ref)
    orphan = store.list()[0]
    assert orphan.reference_id is None and orphan.page_number == 3
    store.delete(orphan)
    assert not store.list()
    assert not (store.root / note.relative_path).exists()
    assert store.read_draft(note.id) is None


def test_editor_preserves_external_changes_and_recovers_missing_file(library):
    app = QApplication.instance() or QApplication([])
    db, ref = library
    store = NoteStore(db)
    note = store.create(ref, "Draft", content="Original")
    editor = PlainTextEditor(store)
    editor.load(note)
    editor.editor.setPlainText("Local changes")
    path = store.root / note.relative_path
    path.write_text("External changes", encoding="utf-8")
    assert editor.flush() and editor.blocked
    assert path.read_text(encoding="utf-8") == "External changes"
    assert store.read_draft(note.id)[0] == "Local changes"
    path.unlink()
    recovered = PlainTextEditor(store)
    recovered.load(note)
    assert recovered.blocked and recovered.editor.toPlainText() == "Local changes"
    recovered._save_copy()
    assert len(store.list(ref)) == 2
    assert store.read_draft(note.id) is None
    editor.deleteLater()
    recovered.deleteLater()
    app.processEvents()


def test_legacy_notes_migrate_without_overwriting_files_or_metadata(library):
    db, ref = library
    store = NoteStore(db)
    content = "# Heading\r\n\r\n**α** and `code`\n"
    note = store.create(ref, "Legacy", 7, content)
    target = store.root / note.relative_path
    legacy = target.with_suffix(".md")
    target.rename(legacy)
    target.write_text("Unrelated file", encoding="utf-8")
    with db._connect() as conn:
        conn.execute("UPDATE personal_notes SET relative_path = ? WHERE id = ?",
                     (legacy.relative_to(store.root).as_posix(), note.id))
    draft = store.draft_path(note.id).with_suffix(".md")
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft.write_text("Unsaved draft", encoding="utf-8")
    draft.with_suffix(".json").write_text('{"expected":"old"}', encoding="utf-8")
    migrated = NoteStore(LibraryDatabase(db.path))
    result = migrated.get(note.id)
    assert not migrated.migration_errors
    assert result.id == note.id and result.reference_id == ref and result.page_number == 7
    assert result.created_at == note.created_at and result.updated_at == note.updated_at
    assert (migrated.root / result.relative_path).suffix == ".txt"
    assert migrated.read(result)[0] == content
    assert legacy.read_bytes() == content.encode()
    assert target.read_text() == "Unrelated file"
    assert migrated.read_draft(note.id) == ("Unsaved draft", "old")
    assert NoteStore(db).get(note.id) == result
    migrated.clear_draft(note.id)
    assert not draft.exists()


def test_failed_migration_keeps_mapping_and_retries(library):
    db, ref = library
    store = NoteStore(db)
    note = store.create(ref, "Missing", content="Recover me")
    target = store.root / note.relative_path
    legacy = target.with_suffix(".md")
    target.rename(legacy)
    with db._connect() as conn:
        conn.execute("UPDATE personal_notes SET relative_path = ? WHERE id = ?",
                     (legacy.relative_to(store.root).as_posix(), note.id))
    saved = legacy.read_bytes()
    legacy.unlink()
    failed = NoteStore(db)
    assert failed.migration_errors
    assert failed.get(note.id).relative_path.endswith(".md")
    legacy.write_bytes(saved)
    retried = NoteStore(db)
    assert not retried.migration_errors
    assert retried.read(retried.get(note.id))[0] == "Recover me"


def test_notes_workspace_create_edit_rename_browse_delete(library, monkeypatch):
    app = QApplication.instance() or QApplication([])
    db, ref = library
    store = NoteStore(db)
    workspace = notes_ui.NotesWorkspace(store, ref, lambda: 4)
    monkeypatch.setattr(notes_ui.QInputDialog, "getText", lambda *args, **kwargs: ("First note", True))
    workspace._new()
    note = store.get(workspace.current_id)
    assert note.reference_id == ref and note.page_number == 4
    workspace.editor.editor.setPlainText("Plain **literal** text\nα")
    assert workspace.flush()
    monkeypatch.setattr(notes_ui.QInputDialog, "getText", lambda *args, **kwargs: ("Renamed", True))
    workspace._rename()
    assert store.get(note.id).title == "Renamed"
    browser = notes_ui.NotesWorkspace(NoteStore(LibraryDatabase(db.path)))
    assert browser.current_id == note.id
    assert browser.editor.editor.toPlainText() == "Plain **literal** text\nα"
    monkeypatch.setattr(notes_ui.QMessageBox, "question",
                        lambda *args, **kwargs: notes_ui.QMessageBox.StandardButton.Yes)
    browser._delete()
    assert not store.list()
    assert not (store.root / note.relative_path).exists()
    workspace.deleteLater()
    browser.deleteLater()
    app.processEvents()


def wait(app, predicate, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Timed out waiting for workspace")


def test_split_notes_and_analytics_in_reader(tmp_path: Path, monkeypatch):
    if fitz is None:
        pytest.skip("PyMuPDF is required")
    pdf = tmp_path / "Study.pdf"
    with fitz.open() as doc:
        for i in range(3):
            doc.new_page().insert_text((72, 72), f"Control systems {i + 1}")
        doc.set_toc([[1, "Chapter", 2]])
        doc.save(str(pdf))
    db_path = tmp_path / "library.sqlite3"
    db = LibraryDatabase(db_path)
    ref = db.add_reference("Study", pdf, db.categories()[0]["id"])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db_path))
    app = QApplication.instance() or QApplication([])
    window = main_window.MainWindow()
    window.show()
    window._open_reference(ref)
    wait(app, lambda: not window._render_job_active and window._reader_image.has_page_geometry)
    window._set_page(2)
    wait(app, lambda: not window._render_job_active and window._reader_image.has_page_geometry)
    window._set_zoom(150)
    wait(app, lambda: not window._render_job_active and window._reader_image.has_page_geometry)
    generation = window._render_generation
    window._notes_normal_toggle.click()
    notes = window._split_notes
    assert notes and window.active_page == 2 and window.zoom_percent == 150
    assert window._render_generation == generation
    note = window.note_store.create(ref, "Chapter notes", 2)
    notes.select_note(note.id)
    notes.editor.editor.setPlainText("# Notes\n\n$E=mc^2$\n")
    wait(app, lambda: not notes.editor.dirty)
    assert window.note_store.read(note)[0].startswith("# Notes")
    assert notes.editor.editor.toPlainText() == "# Notes\n\n$E=mc^2$\n"
    window._reader_splitter.setSizes([500, 400])
    window._toggle_notes(False)
    window._enter_fullscreen()
    window._toggle_notes(True)
    assert window.active_page == 2 and window.zoom_percent == 150 and notes.isVisible()
    window._toggle_notes(False)
    window._exit_fullscreen()
    window._close_reader()
    window._navigate("analytics")
    assert window.current_page == "analytics"
    window._navigate("notes")
    assert window._notes_workspace.current_id == note.id
    window.close()
    restarted = main_window.MainWindow()
    restarted._navigate("notes")
    assert restarted._notes_workspace.editor.editor.toPlainText().startswith("# Notes")
    restarted.close()
