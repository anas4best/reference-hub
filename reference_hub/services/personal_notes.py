"""Plain-text notes and their persistent library metadata."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import uuid

from reference_hub.database import LibraryDatabase, utc_now
from reference_hub.storage import backup_database_file


class NoteConflict(Exception):
    """The note file changed since it was opened."""


@dataclass(frozen=True)
class PersonalNote:
    id: str
    reference_id: int | None
    category_id: int | None
    reference_title: str
    category_name: str
    page_number: int | None
    title: str
    relative_path: str
    created_at: str
    updated_at: str


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_name(text: str) -> str:
    return re.sub(r"[^\w-]+", "_", text.strip(), flags=re.UNICODE).strip("_")[:48] or "note"


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".writing-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


class NoteStore:
    def __init__(self, database: LibraryDatabase) -> None:
        self.db = database
        self.root = database.path.parent / "Notes"
        self.migration_errors: list[str] = []
        self._migration_backup_ready = False
        self._migrate_legacy_notes()

    def _migrate_legacy_notes(self) -> None:
        with self.db._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM personal_notes WHERE lower(relative_path) LIKE '%.md'"
            ).fetchall()
        for row in rows:
            try:
                self._migrate_note(row["id"])
            except (OSError, sqlite3.Error, ValueError) as error:
                self.migration_errors.append(f"{row['id']}: {error}")

    def _migrate_note(self, note_id: str) -> None:
        # Copy first, then update the mapping. Keep the original as a recovery copy.
        # Exclusive creation also protects any unrelated .txt file at the destination.
        if not self._migration_backup_ready:
            backup_database_file(self.db.path)
            self._migration_backup_ready = True
        with self.db._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT relative_path FROM personal_notes WHERE id = ?", (note_id,)).fetchone()
            if not row:
                raise FileNotFoundError("This note no longer exists.")
            relative = Path(row["relative_path"])
            if relative.suffix.lower() != ".md":
                return
            source = self.root / relative
            data = source.read_bytes()
            destination = relative.with_suffix(".txt")
            while True:
                target = self.root / destination
                try:
                    with target.open("xb") as stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(stream.fileno())
                    break
                except FileExistsError:
                    destination = relative.with_name(f"{relative.stem}_{uuid.uuid4().hex}.txt")
            conn.execute("UPDATE personal_notes SET relative_path = ? WHERE id = ?",
                         (destination.as_posix(), note_id))

    def list(self, reference_id: int | None = None, category_id: int | None = None) -> list[PersonalNote]:
        clauses, args = [], []
        if reference_id is not None:
            clauses.append("n.reference_id = ?")
            args.append(reference_id)
        if category_id is not None:
            clauses.append("COALESCE(r.category_id, n.category_id) = ?")
            args.append(category_id)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.db._connect() as conn:
            rows = conn.execute(
                """SELECT n.id, n.reference_id, COALESCE(r.category_id,n.category_id) AS category_id,
                   COALESCE(r.title,n.reference_title) AS reference_title,
                   COALESCE(c.name,n.category_name) AS category_name, n.page_number, n.title,
                   n.relative_path, n.created_at, n.updated_at
                   FROM personal_notes n LEFT JOIN library_references r ON r.id=n.reference_id
                   LEFT JOIN categories c ON c.id=COALESCE(r.category_id,n.category_id)"""
                + where + " ORDER BY n.updated_at DESC, n.title", args).fetchall()
        return [PersonalNote(**dict(row)) for row in rows]

    def get(self, note_id: str) -> PersonalNote:
        with self.db._connect() as conn:
            row = conn.execute("SELECT * FROM personal_notes WHERE id = ?", (note_id,)).fetchone()
        if not row:
            raise FileNotFoundError("This note no longer exists.")
        return PersonalNote(**dict(row))

    def create(self, reference_id: int, title: str, page: int | None = None, content: str = "") -> PersonalNote:
        title = title.strip()
        if not title or (page is not None and page < 1):
            raise ValueError("Enter a title and a valid page number.")
        ref = self.db.get_reference(reference_id)
        if not ref:
            raise ValueError("This reference no longer exists.")
        note_id = uuid.uuid4().hex
        relative = Path(f"{safe_name(ref.category_name)}_{ref.category_id}") / f"reference_{ref.id}" / f"{safe_name(title)}_{note_id}.txt"
        stamp = utc_now()
        path = self.root / relative
        atomic_write(path, content.encode("utf-8"))
        try:
            with self.db._connect() as conn:
                conn.execute("INSERT INTO personal_notes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (note_id, ref.id, ref.category_id, ref.title, ref.category_name, page, title,
                              relative.as_posix(), stamp, stamp))
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return self.get(note_id)

    def read(self, note: PersonalNote) -> tuple[str, str]:
        data = (self.root / note.relative_path).read_bytes()
        return data.decode("utf-8"), fingerprint(data)

    def save(self, note: PersonalNote, content: str, expected: str) -> str:
        if Path(note.relative_path).suffix.lower() == ".md":
            self._migrate_note(note.id)
            note = self.get(note.id)
        path = self.root / note.relative_path
        if not path.exists() or fingerprint(path.read_bytes()) != expected:
            raise NoteConflict("This note file changed outside Reference Hub.")
        data = content.encode("utf-8")
        atomic_write(path, data)
        with self.db._connect() as conn:
            conn.execute("UPDATE personal_notes SET updated_at = ? WHERE id = ?", (utc_now(), note.id))
        self.clear_draft(note.id)
        return fingerprint(data)

    def rename(self, note_id: str, title: str) -> None:
        if not title.strip():
            raise ValueError("Enter a note title.")
        with self.db._connect() as conn:
            conn.execute("UPDATE personal_notes SET title = ?, updated_at = ? WHERE id = ?",
                         (title.strip(), utc_now(), note_id))

    def delete(self, note: PersonalNote) -> None:
        path = self.root / note.relative_path
        trash = self.root / ".trash" / f"{note.id}.txt"
        moved = path.exists()
        if moved:
            trash.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, trash)
        try:
            with self.db._connect() as conn:
                conn.execute("DELETE FROM personal_notes WHERE id = ?", (note.id,))
        except Exception:
            if moved:
                os.replace(trash, path)
            raise
        self.clear_draft(note.id)

    def draft_path(self, note_id: str) -> Path:
        return self.root / ".drafts" / f"{note_id}.txt"

    def save_draft(self, note_id: str, content: str, expected: str) -> None:
        atomic_write(self.draft_path(note_id), content.encode("utf-8"))
        atomic_write(self.draft_path(note_id).with_suffix(".json"), json.dumps({"expected": expected}).encode())

    def read_draft(self, note_id: str) -> tuple[str, str] | None:
        path = self.draft_path(note_id)
        if not path.exists():
            path = path.with_suffix(".md")
            if not path.exists():
                return None
        metadata = path.with_suffix(".json")
        expected = json.loads(metadata.read_text())["expected"] if metadata.exists() else ""
        return path.read_text(encoding="utf-8"), expected

    def clear_draft(self, note_id: str) -> None:
        self.draft_path(note_id).unlink(missing_ok=True)
        self.draft_path(note_id).with_suffix(".md").unlink(missing_ok=True)
        self.draft_path(note_id).with_suffix(".json").unlink(missing_ok=True)
