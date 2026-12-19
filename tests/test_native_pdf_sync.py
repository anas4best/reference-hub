from pathlib import Path
import os
import shutil
import subprocess

import pytest

from reference_hub.database import LibraryDatabase
from reference_hub.services import native_pdf_sync as sync
from reference_hub.services.pdf_service import fitz

pytestmark = pytest.mark.skipif(fitz is None, reason="PyMuPDF required")
SIGNED_PDF = Path(__file__).parent / "fixtures" / "pyhanko-signed.pdf"


@pytest.fixture
def library(tmp_path):
    source = tmp_path / "Engineering book.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page(width=300, height=400)
        page.insert_text((35, 70), "State space representation")
        page.add_text_annot((200, 150), "Unrelated external note")
        pdf.set_toc([[1, "Chapter one", 1]])
        pdf.set_metadata({"title": "Engineering book"})
        page = pdf.new_page(width=400, height=300)
        page.insert_text((30, 60), "Second page")
        page.set_rotation(90)
        pdf.save(str(source))
    database = LibraryDatabase(tmp_path / "library.sqlite3")
    reference = database.add_reference("Book", source, database.categories()[0]["id"])
    return database, reference, source


def owned(source):
    with fitz.open(str(source)) as pdf:
        return [(page.number + 1, annot.type[1], annot.info, annot.vertices)
                for page in pdf for annot in page.annots() or ()
                if annot.info.get("id", "").startswith(sync.PREFIX)]


def test_native_annotations_round_trip_without_backups(library):
    db, ref, source = library
    original = source.read_bytes()
    file_stat = source.stat()
    os.utime(source, ns=(file_stat.st_atime_ns, file_stat.st_mtime_ns - 5_000_000_000))
    original_stat = source.stat()
    original_identity = (original_stat.st_dev, original_stat.st_ino)
    with fitz.open(str(source)) as original_document:
        original_id_kind, original_id_text = original_document.xref_get_key(-1, "ID")
        original_ids = [item.strip("<>") for item in original_id_text.strip("[]").split("><")]
        assert original_id_kind == "array" and len(original_ids) == 2
        original_page_tree = original_document.xref_get_key(original_document.pdf_catalog(), "Pages")
        original_page_xrefs = [page.xref for page in original_document]
        original_metadata = original_document.metadata
        original_xref_length = original_document.xref_length()
    rect = [(35, 55, 95, 73), (100, 55, 150, 73)]
    ids = {}
    for kind in ("highlight", "underline", "strikeout", "text_note", "page_note", "area_note", "pin_note", "pen"):
        ids[kind] = db.add_annotation(
            ref, 1, kind, "Study note" if "note" in kind else "State space",
            "State space" if kind in {"highlight", "underline", "strikeout", "text_note"} else None,
            "green" if kind in {"highlight", "pen"} else None,
            rect if kind in {"highlight", "underline", "strikeout", "text_note", "area_note", "pin_note"} else None,
            [(20, 30), (35, 45), (60, 32)] if kind == "pen" else None,
        )
    result = sync.sync_reference(db, ref)
    assert result["written"] and result["method"] == "incremental"
    assert source.read_bytes() != original and source.read_bytes().startswith(original)
    saved_stat = source.stat()
    assert (saved_stat.st_dev, saved_stat.st_ino) == original_identity
    assert saved_stat.st_size > original_stat.st_size
    assert saved_stat.st_mtime_ns != original_stat.st_mtime_ns
    with fitz.open(str(source)) as saved_document:
        saved_id_kind, saved_id_text = saved_document.xref_get_key(-1, "ID")
        saved_ids = [item.strip("<>") for item in saved_id_text.strip("[]").split("><")]
        assert saved_id_kind == "array" and len(saved_ids) == 2
        assert saved_ids[0] == original_ids[0]
        assert saved_ids[1] != original_ids[1]
        assert saved_document.xref_get_key(saved_document.pdf_catalog(), "Pages") == original_page_tree
        assert [page.xref for page in saved_document] == original_page_xrefs
        assert saved_document.metadata == original_metadata
        assert saved_document.xref_length() > original_xref_length
    assert not sync.has_pending(db, ref)
    native = owned(source)
    assert len(native) == 8
    assert {entry[1] for entry in native} == {"Highlight", "Underline", "StrikeOut", "Text", "Square", "Ink"}
    with fitz.open(str(source)) as pdf:
        assert pdf.get_toc() == [[1, "Chapter one", 1]]
        assert pdf.metadata["title"] == "Engineering book"
        assert "State space representation" in pdf[0].get_text()
        assert any(a.info["content"] == "Unrelated external note" for a in pdf[0].annots())
    assert not sync.sync_reference(db, ref)["written"]
    assert len(owned(source)) == 8
    db.update_annotation(ref, ids["highlight"], color="blue")
    db.update_annotation(ref, ids["text_note"], content="Edited note")
    db.delete_annotation(ref, ids["underline"])
    assert sync.sync_reference(db, ref)["written"]
    assert (source.stat().st_dev, source.stat().st_ino) == original_identity
    assert len(owned(source)) == 7
    assert any(item[2]["content"] == "Edited note" for item in owned(source))
    assert not list(source.parent.glob("*.bak"))
    assert not list(source.parent.glob(".reference-hub-*.pdf"))


