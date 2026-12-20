"""SQLite persistence for the library and reading progress."""

from __future__ import annotations

import json
import math
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from reference_hub.storage import app_data_dir, backup_database_file, prepare_app_data_dir


DEFAULT_CATEGORIES = (
    "Aerodynamics",
    "Control Systems",
    "Robotics",
    "GNC",
    "Astrodynamics",
)

ANNOTATION_KINDS = frozenset(
    {"highlight", "text_note", "page_note", "area_note", "underline", "strikeout", "pen", "pin_note"}
)
ANNOTATION_COLORS = frozenset({"yellow", "green", "blue"})


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Reference:
    id: int
    title: str
    file_path: str
    category_id: int
    category_name: str
    last_page: int
    last_opened_at: str | None

    @property
    def path(self) -> Path:
        return Path(self.file_path)


@dataclass(frozen=True)
class Annotation:
    id: int
    reference_id: int
    page_number: int
    kind: str
    content: str
    selected_text: str | None
    color: str | None
    # Rectangles are stored as PDF page coordinates in top-left-origin points.
    positions: list[tuple[float, float, float, float]]
    stroke_points: list[tuple[float, float]]
    created_at: str
    updated_at: str


class LibraryDatabase:
    """Small SQLite repository; all page numbers are stored 1-based."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (prepare_app_data_dir() / "reference_hub.sqlite3")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        if self.path.is_file() and self.path.stat().st_size:
            with self._connect() as connection:
                tables = {row["name"]: row["sql"] or "" for row in connection.execute(
                    "SELECT name, sql FROM sqlite_master WHERE type = 'table'"
                )}
            required = {"categories", "library_references", "reading_progress", "bookmarks", "annotations",
                        "reading_sessions", "session_pages", "reading_activity", "reading_goals",
                        "reading_completions", "reference_page_counts", "personal_notes", "workspace_settings",
                        "pdf_annotation_links", "pdf_sync_documents"}
            annotations = tables.get("annotations", "")
            links = tables.get("pdf_annotation_links", "")
            if tables and (not required.issubset(tables) or "'strikeout'" not in annotations or "stroke_json" not in annotations
                           or "PRIMARY KEY(reference_id, native_id)" not in links):
                backup_database_file(self.path)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS categories (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE
                );
                CREATE TABLE IF NOT EXISTS library_references (
                    id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    category_id INTEGER NOT NULL REFERENCES categories(id),
                    created_at TEXT NOT NULL,
                    last_opened_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_references_category
                    ON library_references(category_id);
                CREATE INDEX IF NOT EXISTS idx_references_recent
                    ON library_references(last_opened_at DESC);
                CREATE TABLE IF NOT EXISTS reading_progress (
                    reference_id INTEGER PRIMARY KEY REFERENCES library_references(id) ON DELETE CASCADE,
                    last_page INTEGER NOT NULL DEFAULT 1 CHECK(last_page >= 1),
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS bookmarks (
                    reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                    page_number INTEGER NOT NULL CHECK(page_number >= 1),
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(reference_id, page_number)
                );
                CREATE TABLE IF NOT EXISTS page_rotations (
                    reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                    page_number INTEGER NOT NULL CHECK(page_number >= 1),
                    rotation INTEGER NOT NULL CHECK(rotation IN (90, 180, 270)),
                    PRIMARY KEY(reference_id, page_number)
                );
                CREATE TABLE IF NOT EXISTS reading_sessions (
                    id INTEGER PRIMARY KEY,
                    reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                    started_at TEXT NOT NULL,
                    last_activity_at TEXT NOT NULL,
                    ended_at TEXT,
                    seconds REAL NOT NULL DEFAULT 0 CHECK(seconds >= 0)
                );
                CREATE TABLE IF NOT EXISTS session_pages (
                    session_id INTEGER NOT NULL REFERENCES reading_sessions(id) ON DELETE CASCADE,
                    page_number INTEGER NOT NULL CHECK(page_number >= 1),
                    visited_at TEXT NOT NULL,
                    PRIMARY KEY(session_id, page_number)
                );
                CREATE TABLE IF NOT EXISTS reading_activity (
                    session_id INTEGER NOT NULL REFERENCES reading_sessions(id) ON DELETE CASCADE,
                    day TEXT NOT NULL,
                    seconds REAL NOT NULL DEFAULT 0 CHECK(seconds >= 0),
                    PRIMARY KEY(session_id, day)
                );
                CREATE TABLE IF NOT EXISTS reading_goals (
                    id INTEGER PRIMARY KEY,
                    period TEXT NOT NULL CHECK(period IN ('daily', 'weekly')),
                    metric TEXT NOT NULL CHECK(metric IN ('minutes', 'pages')),
                    target INTEGER NOT NULL CHECK(target > 0),
                    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0, 1)),
                    UNIQUE(period, metric)
                );
                CREATE TABLE IF NOT EXISTS reading_completions (
                    reference_id INTEGER PRIMARY KEY REFERENCES library_references(id) ON DELETE CASCADE,
                    completed_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reference_page_counts (
                    reference_id INTEGER PRIMARY KEY REFERENCES library_references(id) ON DELETE CASCADE,
                    total_pages INTEGER NOT NULL CHECK(total_pages >= 1)
                );
                CREATE TABLE IF NOT EXISTS personal_notes (
                    id TEXT PRIMARY KEY,
                    reference_id INTEGER REFERENCES library_references(id) ON DELETE SET NULL,
                    category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
                    reference_title TEXT NOT NULL,
                    category_name TEXT NOT NULL,
                    page_number INTEGER CHECK(page_number IS NULL OR page_number >= 1),
                    title TEXT NOT NULL,
                    relative_path TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_notes_reference ON personal_notes(reference_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_sessions_reference ON reading_sessions(reference_id, started_at);
                CREATE TABLE IF NOT EXISTS workspace_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS annotations (
                    id INTEGER PRIMARY KEY,
                    reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                    page_number INTEGER NOT NULL CHECK(page_number >= 1),
                    kind TEXT NOT NULL CHECK(kind IN ('highlight', 'text_note', 'page_note', 'area_note', 'underline', 'strikeout', 'pen', 'pin_note')),
                    content TEXT NOT NULL DEFAULT '',
                    selected_text TEXT,
                    color TEXT,
                    positions_json TEXT NOT NULL DEFAULT '[]',
                    stroke_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_annotations_reference_page
                    ON annotations(reference_id, page_number, id);
                """
            )
            schema = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'annotations'"
            ).fetchone()[0]
            if "'pen'" not in schema or "stroke_json" not in schema:
                connection.execute(
                    """CREATE TABLE annotations_v2 (
                        id INTEGER PRIMARY KEY,
                        reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                        page_number INTEGER NOT NULL CHECK(page_number >= 1),
                        kind TEXT NOT NULL CHECK(kind IN ('highlight', 'text_note', 'page_note', 'area_note', 'underline', 'strikeout', 'pen', 'pin_note')),
                        content TEXT NOT NULL DEFAULT '',
                        selected_text TEXT,
                        color TEXT,
                        positions_json TEXT NOT NULL DEFAULT '[]',
                        stroke_json TEXT NOT NULL DEFAULT '[]',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )"""
                )
                connection.execute(
                    """INSERT INTO annotations_v2(
                           id, reference_id, page_number, kind, content, selected_text,
                           color, positions_json, stroke_json, created_at, updated_at
                       ) SELECT id, reference_id, page_number, kind, content, selected_text,
                                color, positions_json, '[]', created_at, updated_at
                         FROM annotations"""
                )
                connection.execute("DROP TABLE annotations")
                connection.execute("ALTER TABLE annotations_v2 RENAME TO annotations")
                connection.execute(
                    "CREATE INDEX idx_annotations_reference_page ON annotations(reference_id, page_number, id)"
                )
            elif "'strikeout'" not in schema:
                connection.execute(
                    """CREATE TABLE annotations_v3 (
                        id INTEGER PRIMARY KEY,
                        reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                        page_number INTEGER NOT NULL CHECK(page_number >= 1),
                        kind TEXT NOT NULL CHECK(kind IN ('highlight', 'text_note', 'page_note', 'area_note', 'underline', 'strikeout', 'pen', 'pin_note')),
                        content TEXT NOT NULL DEFAULT '', selected_text TEXT, color TEXT,
                        positions_json TEXT NOT NULL DEFAULT '[]', stroke_json TEXT NOT NULL DEFAULT '[]',
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                    )"""
                )
                connection.execute("INSERT INTO annotations_v3 SELECT * FROM annotations")
                connection.execute("DROP TABLE annotations")
                connection.execute("ALTER TABLE annotations_v3 RENAME TO annotations")
                connection.execute("CREATE INDEX idx_annotations_reference_page ON annotations(reference_id, page_number, id)")
            links_schema = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'pdf_annotation_links'"
            ).fetchone()
            if links_schema and "PRIMARY KEY(reference_id, native_id)" not in links_schema["sql"]:
                connection.executescript("""
                    DROP TRIGGER IF EXISTS pdf_annotation_insert;
                    DROP TRIGGER IF EXISTS pdf_annotation_update;
                    DROP TRIGGER IF EXISTS pdf_annotation_delete;
                    ALTER TABLE pdf_annotation_links RENAME TO pdf_annotation_links_old;
                    CREATE TABLE pdf_annotation_links (
                        native_id TEXT NOT NULL,
                        reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                        annotation_id INTEGER, page_number INTEGER NOT NULL,
                        revision INTEGER NOT NULL DEFAULT 1, pending INTEGER NOT NULL DEFAULT 1,
                        applied_signature TEXT, PRIMARY KEY(reference_id, native_id),
                        UNIQUE(reference_id, annotation_id)
                    );
                    INSERT INTO pdf_annotation_links SELECT * FROM pdf_annotation_links_old;
                    DROP TABLE pdf_annotation_links_old;
                """)
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS pdf_annotation_links (
                    native_id TEXT NOT NULL,
                    reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                    annotation_id INTEGER,
                    page_number INTEGER NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1,
                    pending INTEGER NOT NULL DEFAULT 1,
                    applied_signature TEXT,
                    PRIMARY KEY(reference_id, native_id), UNIQUE(reference_id, annotation_id)
                );
                CREATE TABLE IF NOT EXISTS pdf_sync_documents (
                    reference_id INTEGER PRIMARY KEY REFERENCES library_references(id) ON DELETE CASCADE,
                    file_hash TEXT, backup_path TEXT, staged_json TEXT
                );
                CREATE TRIGGER IF NOT EXISTS pdf_annotation_insert AFTER INSERT ON annotations BEGIN
                    INSERT INTO pdf_annotation_links(native_id, reference_id, annotation_id, page_number)
                    VALUES (lower(hex(randomblob(16))), NEW.reference_id, NEW.id, NEW.page_number);
                END;
                CREATE TRIGGER IF NOT EXISTS pdf_annotation_update AFTER UPDATE ON annotations BEGIN
                    UPDATE pdf_annotation_links SET revision = revision + 1, pending = 1
                    WHERE reference_id = NEW.reference_id AND annotation_id = NEW.id;
                END;
                CREATE TRIGGER IF NOT EXISTS pdf_annotation_delete AFTER DELETE ON annotations BEGIN
                    UPDATE pdf_annotation_links SET annotation_id = NULL, revision = revision + 1, pending = 1
                    WHERE reference_id = OLD.reference_id AND annotation_id = OLD.id;
                END;
                INSERT OR IGNORE INTO pdf_annotation_links(native_id, reference_id, annotation_id, page_number)
                    SELECT lower(hex(randomblob(16))), reference_id, id, page_number FROM annotations
                    WHERE NOT EXISTS (SELECT 1 FROM pdf_annotation_links l
                        WHERE l.reference_id = annotations.reference_id AND l.annotation_id = annotations.id);
            """)
            rows = connection.execute("SELECT COUNT(*) AS total FROM categories").fetchone()
            if rows["total"] == 0:
                connection.executemany(
                    "INSERT INTO categories(name) VALUES (?)",
                    ((name,) for name in DEFAULT_CATEGORIES),
                )

    @staticmethod
    def _reference(row: sqlite3.Row) -> Reference:
        return Reference(
            id=row["id"],
            title=row["title"],
            file_path=row["file_path"],
            category_id=row["category_id"],
            category_name=row["category_name"],
            last_page=row["last_page"] or 1,
            last_opened_at=row["last_opened_at"],
        )

    @staticmethod
    def _select() -> str:
        return """
            SELECT r.id, r.title, r.file_path, r.category_id, c.name AS category_name,
                   COALESCE(p.last_page, 1) AS last_page, r.last_opened_at
            FROM library_references r
            JOIN categories c ON c.id = r.category_id
            LEFT JOIN reading_progress p ON p.reference_id = r.id
        """

    def categories(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT c.id, c.name, COUNT(r.id) AS reference_count
                FROM categories c
                LEFT JOIN library_references r ON r.category_id = c.id
                GROUP BY c.id
                ORDER BY c.name COLLATE NOCASE
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def add_category(self, name: str) -> int:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Enter a subject name.")
        with self._connect() as connection:
            cursor = connection.execute("INSERT INTO categories(name) VALUES (?)", (cleaned,))
            return int(cursor.lastrowid)

    def rename_category(self, category_id: int, name: str) -> None:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Enter a subject name.")
        with self._connect() as connection:
            connection.execute("UPDATE categories SET name = ? WHERE id = ?", (cleaned, category_id))

    def remove_category(self, category_id: int) -> None:
        with self._connect() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM library_references WHERE category_id = ?", (category_id,)
            ).fetchone()[0]
            if count:
                raise ValueError("Move or remove this subject's references before deleting it.")
            connection.execute("DELETE FROM categories WHERE id = ?", (category_id,))

    def add_reference(self, title: str, file_path: Path, category_id: int) -> int:
        cleaned = title.strip()
        if not cleaned:
            raise ValueError("Enter a reference title.")
        resolved_path = file_path.expanduser().resolve()
        if resolved_path.suffix.lower() != ".pdf":
            raise ValueError("Choose a file with a .pdf extension.")
        if not resolved_path.is_file():
            raise ValueError("The selected PDF file does not exist or is not readable.")
        path = str(resolved_path)
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT title FROM library_references WHERE file_path = ?", (path,)
            ).fetchone()
            if not existing and os.name == "nt":
                # Windows paths are normally case-insensitive, including non-ASCII names.
                existing = next((row for row in connection.execute(
                    "SELECT title, file_path FROM library_references"
                ) if os.path.normcase(row["file_path"]) == os.path.normcase(path)), None)
            if existing:
                raise ValueError(f"This PDF is already in your library as “{existing['title']}”.")
            cursor = connection.execute(
                """INSERT INTO library_references(title, file_path, category_id, created_at)
                   VALUES (?, ?, ?, ?)""",
                (cleaned, path, category_id, utc_now()),
            )
            reference_id = int(cursor.lastrowid)
            connection.execute(
                "INSERT INTO reading_progress(reference_id, last_page, updated_at) VALUES (?, 1, ?)",
                (reference_id, utc_now()),
            )
            return reference_id

    def update_reference(
        self, reference_id: int, title: str, category_id: int, file_path: Path | None = None
    ) -> None:
        cleaned = title.strip()
        if not cleaned:
            raise ValueError("Enter a reference title.")
        with self._connect() as connection:
            if file_path is None:
                connection.execute(
                    "UPDATE library_references SET title = ?, category_id = ? WHERE id = ?",
                    (cleaned, category_id, reference_id),
                )
            else:
                connection.execute(
                    "UPDATE library_references SET title = ?, category_id = ?, file_path = ? WHERE id = ?",
                    (cleaned, category_id, str(file_path.expanduser().resolve()), reference_id),
                )

    def remove_reference(self, reference_id: int) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM library_references WHERE id = ?", (reference_id,))

    def get_reference(self, reference_id: int) -> Reference | None:
        with self._connect() as connection:
            row = connection.execute(
                self._select() + " WHERE r.id = ?", (reference_id,)
            ).fetchone()
        return self._reference(row) if row else None

    def list_references(self, query: str = "", category_id: int | None = None) -> list[Reference]:
        sql = self._select() + " WHERE r.title LIKE ? COLLATE NOCASE"
        params: list[Any] = [f"%{query.strip()}%"]
        if category_id is not None:
            sql += " AND r.category_id = ?"
            params.append(category_id)
        sql += " ORDER BY r.title COLLATE NOCASE"
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [self._reference(row) for row in rows]

    def recent_references(self, limit: int = 8) -> list[Reference]:
        with self._connect() as connection:
            rows = connection.execute(
                self._select()
                + " WHERE r.last_opened_at IS NOT NULL ORDER BY r.last_opened_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._reference(row) for row in rows]

    def mark_opened(self, reference_id: int) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute("UPDATE library_references SET last_opened_at = ? WHERE id = ?", (now, reference_id))
            connection.execute(
                """INSERT INTO reading_progress(reference_id, last_page, updated_at)
                   VALUES (?, 1, ?)
                   ON CONFLICT(reference_id) DO UPDATE SET updated_at = excluded.updated_at""",
                (reference_id, now),
            )

    def save_progress(self, reference_id: int, page: int) -> None:
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO reading_progress(reference_id, last_page, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(reference_id) DO UPDATE SET
                     last_page = excluded.last_page, updated_at = excluded.updated_at""",
                (reference_id, max(1, page), now),
            )

    def list_bookmarks(self, reference_id: int) -> list[int]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT page_number FROM bookmarks WHERE reference_id = ? ORDER BY page_number", (reference_id,)
            ).fetchall()
        return [row["page_number"] for row in rows]

    def add_bookmark(self, reference_id: int, page: int) -> bool:
        if page < 1:
            raise ValueError("Bookmark page must be at least 1.")
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO bookmarks(reference_id, page_number, created_at) VALUES (?, ?, ?)",
                (reference_id, page, utc_now()),
            )
            return cursor.rowcount == 1

    def remove_bookmark(self, reference_id: int, page: int) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM bookmarks WHERE reference_id = ? AND page_number = ?", (reference_id, page))

    def page_rotation(self, reference_id: int, page: int) -> int:
        """Return the saved reader-only clockwise rotation for a PDF page."""
        if page < 1:
            raise ValueError("PDF page numbers start at 1.")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT rotation FROM page_rotations WHERE reference_id = ? AND page_number = ?",
                (reference_id, page),
            ).fetchone()
        return int(row["rotation"]) if row else 0

    def save_page_rotation(self, reference_id: int, page: int, rotation: int) -> int:
        """Save a page orientation preference; zero degrees removes the preference."""
        if page < 1:
            raise ValueError("PDF page numbers start at 1.")
        normalized = int(rotation) % 360
        if normalized not in {0, 90, 180, 270}:
            raise ValueError("Page rotation must be a multiple of 90 degrees.")
        with self._connect() as connection:
            if normalized == 0:
                connection.execute(
                    "DELETE FROM page_rotations WHERE reference_id = ? AND page_number = ?",
                    (reference_id, page),
                )
            else:
                connection.execute(
                    """INSERT INTO page_rotations(reference_id, page_number, rotation) VALUES (?, ?, ?)
                       ON CONFLICT(reference_id, page_number) DO UPDATE SET rotation = excluded.rotation""",
                    (reference_id, page, normalized),
                )
        return normalized

    @staticmethod
    def _positions_json(
        positions: list[tuple[float, float, float, float]] | None,
    ) -> str:
        if positions is None:
            return "[]"
        cleaned: list[list[float]] = []
        for rect in positions:
            if len(rect) != 4:
                raise ValueError("Annotation areas must contain four page coordinates.")
            values = tuple(float(value) for value in rect)
            if not all(math.isfinite(value) for value in values):
                raise ValueError("Annotation page coordinates must be finite numbers.")
            x0, y0, x1, y1 = values
            if x1 <= x0 or y1 <= y0:
                raise ValueError("Annotation areas must have a positive width and height.")
            cleaned.append([x0, y0, x1, y1])
        return json.dumps(cleaned, separators=(",", ":"))

    @staticmethod
    def _annotation(row: sqlite3.Row) -> Annotation:
        try:
            raw_positions = json.loads(row["positions_json"])
            if not isinstance(raw_positions, list):
                raise ValueError("Expected a list of PDF rectangles.")
            positions = []
            for rect in raw_positions:
                if not isinstance(rect, list) or len(rect) != 4:
                    raise ValueError("Each PDF rectangle must contain four coordinates.")
                values = tuple(float(value) for value in rect)
                if not all(math.isfinite(value) for value in values):
                    raise ValueError("PDF coordinates must be finite numbers.")
                if values[2] <= values[0] or values[3] <= values[1]:
                    raise ValueError("PDF rectangles must have positive dimensions.")
                positions.append(values)
            raw_stroke = json.loads(row["stroke_json"])
            if not isinstance(raw_stroke, list):
                raise ValueError("Expected a list of pen coordinates.")
            stroke_points = []
            for point in raw_stroke:
                if not isinstance(point, list) or len(point) != 2:
                    raise ValueError("Each pen coordinate must contain two numbers.")
                values = (float(point[0]), float(point[1]))
                if not all(math.isfinite(value) for value in values):
                    raise ValueError("Pen coordinates must be finite numbers.")
                stroke_points.append(values)
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            raise ValueError("This annotation has invalid saved page coordinates.") from error
        return Annotation(
            id=int(row["id"]),
            reference_id=int(row["reference_id"]),
            page_number=int(row["page_number"]),
            kind=str(row["kind"]),
            content=str(row["content"]),
            selected_text=row["selected_text"],
            color=row["color"],
            positions=positions,
            stroke_points=stroke_points,
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def add_annotation(
        self,
        reference_id: int,
        page_number: int,
        kind: str,
        content: str = "",
        selected_text: str | None = None,
        color: str | None = None,
        positions: list[tuple[float, float, float, float]] | None = None,
        stroke_points: list[tuple[float, float]] | None = None,
    ) -> int:
        if kind not in ANNOTATION_KINDS:
            raise ValueError("Choose a supported annotation type.")
        if page_number < 1:
            raise ValueError("Annotation page numbers start at 1.")
        clean_content = content.strip()
        clean_selected = selected_text.strip() if selected_text else None
        if kind in {"text_note", "page_note", "area_note", "pin_note"} and not clean_content:
            raise ValueError("Write a note before saving it.")
        if kind in {"highlight", "underline", "strikeout", "text_note"} and not clean_selected:
            raise ValueError("Select text before creating this annotation.")
        clean_positions = self._positions_json(positions)
        if kind in {"highlight", "underline", "strikeout", "text_note", "area_note", "pin_note"} and clean_positions == "[]":
            raise ValueError("Select a page area before creating this annotation.")
        clean_stroke = self._stroke_json(stroke_points)
        if kind == "pen" and clean_stroke == "[]":
            raise ValueError("Draw a pen stroke before saving it.")
        if kind in {"highlight", "pen"} and color not in ANNOTATION_COLORS:
            raise ValueError("Choose yellow, green, or blue for this annotation.")
        if color is not None and color not in ANNOTATION_COLORS:
            raise ValueError("Choose yellow, green, or blue for an annotation color.")
        now = utc_now()
        with self._connect() as connection:
            cursor = connection.execute(
                """INSERT INTO annotations(
                       reference_id, page_number, kind, content, selected_text,
                       color, positions_json, stroke_json, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    reference_id,
                    page_number,
                    kind,
                    clean_content,
                    clean_selected,
                    color,
                    clean_positions,
                    clean_stroke,
                    now,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    @staticmethod
    def _stroke_json(points: list[tuple[float, float]] | None) -> str:
        if points is None:
            return "[]"
        cleaned = []
        for point in points:
            if len(point) != 2:
                raise ValueError("Pen strokes must contain pairs of page coordinates.")
            values = (float(point[0]), float(point[1]))
            if not all(math.isfinite(value) for value in values):
                raise ValueError("Pen coordinates must be finite numbers.")
            cleaned.append([values[0], values[1]])
        if cleaned and len(cleaned) < 2:
            raise ValueError("A pen stroke needs at least two points.")
        return json.dumps(cleaned, separators=(",", ":"))

    def list_annotations(
        self, reference_id: int, page_number: int | None = None
    ) -> list[Annotation]:
        sql = "SELECT * FROM annotations WHERE reference_id = ?"
        params: list[Any] = [reference_id]
        if page_number is not None:
            sql += " AND page_number = ?"
            params.append(page_number)
        sql += " ORDER BY page_number, id"
        with self._connect() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [self._annotation(row) for row in rows]

    def update_annotation(
        self,
        reference_id: int,
        annotation_id: int,
        *,
        content: str | None = None,
        color: str | None = None,
    ) -> None:
        changes: dict[str, str] = {}
        if content is not None:
            changes["content"] = content.strip()
        if color is not None:
            if color not in ANNOTATION_COLORS:
                raise ValueError("Choose yellow, green, or blue for an annotation color.")
            changes["color"] = color
        if not changes:
            return
        with self._connect() as connection:
            row = connection.execute(
                "SELECT kind FROM annotations WHERE reference_id = ? AND id = ?",
                (reference_id, annotation_id),
            ).fetchone()
            if row is None:
                raise ValueError("This annotation no longer exists.")
            if "content" in changes and row["kind"] in {"text_note", "page_note", "area_note"} and not changes["content"]:
                raise ValueError("A note can't be empty.")
            assignments = ", ".join(f"{column} = ?" for column in changes)
            values = [*changes.values(), utc_now(), reference_id, annotation_id]
            connection.execute(
                f"UPDATE annotations SET {assignments}, updated_at = ? WHERE reference_id = ? AND id = ?",
                values,
            )

    def delete_annotation(self, reference_id: int, annotation_id: int) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM annotations WHERE reference_id = ? AND id = ?",
                (reference_id, annotation_id),
            )
