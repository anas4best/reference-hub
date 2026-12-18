from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from reference_hub.database import LibraryDatabase
from reference_hub.services.personal_notes import NoteStore
import reference_hub.storage as storage


def test_platform_data_locations(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(storage, "sys", SimpleNamespace(platform="linux"))
    assert storage.app_data_dir() == tmp_path / "xdg" / "Reference Hub"
    assert storage.prepare_app_data_dir() == storage.app_data_dir()
    monkeypatch.setattr(storage, "sys", SimpleNamespace(platform="win32"))
    assert storage.app_data_dir() == tmp_path / "local" / "Reference Hub"


def test_relative_data_environment_does_not_use_install_directory(monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", "relative-data")
    monkeypatch.setenv("LOCALAPPDATA", "relative-data")
    monkeypatch.setattr(storage, "sys", SimpleNamespace(platform="linux"))
    assert storage.app_data_dir() == Path.home() / ".local" / "share" / "Reference Hub"
    monkeypatch.setattr(storage, "sys", SimpleNamespace(platform="win32"))
    assert storage.app_data_dir() == Path.home() / "AppData" / "Local" / "Reference Hub"


def test_windows_legacy_migration_backs_up_database_and_notes(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "legacy"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(storage, "sys", SimpleNamespace(platform="win32"))
    legacy = tmp_path / "legacy" / "Reference Hub"
    db = LibraryDatabase(legacy / storage.DATABASE_NAME)
    pdf = tmp_path / "Engineering – sample.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ref = db.add_reference("Engineering", pdf, db.categories()[0]["id"])
    db.save_progress(ref, 7)
    notes = NoteStore(db)
    note = notes.create(ref, "Study", 7, "α β")
    destination = storage.prepare_app_data_dir()
    assert destination == tmp_path / "local" / "Reference Hub"
    assert (legacy / storage.DATABASE_NAME).is_file()
    backups = list(legacy.parent.glob("Reference Hub backup-*"))
    assert len(backups) == 1
    for folder in (backups[0], destination):
        restored = LibraryDatabase(folder / storage.DATABASE_NAME)
        assert restored.get_reference(ref).last_page == 7
        assert NoteStore(restored).read(NoteStore(restored).get(note.id))[0] == "α β"
    assert storage.prepare_app_data_dir() == destination
    assert len(list(legacy.parent.glob("Reference Hub backup-*"))) == 1


def test_windows_migration_does_not_overwrite_existing_files(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "legacy"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(storage, "sys", SimpleNamespace(platform="win32"))
    legacy = tmp_path / "legacy" / "Reference Hub"
    LibraryDatabase(legacy / storage.DATABASE_NAME)
    destination = storage.app_data_dir()
    destination.mkdir(parents=True)
    (destination / "existing.txt").write_text("Keep me", encoding="utf-8")
    with pytest.raises(OSError, match="nonempty"):
        storage.prepare_app_data_dir()
    assert (destination / "existing.txt").read_text(encoding="utf-8") == "Keep me"
    assert (legacy / storage.DATABASE_NAME).is_file()


def test_legacy_schema_is_backed_up_before_upgrade(tmp_path):
    path = tmp_path / "library.sqlite3"
    db = LibraryDatabase(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("DROP TABLE workspace_settings")
        conn.commit()
    LibraryDatabase(path)
    backups = list(tmp_path.glob("library.backup-*.sqlite3"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as conn:
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_settings'").fetchone()
    assert db.categories()


def test_legacy_note_mapping_is_backed_up_before_migration(tmp_path):
    db = LibraryDatabase(tmp_path / storage.DATABASE_NAME)
    pdf = tmp_path / "sample.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ref = db.add_reference("Sample", pdf, db.categories()[0]["id"])
    store = NoteStore(db)
    note = store.create(ref, "Legacy", content="Original α")
    current = store.root / note.relative_path
    legacy = current.with_suffix(".md")
    current.rename(legacy)
    legacy_path = legacy.relative_to(store.root).as_posix()
    with db._connect() as conn:
        conn.execute("UPDATE personal_notes SET relative_path = ? WHERE id = ?", (legacy_path, note.id))
    migrated = NoteStore(db)
    backups = list(tmp_path.glob("reference_hub.backup-*.sqlite3"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as conn:
        assert conn.execute("SELECT relative_path FROM personal_notes WHERE id = ?", (note.id,)).fetchone()[0] == legacy_path
    assert legacy.read_text(encoding="utf-8") == "Original α"
    assert migrated.read(migrated.get(note.id))[0] == "Original α"