def test_sync_without_annotation_changes_does_not_rewrite_pdf(library):
    db, ref, source = library
    original = source.read_bytes()
    original_stat = source.stat()

    result = sync.sync_reference(db, ref)

    current = source.stat()
    assert not result["written"]
    assert source.read_bytes() == original
    assert (current.st_dev, current.st_ino) == (original_stat.st_dev, original_stat.st_ino)
    assert current.st_size == original_stat.st_size


def test_transfer_import_and_external_edit(library, tmp_path):
    db, ref, source = library
    note = db.add_annotation(ref, 2, "text_note", "Original", "Second", positions=[(20, 30, 50, 45)])
    sync.sync_reference(db, ref)
    copy = tmp_path / "Transferred.pdf"
    copy.write_bytes(source.read_bytes())
    other = LibraryDatabase(tmp_path / "other.sqlite3")
    other_ref = other.add_reference("Copy", copy, other.categories()[0]["id"])
    assert not sync.sync_reference(other, other_ref)["written"]
    imported = other.list_annotations(other_ref)
    assert len(imported) == 1 and imported[0].kind == "text_note"
    with fitz.open(str(copy)) as pdf:
        page = pdf[1]
        annot = next(page.annots())
        annot.set_info(content="Edited in another reader")
        annot.update()
        pdf.saveIncr()
    assert not sync.sync_reference(other, other_ref)["written"]
    assert other.list_annotations(other_ref)[0].content == "Edited in another reader"


def test_copied_pdf_in_same_library_has_independent_links(library, tmp_path):
    db, ref, source = library
    item = db.add_annotation(ref, 1, "highlight", "State", "State", "yellow", [(35, 55, 65, 73)])
    sync.sync_reference(db, ref)
    copy = tmp_path / "Copy.pdf"
    copy.write_bytes(source.read_bytes())
    copy_ref = db.add_reference("Copy", copy, db.categories()[0]["id"])
    sync.sync_reference(db, copy_ref)
    copied = db.list_annotations(copy_ref)[0]
    db.update_annotation(copy_ref, copied.id, color="green")
    sync.sync_reference(db, copy_ref)
    assert db.list_annotations(ref)[0].id == item
    assert db.list_annotations(ref)[0].color == "yellow"
    assert db.list_annotations(copy_ref)[0].color == "green"
    assert source.read_bytes() != copy.read_bytes()


