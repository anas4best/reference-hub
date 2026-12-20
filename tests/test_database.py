from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from reference_hub.database import DEFAULT_CATEGORIES, LibraryDatabase


def write_pdf(path: Path, content: bytes = b"%PDF-1.4\n%%EOF\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_default_categories_and_category_management(tmp_path: Path) -> None:
    database = LibraryDatabase(tmp_path / "library.sqlite3")
    assert [category["name"] for category in database.categories()] == sorted(
        DEFAULT_CATEGORIES, key=str.casefold
    )

    category_id = database.add_category("Thermodynamics")
    database.rename_category(category_id, "Applied Thermodynamics")
    assert any(category["name"] == "Applied Thermodynamics" for category in database.categories())
    database.remove_category(category_id)
    assert all(category["id"] != category_id for category in database.categories())


def test_progress_is_independent_and_survives_database_reopen(tmp_path: Path) -> None:
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    category_id = database.categories()[0]["id"]
    first = database.add_reference("First book", write_pdf(tmp_path / "one.pdf"), category_id)
    second = database.add_reference("Second book", write_pdf(tmp_path / "two.pdf"), category_id)

    database.save_progress(first, 50)
    database.save_progress(second, 20)
    database.mark_opened(first)

    reopened = LibraryDatabase(database_path)
    assert reopened.get_reference(first).last_page == 50
    assert reopened.get_reference(second).last_page == 20


def test_page_rotations_persist_per_reference_and_page(tmp_path: Path) -> None:
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    category_id = database.categories()[0]["id"]
    first = database.add_reference("First", write_pdf(tmp_path / "first.pdf"), category_id)
    second = database.add_reference("Second", write_pdf(tmp_path / "second.pdf"), category_id)

    assert database.page_rotation(first, 1) == 0
    assert database.save_page_rotation(first, 1, 90) == 90
    assert database.save_page_rotation(first, 2, 180) == 180
    assert database.save_page_rotation(second, 1, 270) == 270

    reopened = LibraryDatabase(database_path)
    assert reopened.page_rotation(first, 1) == 90
    assert reopened.page_rotation(first, 2) == 180
    assert reopened.page_rotation(second, 1) == 270
    assert reopened.save_page_rotation(first, 1, -90) == 270
    assert reopened.page_rotation(first, 1) == 270
    assert reopened.save_page_rotation(first, 1, 360) == 0
    assert reopened.page_rotation(first, 1) == 0
    assert reopened.page_rotation(first, 2) == 180

    reopened.remove_reference(first)
    assert reopened.page_rotation(second, 1) == 270


def test_duplicate_pdf_path_is_rejected_without_creating_another_entry(tmp_path: Path) -> None:
    database = LibraryDatabase(tmp_path / "library.sqlite3")
    category_id = database.categories()[0]["id"]
    path = write_pdf(tmp_path / "Books with spaces" / "Flight – Theory.pdf")
    first = database.add_reference("Flight Theory", path, category_id)

    with pytest.raises(ValueError, match="already in your library"):
        database.add_reference("A second title", path, category_id)

    assert len(database.list_references()) == 1
    assert database.list_references()[0].id == first


def test_non_pdf_or_missing_source_is_rejected(tmp_path: Path) -> None:
    database = LibraryDatabase(tmp_path / "library.sqlite3")
    category_id = database.categories()[0]["id"]

    with pytest.raises(ValueError, match=r"\.pdf"):
        database.add_reference("Text file", write_pdf(tmp_path / "notes.txt"), category_id)
    with pytest.raises(ValueError, match="does not exist"):
        database.add_reference("Missing PDF", tmp_path / "missing.pdf", category_id)

    assert database.list_references() == []


def test_edit_and_remove_preserve_source_file_and_other_reference(tmp_path: Path) -> None:
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    categories = database.categories()
    source = write_pdf(tmp_path / "original (copy).pdf", b"%PDF-1.7\noriginal bytes\n%%EOF\n")
    untouched = write_pdf(tmp_path / "other.pdf", b"%PDF-1.7\nother bytes\n%%EOF\n")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    first = database.add_reference("Original title", source, categories[0]["id"])
    second = database.add_reference("Other title", untouched, categories[1]["id"])
    database.save_progress(first, 87)

    database.update_reference(first, "Renamed reference", categories[1]["id"])
    assert database.get_reference(first).title == "Renamed reference"
    assert database.get_reference(first).category_id == categories[1]["id"]
    assert database.get_reference(first).last_page == 87

    database.remove_reference(first)
    assert source.is_file()
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    assert database.get_reference(first) is None
    assert database.get_reference(second).title == "Other title"
    assert database.get_reference(second).last_page == 1
    with sqlite3.connect(database_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM reading_progress WHERE reference_id = ?", (first,)
        ).fetchone()[0] == 0


def test_search_category_filter_and_many_reference_operations(tmp_path: Path) -> None:
    database = LibraryDatabase(tmp_path / "library.sqlite3")
    categories = database.categories()
    created_ids = []
    for index in range(30):
        path = write_pdf(tmp_path / "collection" / f"Book {index:02}.pdf")
        created_ids.append(
            database.add_reference(
                f"Engineering Manual {index:02}", path, categories[index % 2]["id"]
            )
        )

    assert len(database.list_references("engineering manual")) == 30
    assert len(database.list_references("Manual 07")) == 1
    assert database.list_references("no such title") == []
    assert len(database.list_references(category_id=categories[0]["id"])) == 15

    for reference_id in created_ids[:10]:
        database.remove_reference(reference_id)
    assert len(database.list_references()) == 20
    with sqlite3.connect(database.path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute(
            """SELECT COUNT(*) FROM library_references r
               LEFT JOIN categories c ON c.id = r.category_id WHERE c.id IS NULL"""
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM reading_progress p
               LEFT JOIN library_references r ON r.id = p.reference_id WHERE r.id IS NULL"""
        ).fetchone()[0] == 0


def test_annotations_persist_per_reference_and_use_page_coordinates(tmp_path: Path) -> None:
    database_path = tmp_path / "library.sqlite3"
    database = LibraryDatabase(database_path)
    category_id = database.categories()[0]["id"]
    first_pdf = write_pdf(tmp_path / "first book.pdf")
    second_pdf = write_pdf(tmp_path / "second book.pdf")
    first = database.add_reference("First", first_pdf, category_id)
    second = database.add_reference("Second", second_pdf, category_id)

    highlight_id = database.add_annotation(
        first,
        7,
        "highlight",
        content="State-space representation",
        selected_text="State-space representation",
        color="yellow",
        positions=[(42.5, 110.0, 158.0, 129.25), (45.0, 134.0, 145.75, 153.0)],
    )
    note_id = database.add_annotation(
        first,
        7,
        "text_note",
        content="Review controllability before the exam.",
        selected_text="State-space representation",
        positions=[(42.5, 110.0, 158.0, 129.25)],
    )
    page_note_id = database.add_annotation(second, 2, "page_note", content="Check this figure.")
    database.save_progress(first, 50)

    reopened = LibraryDatabase(database_path)
    first_items = reopened.list_annotations(first)
    assert [(item.page_number, item.kind) for item in first_items] == [
        (7, "highlight"),
        (7, "text_note"),
    ]
    assert first_items[0].id == highlight_id
    assert first_items[0].positions == [
        (42.5, 110.0, 158.0, 129.25),
        (45.0, 134.0, 145.75, 153.0),
    ]
    assert first_items[1].selected_text == "State-space representation"
    assert reopened.list_annotations(second)[0].id == page_note_id
    assert reopened.get_reference(first).last_page == 50

    reopened.update_annotation(first, highlight_id, color="blue")
    reopened.update_annotation(first, note_id, content="Review observability too.")
    changed = reopened.list_annotations(first)
    assert changed[0].color == "blue"
    assert changed[1].content == "Review observability too."
    reopened.delete_annotation(first, highlight_id)
    assert [item.id for item in reopened.list_annotations(first)] == [note_id]
    assert [item.id for item in reopened.list_annotations(second)] == [page_note_id]

    reopened.remove_reference(first)
    with sqlite3.connect(database_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM annotations WHERE reference_id = ?", (first,)
        ).fetchone()[0] == 0
    assert first_pdf.is_file()
    assert second_pdf.is_file()


def test_annotation_validation_rejects_invalid_types_colors_and_coordinates(tmp_path: Path) -> None:
    database = LibraryDatabase(tmp_path / "library.sqlite3")
    source = write_pdf(tmp_path / "valid.pdf")
    reference_id = database.add_reference("Valid", source, database.categories()[0]["id"])

    with pytest.raises(ValueError, match="supported"):
        database.add_annotation(reference_id, 1, "comment", content="Unsupported")
    with pytest.raises(ValueError, match="yellow, green, or blue"):
        database.add_annotation(
            reference_id,
            1,
            "highlight",
            selected_text="text",
            color="orange",
            positions=[(1, 1, 2, 2)],
        )
    with pytest.raises(ValueError, match="positive width and height"):
        database.add_annotation(
            reference_id,
            1,
            "area_note",
            content="A note",
            positions=[(2, 2, 1, 1)],
        )


def test_existing_library_schema_is_upgraded_without_losing_progress(tmp_path: Path) -> None:
    database_path = tmp_path / "legacy.sqlite3"
    database = LibraryDatabase(database_path)
    source = write_pdf(tmp_path / "legacy.pdf")
    reference_id = database.add_reference("Legacy reference", source, database.categories()[0]["id"])
    database.save_progress(reference_id, 37)
    with sqlite3.connect(database_path) as connection:
        connection.execute("DROP TABLE annotations")

    upgraded = LibraryDatabase(database_path)
    with sqlite3.connect(database_path) as connection:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'annotations'"
        ).fetchone()
    assert table == ("annotations",)
    assert upgraded.get_reference(reference_id).last_page == 37
    assert upgraded.list_annotations(reference_id) == []


def test_existing_annotation_rows_survive_pen_and_pin_schema_migration(tmp_path: Path) -> None:
    database_path = tmp_path / "annotation-migration.sqlite3"
    database = LibraryDatabase(database_path)
    source = write_pdf(tmp_path / "migrated.pdf")
    reference_id = database.add_reference("Migrated annotations", source, database.categories()[0]["id"])
    with sqlite3.connect(database_path) as connection:
        connection.execute("DROP TABLE annotations")
        connection.execute(
            """CREATE TABLE annotations (
                id INTEGER PRIMARY KEY,
                reference_id INTEGER NOT NULL REFERENCES library_references(id) ON DELETE CASCADE,
                page_number INTEGER NOT NULL CHECK(page_number >= 1),
                kind TEXT NOT NULL CHECK(kind IN ('highlight', 'text_note', 'page_note', 'area_note', 'underline')),
                content TEXT NOT NULL DEFAULT '',
                selected_text TEXT,
                color TEXT,
                positions_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO annotations(
                   id, reference_id, page_number, kind, content, selected_text,
                   color, positions_json, created_at, updated_at
               ) VALUES (12, ?, 4, 'highlight', 'State-space', 'State-space',
                         'green', '[[20,30,90,45]]', 'created', 'updated')""",
            (reference_id,),
        )

    upgraded = LibraryDatabase(database_path)
    existing = upgraded.list_annotations(reference_id)
    assert len(existing) == 1
    assert existing[0].id == 12 and existing[0].color == "green"
    assert existing[0].positions == [(20.0, 30.0, 90.0, 45.0)]
    pen_id = upgraded.add_annotation(
        reference_id,
        4,
        "pen",
        content="Pen stroke",
        color="blue",
        stroke_points=[(10, 12), (20, 27), (35, 30)],
    )
    pin_id = upgraded.add_annotation(
        reference_id,
        4,
        "pin_note",
        content="Review this point",
        positions=[(10, 10, 16, 16)],
    )
    stored = upgraded.list_annotations(reference_id)
    assert next(item for item in stored if item.id == pen_id).stroke_points == [
        (10.0, 12.0), (20.0, 27.0), (35.0, 30.0)
    ]
    assert next(item for item in stored if item.id == pin_id).kind == "pin_note"


def test_annotation_and_progress_are_readable_from_a_new_process(tmp_path: Path) -> None:
    database_path = tmp_path / "process-reopen.sqlite3"
    database = LibraryDatabase(database_path)
    source = write_pdf(tmp_path / "process-reopen.pdf")
    reference_id = database.add_reference("Process reopen", source, database.categories()[0]["id"])
    database.save_progress(reference_id, 50)
    database.add_annotation(
        reference_id,
        50,
        "highlight",
        content="State-space representation",
        selected_text="State-space representation",
        color="blue",
        positions=[(40, 100, 180, 122)],
    )
    database.add_annotation(
        reference_id,
        50,
        "pen",
        content="Pen stroke",
        color="green",
        stroke_points=[(10, 20), (28, 32), (45, 38)],
    )
    database.add_annotation(
        reference_id,
        50,
        "pin_note",
        content="Pinned note survives restart",
        positions=[(200, 300, 206, 306)],
    )
    script = (
        "import json, sys; from reference_hub.database import LibraryDatabase; "
        "db = LibraryDatabase(__import__('pathlib').Path(sys.argv[1])); "
        "ref = db.get_reference(int(sys.argv[2])); ann = db.list_annotations(ref.id); "
        "print(json.dumps({'page': ref.last_page, 'kinds': [a.kind for a in ann], "
        "'text': ann[0].selected_text, 'color': ann[0].color, 'stroke': ann[1].stroke_points, "
        "'pin': ann[2].content}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(database_path), str(reference_id)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(result.stdout) == {
        "page": 50,
        "kinds": ["highlight", "pen", "pin_note"],
        "text": "State-space representation",
        "color": "blue",
        "stroke": [[10.0, 20.0], [28.0, 32.0], [45.0, 38.0]],
        "pin": "Pinned note survives restart",
    }