def test_existing_library_annotations_are_migrated_and_saved(library):
    db, ref, source = library
    db.save_progress(ref, 2)
    item = db.add_annotation(ref, 1, "highlight", "State", "State", "yellow", [(35, 55, 65, 73)])
    # Simulate a library from before native PDF synchronization existed.
    with db._connect() as connection:
        connection.executescript("""
            DROP TRIGGER pdf_annotation_insert;
            DROP TRIGGER pdf_annotation_update;
            DROP TRIGGER pdf_annotation_delete;
            DROP TABLE pdf_annotation_links;
            DROP TABLE pdf_sync_documents;
        """)
    migrated = LibraryDatabase(db.path)
    assert migrated.get_reference(ref).last_page == 2
    assert migrated.list_annotations(ref)[0].id == item
    assert sync.has_pending(migrated, ref)
    assert list(db.path.parent.glob("library.backup-*.sqlite3"))
    assert sync.sync_reference(migrated, ref)["written"]
    assert len(owned(source)) == 1


def test_rotated_markup_and_ink_round_trip(library, tmp_path):
    db, ref, source = library
    rects = [(220, 25, 240, 95), (200, 25, 218, 80)]
    points = [(220, 25), (230, 40), (215, 60)]
    db.add_annotation(ref, 2, "highlight", "Second", "Second", "blue", rects)
    db.add_annotation(ref, 2, "pen", "Pen stroke", color="green", stroke_points=points)
    sync.sync_reference(db, ref)
    copy = tmp_path / "Rotated copy.pdf"
    copy.write_bytes(source.read_bytes())
    other = LibraryDatabase(tmp_path / "other.sqlite3")
    other_ref = other.add_reference("Copy", copy, other.categories()[0]["id"])
    sync.sync_reference(other, other_ref)
    markup, pen = other.list_annotations(other_ref)
    assert len(markup.positions) == len(rects) and len(pen.stroke_points) == len(points)
    for actual, expected in zip(markup.positions, rects):
        assert actual == pytest.approx(expected)
    for actual, expected in zip(pen.stroke_points, points):
        assert actual == pytest.approx(expected)


def test_interrupted_finalize_recovers_without_duplicate(library, monkeypatch):
    db, ref, source = library
    db.add_annotation(ref, 1, "highlight", "State", "State", "yellow", [(35, 55, 65, 73)])
    finish = sync._finish
    monkeypatch.setattr(sync, "_finish", lambda *args: (_ for _ in ()).throw(OSError("Interrupted")))
    with pytest.raises(OSError, match="Interrupted"):
        sync.sync_reference(db, ref)
    assert len(owned(source)) == 1 and sync.has_pending(db, ref)
    monkeypatch.setattr(sync, "_finish", finish)
    assert not sync.sync_reference(db, ref)["written"]
    assert len(owned(source)) == 1 and not sync.has_pending(db, ref)


def test_interrupted_partial_incremental_append_recovers_safely(library, monkeypatch):
    db, ref, source = library
    original = source.read_bytes()
    db.add_annotation(ref, 1, "highlight", "State", "State", "yellow", [(35, 55, 65, 73)])
    real_append = sync._append_incremental_update

    def interrupt_after_partial_append(path, temporary, stage):
        delta = sync._incremental_delta(temporary, stage["source_size"],
                                        stage["source_hash"], stage["target_hash"])
        with path.open("ab") as stream:
            stream.write(delta[:32])
            stream.flush()
        raise sync._IncrementalRecoveryRequired("simulated interruption")

    monkeypatch.setattr(sync, "_append_incremental_update", interrupt_after_partial_append)
    with pytest.raises(sync._IncrementalRecoveryRequired):
        sync.sync_reference(db, ref)
    assert source.read_bytes().startswith(original)
    assert len(source.read_bytes()) == len(original) + 32
    assert sync.has_pending(db, ref)
    assert not list(source.parent.glob(".reference-hub-*.pdf"))
    monkeypatch.setattr(sync, "_append_incremental_update", real_append)
    result = sync.sync_reference(db, ref)
    assert result["written"] and source.read_bytes().startswith(original)
    assert len(owned(source)) == 1 and not sync.has_pending(db, ref)
    assert not list(source.parent.glob(".reference-hub-*.pdf"))


def test_encrypted_pdf_keeps_password_and_text(tmp_path):
    source = tmp_path / "Encrypted.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 70), "Control theory")
        pdf.save(str(source), encryption=fitz.PDF_ENCRYPT_AES_256,
                 owner_pw="owner", user_pw="reader", permissions=fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_COPY)
    db = LibraryDatabase(tmp_path / "encrypted.sqlite3")
    ref = db.add_reference("Encrypted", source, db.categories()[0]["id"])
    db.add_annotation(ref, 1, "highlight", "Control", "Control", "yellow", [(40, 55, 77, 73)])
    original = source.read_bytes()
    with pytest.raises(sync.SyncError, match="password"):
        sync.sync_reference(db, ref, password="wrong")
    assert source.read_bytes() == original and sync.has_pending(db, ref)
    assert sync.sync_reference(db, ref, password="reader")["written"]
    with fitz.open(str(source)) as pdf:
        assert pdf.needs_pass and pdf.authenticate("reader")
        page = pdf[0]
        assert "Control theory" in page.get_text()
        assert next(page.annots()).type[1] == "Highlight"


def test_encrypted_pdf_respects_annotation_permissions(tmp_path):
    source = tmp_path / "Restricted.pdf"
    with fitz.open() as pdf:
        pdf.new_page()
        pdf.save(str(source), encryption=fitz.PDF_ENCRYPT_AES_256,
                 owner_pw="owner", user_pw="reader", permissions=fitz.PDF_PERM_COPY)
    db = LibraryDatabase(tmp_path / "restricted.sqlite3")
    ref = db.add_reference("Restricted", source, db.categories()[0]["id"])
    db.add_annotation(ref, 1, "page_note", "Remember")
    original = source.read_bytes()
    with pytest.raises(sync.SyncError, match="does not permit annotations"):
        sync.sync_reference(db, ref, password="reader")
    assert source.read_bytes() == original and sync.has_pending(db, ref)
    assert sync.sync_reference(db, ref, password="owner")["written"]


def test_lock_and_disk_failure_leave_original_and_pending(library, monkeypatch):
    import errno

    db, ref, source = library
    original = source.read_bytes()
    db.add_annotation(ref, 1, "page_note", "Remember")
    with sync._document_lock(db, source):
        with pytest.raises(sync.SyncError, match="Another Reference Hub"):
            sync.sync_reference(db, ref)
    def disk_full(*args):
        raise OSError(errno.ENOSPC, "No space left on device")
    with monkeypatch.context() as patch:
        patch.setattr(sync.shutil, "copy2", disk_full)
        with pytest.raises(OSError, match="No space"):
            sync.sync_reference(db, ref)
    assert source.read_bytes() == original and sync.has_pending(db, ref)
    assert sync.sync_reference(db, ref)["written"]


def test_full_rewrite_fallback_preserves_document(library, monkeypatch):
    db, ref, source = library
    db.add_annotation(ref, 1, "page_note", "Review")
    monkeypatch.setattr(fitz.Document, "can_save_incrementally", lambda self: False)
    result = sync.sync_reference(db, ref)
    assert result["written"] and result["method"] == "full-rewrite"
    with fitz.open(str(source)) as pdf:
        assert pdf.get_toc() == [[1, "Chapter one", 1]]
        assert pdf.metadata["title"] == "Engineering book"
        assert "State space representation" in pdf[0].get_text()
    assert len(owned(source)) == 1


def test_empty_signature_field_allows_automatic_save(tmp_path):
    source = tmp_path / "Empty signature field.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 70), "State space")
        widget = fitz.Widget()
        widget.field_name = "Signature"
        widget.field_type = fitz.PDF_WIDGET_TYPE_SIGNATURE
        widget.rect = fitz.Rect(20, 100, 150, 130)
        page.add_widget(widget)
        assert pdf.get_sigflags() > 0
        pdf.save(str(source))
    original = source.read_bytes()
    db = LibraryDatabase(tmp_path / "library.sqlite3")
    ref = db.add_reference("Empty field", source, db.categories()[0]["id"])
    item = db.add_annotation(ref, 1, "highlight", "State", "State", "yellow", [(40, 55, 65, 73)])
    result = sync.sync_reference(db, ref)
    assert result["written"] and source.read_bytes().startswith(original)
    assert not list(source.parent.glob("*.bak"))
    db.update_annotation(ref, item, color="green")
    sync.sync_reference(db, ref)
    assert len(owned(source)) == 1
    db.delete_annotation(ref, item)
    sync.sync_reference(db, ref)
    assert not owned(source)
    with fitz.open(str(source)) as pdf:
        assert pdf.get_sigflags() > 0
        assert "State space" in pdf[0].get_text()


def test_signed_pdf_highlight_autosaves_without_confirmation(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    import reference_hub.ui.main_window as main_window

    source = tmp_path / "Signed.pdf"
    shutil.copyfile(SIGNED_PDF, source)
    original = source.read_bytes()
    original_stat = source.stat()
    with fitz.open(str(source)) as pdf:
        original_id_kind, original_id_text = pdf.xref_get_key(-1, "ID")
        original_ids = [item.strip("<>") for item in original_id_text.strip("[]").split("><")]
        signatures = []
        for page in pdf:
            for widget in page.widgets() or ():
                if widget.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                    value_kind, value = pdf.xref_get_key(widget.xref, "V")
                    if value_kind == "xref":
                        signature_xref = int(value.split()[0])
                        range_kind, byte_range = pdf.xref_get_key(signature_xref, "ByteRange")
                        contents_kind, contents = pdf.xref_get_key(signature_xref, "Contents")
                        signatures.append((range_kind, byte_range, contents_kind, contents))
        assert pdf.get_sigflags() > 0 and original_id_kind == "array"
        assert len(signatures) == 2
        assert all(kind == "array" and contents_kind == "string"
                   and any(int(value) for value in byte_range.strip("[]").split())
                   and contents.strip("<>").strip("0")
                   for kind, byte_range, contents_kind, contents in signatures)
    db = LibraryDatabase(tmp_path / "library.sqlite3")
    ref = db.add_reference("Signed", source, db.categories()[0]["id"])
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db.path))
    with fitz.open(str(source)) as pdf:
        assert pdf.get_sigflags() > 0
    confirmation_calls = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda *args, **kwargs: confirmation_calls.append((args, kwargs)) or QMessageBox.StandardButton.No,
    )
    window = main_window.MainWindow()
    window.show()
    window._open_reference(ref)
    try:
        assert window._pdf_sync.flush(ref)
        with fitz.open(str(source)) as pdf:
            text_rect = pdf[0].search_for("Hello World")[0]
        db.add_annotation(ref, 1, "highlight", "Hello World", "Hello World", "yellow", [tuple(text_rect)])
        window._refresh_current_page_annotations()
        assert window._pdf_sync.flush(ref, timeout_ms=15000)
        app.processEvents()
        assert confirmation_calls == []
        assert not sync.has_pending(db, ref)
        assert source.read_bytes() != original and source.read_bytes().startswith(original)
        saved_stat = source.stat()
        assert (saved_stat.st_dev, saved_stat.st_ino) == (original_stat.st_dev, original_stat.st_ino)
        assert saved_stat.st_size > original_stat.st_size
        with fitz.open(str(source)) as pdf:
            saved_id_kind, saved_id_text = pdf.xref_get_key(-1, "ID")
            saved_ids = [item.strip("<>") for item in saved_id_text.strip("[]").split("><")]
            assert saved_id_kind == "array" and saved_ids[0] == original_ids[0]
        assert not list(source.parent.glob("*.bak"))
        assert len(owned(source)) == 1 and owned(source)[0][1] == "Highlight"
        assert source.read_bytes().startswith(original)
    finally:
        window.close()
        window._render_pool.waitForDone(8000)


@pytest.mark.skipif(not shutil.which("pdftoppm") or not shutil.which("pdftotext"),
                    reason="Poppler command-line tools required")
def test_poppler_renders_native_highlight_and_preserves_text(library, tmp_path):
    from PySide6.QtGui import QImage

    db, ref, source = library

    def render(prefix):
        subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-r", "72", "-singlefile",
                        "-png", str(source), str(prefix)], check=True, capture_output=True)
        return QImage(str(prefix) + ".png")

    before = render(tmp_path / "before")
    db.add_annotation(ref, 1, "highlight", "State", "State", "yellow", [(35, 55, 65, 73)])
    sync.sync_reference(db, ref)
    after = render(tmp_path / "after")
    assert not before.isNull() and not after.isNull()
    assert any(after.pixelColor(x, y).red() > after.pixelColor(x, y).blue()
               for y in range(55, 73) for x in range(35, 65))
    assert before != after
    text = subprocess.run(["pdftotext", str(source), "-"], check=True, capture_output=True, text=True).stdout
    assert "State space representation" in text


def test_failed_incremental_append_and_conflict_recovery(library, monkeypatch):
    db, ref, source = library
    original = source.read_bytes()
    item = db.add_annotation(ref, 1, "highlight", "State", "State", "yellow", [(35, 55, 65, 73)])
    real_write = sync.os.write
    writes = 0
    def fail_after_partial_write(descriptor, value):
        nonlocal writes
        writes += 1
        if writes == 1:
            return real_write(descriptor, bytes(value[:32]))
        raise PermissionError("File locked")
    monkeypatch.setattr(sync.os, "write", fail_after_partial_write)
    with pytest.raises(sync.SyncError, match="original file was restored"):
        sync.sync_reference(db, ref)
    assert source.read_bytes() == original and sync.has_pending(db, ref)
    monkeypatch.setattr(sync.os, "write", real_write)
    assert sync.sync_reference(db, ref)["written"]
    db.update_annotation(ref, item, color="blue")
    with fitz.open(str(source)) as pdf:
        page = pdf[0]
        annot = next(a for a in page.annots() if a.info.get("id", "").startswith(sync.PREFIX))
        annot.set_colors(stroke=(0, 1, 0))
        annot.update()
        pdf.saveIncr()
    external = source.read_bytes()
    with pytest.raises(sync.SyncConflict):
        sync.sync_reference(db, ref)
    assert source.read_bytes() == external and sync.has_pending(db, ref)
    assert sync.sync_reference(db, ref, resolution="hub")["written"]
    assert not sync.has_pending(db, ref)


def test_validation_failure_preserves_original_and_existing_backups(library, monkeypatch):
    db, ref, source = library
    original = source.read_bytes()
    existing = source.with_name(source.name + ".reference-hub-old.bak")
    existing.write_bytes(b"Existing backup")
    db.add_annotation(ref, 1, "highlight", "State", "State", "yellow", [(35, 55, 65, 73)])
    with monkeypatch.context() as patch:
        patch.setattr(sync, "_scan", lambda *args: {})
        with pytest.raises(sync.SyncError, match="annotation validation"):
            sync.sync_reference(db, ref)
    assert source.read_bytes() == original and sync.has_pending(db, ref)
    assert existing.read_bytes() == b"Existing backup"
    assert not list(source.parent.glob(".reference-hub-*.pdf"))
    assert sync.sync_reference(db, ref)["written"]
    assert existing.read_bytes() == b"Existing backup"
    assert list(source.parent.glob("*.bak")) == [existing]


def test_readonly_and_pdf_resolution_preserve_pending_backup(library):
    db, ref, source = library
    item = db.add_annotation(ref, 1, "text_note", "First", "State", positions=[(35, 55, 65, 73)])
    sync.sync_reference(db, ref)
    db.update_annotation(ref, item, content="Local edit")
    with fitz.open(str(source)) as pdf:
        page = pdf[0]
        annot = next(a for a in page.annots() if a.info.get("id", "").startswith(sync.PREFIX))
        annot.set_info(content="External edit")
        annot.update()
        pdf.saveIncr()
    with pytest.raises(sync.SyncConflict):
        sync.sync_reference(db, ref)
    assert not sync.sync_reference(db, ref, resolution="pdf")["written"]
    assert db.list_annotations(ref)[0].content == "External edit"
    assert list(source.parent.glob("library.backup-*.sqlite3"))
    db.update_annotation(ref, db.list_annotations(ref)[0].id, content="Retry later")
    source.chmod(0o444)
    try:
        with pytest.raises(sync.SyncError, match="read-only"):
            sync.sync_reference(db, ref)
        assert sync.has_pending(db, ref)
    finally:
        source.chmod(0o644)
    assert sync.sync_reference(db, ref)["written"]


def test_reader_autosaves_and_flushes_on_close(library, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    import reference_hub.ui.main_window as main_window

    db, ref, source = library
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db.path))
    window = main_window.MainWindow()
    window.show()
    window._open_reference(ref)
    try:
        assert window._pdf_sync.flush(ref)
        original_render = window.active_document.render(1, 100)
        window._selected_text = "State"
        window._selected_rects = [(35, 55, 65, 73)]
        window._save_highlight("yellow")
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        window._pdf_sync.completed.connect(loop.quit)
        timer.start(15000)
        loop.exec()
        timer.stop()
        window._pdf_sync.completed.disconnect(loop.quit)
        assert not sync.has_pending(db, ref)
        assert len(owned(source)) == 1
        app.processEvents()
        rendered = window.active_document.render(1, 100)
        # MuPDF can round antialiased text by one level after an incremental save.
        assert rendered.size() == original_render.size()
        assert all(
            max(abs(((rendered.pixel(x, y) >> shift) & 255) -
                    ((original_render.pixel(x, y) >> shift) & 255)) for shift in (0, 8, 16)) <= 1
            for y in range(rendered.height()) for x in range(rendered.width())
        )
        annotation = db.list_annotations(ref)[0]
        db.update_annotation(ref, annotation.id, color="blue")
        window._refresh_current_page_annotations()
        window._close_reader()
        assert not sync.has_pending(db, ref)
        assert len(owned(source)) == 1
    finally:
        window.close()
        window._render_pool.waitForDone(8000)


def test_reader_reports_failed_save_and_retries(library, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import reference_hub.ui.main_window as main_window

    db, ref, source = library
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window, "LibraryDatabase", lambda: LibraryDatabase(db.path))
    window = main_window.MainWindow()
    window.show()
    window._open_reference(ref)
    try:
        assert window._pdf_sync.flush(ref)
        original = source.read_bytes()
        source.chmod(0o444)
        db.add_annotation(ref, 1, "page_note", "Retry this note")
        window._refresh_current_page_annotations()
        assert not window._pdf_sync.flush(ref)
        app.processEvents()
        assert ref in window._pdf_save_warnings
        assert sync.has_pending(db, ref) and source.read_bytes() == original
        source.chmod(0o644)
        window._retry_pdf_sync()
        assert window._pdf_sync.flush(ref)
        app.processEvents()
        assert not sync.has_pending(db, ref) and len(owned(source)) == 1
    finally:
        source.chmod(0o644)
        window.close()
        window._render_pool.waitForDone(8000)
