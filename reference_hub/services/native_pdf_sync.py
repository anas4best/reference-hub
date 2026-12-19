"""Synchronize Reference Hub annotations with editable PDF annotations."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from reference_hub.database import ANNOTATION_KINDS, Annotation, LibraryDatabase, utc_now
from reference_hub.services.pdf_service import fitz

PREFIX = "ReferenceHub:"
COLORS = {"yellow": (1.0, 0.89, 0.43), "green": (0.47, 0.89, 0.65), "blue": (0.47, 0.72, 1.0)}
PDF_TYPES = {"highlight": "Highlight", "underline": "Underline", "strikeout": "StrikeOut",
             "text_note": "Text", "page_note": "Text", "pin_note": "Text", "area_note": "Square", "pen": "Ink"}


class SyncError(Exception):
    """A user-displayable synchronization failure."""


class SyncConflict(SyncError):
    """The PDF and the library have conflicting changes."""


class SignedPdfError(SyncError):
    """Saving requires explicit consent for this exact PDF revision."""

    def __init__(self, source_hash: str):
        super().__init__("This PDF contains a digital signature. Editing it may invalidate the signature.")
        self.source_hash = source_hash


def _references(value: str) -> list[int]:
    return [int(number) for number in re.findall(r"(\d+)\s+\d+\s+R\b", value)]


def _signature_value(document, owner: int, key: str) -> bool:
    """Recognize a populated signature dictionary without validating its signer."""
    kind, value = document.xref_get_key(owner, key)
    if kind == "null":
        return False
    if kind == "xref":
        target = int(value.split()[0])
        read = lambda name: document.xref_get_key(target, name)
    elif kind == "dict":
        read = lambda name: document.xref_get_key(owner, key + "/" + name)
    else:
        # An unexpected nonempty value is treated conservatively.
        return True
    range_kind, byte_range = read("ByteRange")
    content_kind, contents = read("Contents")
    if range_kind == "array" and any(int(n) for n in re.findall(r"\d+", byte_range)):
        return True
    if content_kind == "string" and any(ord(character) != 0 for character in contents):
        return True
    # A signature dictionary with neither a byte range nor contents is ambiguous.
    return range_kind == "null" and content_kind == "null"


def has_populated_signature(document) -> bool:
    """Inspect form values and certification references. SigFlags alone only indicates fields."""
    catalog = document.pdf_catalog()
    kind, fields = document.xref_get_key(catalog, "AcroForm/Fields")
    stack = [(xref, None) for xref in _references(fields)] if kind == "array" else []
    visited = set()
    while stack:
        xref, inherited_type = stack.pop()
        if xref in visited:
            continue
        visited.add(xref)
        field_kind, field_type = document.xref_get_key(xref, "FT")
        field_type = field_type if field_kind == "name" else inherited_type
        if field_type == "/Sig" and _signature_value(document, xref, "V"):
            return True
        kids_kind, kids = document.xref_get_key(xref, "Kids")
        if kids_kind == "array":
            stack.extend((child, field_type) for child in _references(kids))
    permission_kind, _ = document.xref_get_key(catalog, "Perms/DocMDP")
    return permission_kind != "null" and _signature_value(document, catalog, "Perms/DocMDP")


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@contextmanager
def _document_lock(database: LibraryDatabase, path: Path):
    """Serialize saves from Reference Hub instances using the same library."""
    directory = database.path.parent / ".pdf-sync-locks"
    directory.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.path.normcase(str(path.resolve())).encode()).hexdigest()
    with (directory / (key + ".lock")).open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise SyncError("Another Reference Hub process is saving this PDF. Retry shortly.") from error
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise SyncError("Another Reference Hub process is saving this PDF. Retry shortly.") from error
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _rounded(value):
    if isinstance(value, (tuple, list)):
        return [_rounded(item) for item in value]
    if isinstance(value, (int, float)):
        return round(float(value), 3)
    return value


def _native_id(annotation) -> str | None:
    name = annotation.info.get("id", "")
    if name.startswith(PREFIX) and re.fullmatch(r"[0-9a-f]{32}", name[len(PREFIX):]):
        return name[len(PREFIX):]
    return None


def _signature(annotation, page_number: int) -> str:
    kind = annotation.type[1]
    geometry = annotation.vertices if kind in {"Highlight", "Underline", "StrikeOut", "Ink"} else tuple(annotation.rect)
    value = [page_number, kind, _rounded(geometry), annotation.info.get("content", ""),
             _rounded(annotation.colors.get("stroke", [])), _rounded(annotation.opacity),
             annotation.border]
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _metadata(document, annotation) -> dict:
    kind, value = document.xref_get_key(annotation.xref, "RHData")
    if kind != "string":
        raise SyncConflict("A Reference Hub annotation has lost its synchronization metadata.")
    try:
        data = json.loads(value)
        if data["kind"] not in ANNOTATION_KINDS or PDF_TYPES[data["kind"]] != annotation.type[1]:
            raise ValueError("unsupported annotation type")
        return data
    except (ValueError, TypeError, KeyError) as error:
        raise SyncConflict("A Reference Hub annotation has invalid synchronization metadata.") from error


def _scan(document, pages=None) -> dict[str, tuple[int, object]]:
    found = {}
    for number in range(document.page_count) if pages is None else sorted(set(pages)):
        if not 0 <= number < document.page_count:
            raise SyncError(f"Page {number + 1} is no longer in this PDF.")
        page = document.load_page(number)
        for annotation in page.annots() or ():
            native_id = _native_id(annotation)
            if native_id:
                if native_id in found:
                    raise SyncConflict("The PDF contains duplicate Reference Hub annotation IDs.")
                found[native_id] = (number + 1, _signature(annotation, number + 1))
    return found


def _records(document) -> dict[str, dict]:
    records = {}
    for number in range(document.page_count):
        page = document.load_page(number)
        for annotation in page.annots() or ():
            native_id = _native_id(annotation)
            if not native_id:
                continue
            if native_id in records:
                raise SyncConflict("The PDF contains duplicate Reference Hub annotation IDs.")
            data = _metadata(document, annotation)
            data["page_number"] = number + 1
            data["signature"] = _signature(annotation, number + 1)
            data["native_id"] = native_id
            data["content"] = annotation.info.get("content", "")
            color = annotation.colors.get("stroke") or []
            if data["kind"] in {"highlight", "pen"} and len(color) == 3:
                data["color"] = min(COLORS, key=lambda name: sum((a - b) ** 2 for a, b in zip(color, COLORS[name])))
            vertices = annotation.vertices
            rotation = page.rotation_matrix
            if data["kind"] in {"highlight", "underline", "strikeout"} and vertices:
                positions = []
                for index in range(0, len(vertices), 4):
                    quad = fitz.Quad([fitz.Point(p) for p in vertices[index:index + 4]]) * rotation
                    positions.append(list(quad.rect))
                data["positions"] = positions
            elif data["kind"] == "pen" and vertices:
                data["stroke_points"] = [list(fitz.Point(p) * rotation) for stroke in vertices for p in stroke]
            elif data["kind"] == "area_note":
                data["positions"] = [list(annotation.rect * rotation)]
            elif data["kind"] in {"text_note", "pin_note"} and data.get("anchor"):
                old = fitz.Rect(data["anchor"]) * rotation
                new = annotation.rect * rotation
                dx, dy = new.x0 - old.x0, new.y0 - old.y0
                data["positions"] = [[r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy]
                                     for r in data.get("positions", [])]
            records[native_id] = data
    return records


def _open(path: Path, password: str | None):
    if fitz is None:
        raise SyncError("Saving native annotations requires PyMuPDF.")
    document = fitz.open(str(path))
    if not document.is_pdf:
        document.close()
        raise SyncError("The reference is not a PDF.")
    if document.needs_pass and (not password or not document.authenticate(password)):
        document.close()
        raise SyncError("The PDF password was not accepted.")
    return document


def _write_annotation(document, annotation: Annotation, native_id: str) -> None:
    if annotation.page_number > document.page_count:
        raise SyncError(f"Page {annotation.page_number} no longer exists.")
    page = document.load_page(annotation.page_number - 1)
    derotate = page.derotation_matrix
    kind = annotation.kind
    if kind in {"highlight", "underline", "strikeout"}:
        quads = [fitz.Rect(rect).quad * derotate for rect in annotation.positions]
        creator = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
                   "strikeout": page.add_strikeout_annot}[kind]
        native = creator(quads)
    elif kind == "pen":
        points = [tuple(fitz.Point(point) * derotate) for point in annotation.stroke_points]
        native = page.add_ink_annot([points])
    elif kind == "area_note":
        native = page.add_rect_annot(fitz.Rect(annotation.positions[0]) * derotate)
    else:
        if kind == "page_note":
            point = fitz.Point(max(0, page.rect.width - 30), 20)
        else:
            rect = annotation.positions[-1]
            point = fitz.Point(min(max(0, rect[2]), max(0, page.rect.width - 20)), max(0, rect[1]))
        native = page.add_text_annot(point * derotate, annotation.content, icon="Note")
    native.set_info(content=annotation.content, title="Reference Hub", subject=kind)
    if kind in {"highlight", "underline", "strikeout", "pen", "area_note"}:
        native.set_colors(stroke=COLORS.get(annotation.color, COLORS["blue"]))
    if kind == "highlight":
        native.set_opacity(0.35)
    elif kind == "pen":
        native.set_border(width=1.7)
    native.update()
    document.xref_set_key(native.xref, "NM", fitz.get_pdf_str(PREFIX + native_id))
    data = {key: value for key, value in asdict(annotation).items()
            if key in {"kind", "content", "selected_text", "color", "positions", "stroke_points"}}
    if kind in {"text_note", "pin_note"}:
        data["anchor"] = list(native.rect)
    document.xref_set_key(native.xref, "RHData", fitz.get_pdf_str(_json(data)))


def _update_native(document, annotation: Annotation, native_id: str) -> bool:
    page = document.load_page(annotation.page_number - 1)
    for native in page.annots() or ():
        if _native_id(native) != native_id:
            continue
        if native.type[1] != PDF_TYPES[annotation.kind]:
            return False
        native.set_info(content=annotation.content, title="Reference Hub", subject=annotation.kind)
        if annotation.kind in {"highlight", "underline", "strikeout", "pen", "area_note"}:
            native.set_colors(stroke=COLORS.get(annotation.color, COLORS["blue"]))
        if annotation.kind == "highlight":
            native.set_opacity(0.35)
        native.update()
        data = {key: value for key, value in asdict(annotation).items()
                if key in {"kind", "content", "selected_text", "color", "positions", "stroke_points"}}
        if annotation.kind in {"text_note", "pin_note"}:
            data["anchor"] = list(native.rect)
        document.xref_set_key(native.xref, "RHData", fitz.get_pdf_str(_json(data)))
        return True
    return False


def _delete_native(document, page_number: int, native_id: str) -> None:
    if not 1 <= page_number <= document.page_count:
        raise SyncConflict("An annotation's PDF page no longer exists.")
    page = document.load_page(page_number - 1)
    for annotation in list(page.annots() or ()):
        if _native_id(annotation) == native_id:
            page.delete_annot(annotation)
            return


def _backup(path: Path, digest: str) -> Path:
    backup = path.with_name(f"{path.name}.reference-hub-{digest[:16]}.bak")
    if backup.exists():
        if file_hash(backup) != digest:
            raise SyncError(f"The existing backup does not match the PDF: {backup}")
        return backup
    created = False
    try:
        with path.open("rb") as source, backup.open("xb") as target:
            created = True
            shutil.copyfileobj(source, target, 1024 * 1024)
            target.flush()
            os.fsync(target.fileno())
        if file_hash(backup) != digest:
            raise SyncConflict("The PDF changed while its backup was being created.")
    except Exception:
        if created:
            backup.unlink(missing_ok=True)
        raise
    return backup


def _finish(database: LibraryDatabase, reference_id: int, stage: dict) -> None:
    with database._connect() as connection:
        for entry in stage["entries"]:
            connection.execute(
                """UPDATE pdf_annotation_links SET applied_signature = ?,
                   pending = CASE WHEN revision = ? THEN 0 ELSE 1 END
                   WHERE reference_id = ? AND native_id = ?""",
                (entry["signature"], entry["revision"], reference_id, entry["id"]),
            )
            connection.execute(
                """DELETE FROM pdf_annotation_links WHERE reference_id = ? AND native_id = ?
                   AND annotation_id IS NULL AND revision = ? AND applied_signature IS NULL""",
                (reference_id, entry["id"], entry["revision"]),
            )
        connection.execute(
            "UPDATE pdf_sync_documents SET file_hash = ?, staged_json = NULL WHERE reference_id = ?",
            (stage["target_hash"], reference_id),
        )


def _import_records(database: LibraryDatabase, reference_id: int, records: dict, links: list[dict]) -> None:
    """Import external edits only for links with no pending local changes."""
    now = utc_now()
    by_id = {link["native_id"]: link for link in links}
    with database._connect() as connection:
        for native_id, data in records.items():
            link = by_id.get(native_id)
            if link and (link["pending"] or link["applied_signature"] == data["signature"]):
                continue
            kind = data["kind"]
            positions, strokes = data.get("positions", []), data.get("stroke_points", [])
            selected = data.get("selected_text")
            content = data.get("content", "")
            color = data.get("color")
            if kind not in ANNOTATION_KINDS or color not in {None, *COLORS}:
                raise SyncConflict("An imported annotation contains unsupported data.")
            try:
                positions = json.loads(database._positions_json(positions))
                strokes = json.loads(database._stroke_json(strokes))
                if (kind in {"highlight", "underline", "strikeout", "text_note", "area_note", "pin_note"} and not positions
                        or kind == "pen" and not strokes
                        or not isinstance(content, str)
                        or selected is not None and not isinstance(selected, str)):
                    raise ValueError("Incomplete annotation")
            except (TypeError, ValueError, OverflowError) as error:
                raise SyncConflict("An imported annotation has invalid content or coordinates.") from error
            if link:
                row = connection.execute(
                    "SELECT revision, pending FROM pdf_annotation_links WHERE reference_id = ? AND native_id = ?",
                    (reference_id, native_id),
                ).fetchone()
                if not row or row["revision"] != link["revision"] or row["pending"]:
                    raise SyncConflict("Annotations changed during synchronization. Retry saving.")
                annotation_id = link["annotation_id"]
                connection.execute(
                    """UPDATE annotations SET page_number = ?, content = ?, selected_text = ?, color = ?,
                       positions_json = ?, stroke_json = ?, updated_at = ? WHERE id = ? AND reference_id = ?""",
                    (data["page_number"], content, selected, color, _json(positions), _json(strokes),
                     now, annotation_id, reference_id),
                )
            else:
                cursor = connection.execute(
                    """INSERT INTO annotations(reference_id, page_number, kind, content, selected_text, color,
                       positions_json, stroke_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (reference_id, data["page_number"], kind, content, selected, color,
                     _json(positions), _json(strokes), now, now),
                )
                annotation_id = cursor.lastrowid
                connection.execute(
                    "UPDATE pdf_annotation_links SET native_id = ? WHERE reference_id = ? AND annotation_id = ?",
                    (native_id, reference_id, annotation_id),
                )
            connection.execute(
                """UPDATE pdf_annotation_links SET pending = 0, applied_signature = ?, page_number = ?
                   WHERE reference_id = ? AND native_id = ?""",
                (data["signature"], data["page_number"], reference_id, native_id),
            )
        for link in links:
            if not link["pending"] and link["applied_signature"] and link["native_id"] not in records:
                current = connection.execute(
                    "SELECT revision, pending FROM pdf_annotation_links WHERE reference_id = ? AND native_id = ?",
                    (reference_id, link["native_id"]),
                ).fetchone()
                if not current or current["revision"] != link["revision"] or current["pending"]:
                    raise SyncConflict("Annotations changed during synchronization. Retry saving.")
                connection.execute("DELETE FROM annotations WHERE reference_id = ? AND id = ?",
                                   (reference_id, link["annotation_id"]))
                connection.execute("DELETE FROM pdf_annotation_links WHERE reference_id = ? AND native_id = ?",
                                   (reference_id, link["native_id"]))


def _links(database: LibraryDatabase, reference_id: int) -> list[dict]:
    with database._connect() as connection:
        return [dict(row) for row in connection.execute(
            "SELECT * FROM pdf_annotation_links WHERE reference_id = ?", (reference_id,)
        )]


def managed_ids(database: LibraryDatabase, reference_id: int) -> frozenset[str]:
    return frozenset(link["native_id"] for link in _links(database, reference_id))


def has_pending(database: LibraryDatabase, reference_id: int) -> bool:
    with database._connect() as connection:
        return bool(connection.execute(
            "SELECT 1 FROM pdf_annotation_links WHERE reference_id = ? AND pending = 1 LIMIT 1",
            (reference_id,),
        ).fetchone())


def _state(database: LibraryDatabase, reference_id: int) -> dict:
    with database._connect() as connection:
        connection.execute("INSERT OR IGNORE INTO pdf_sync_documents(reference_id) VALUES (?)", (reference_id,))
        return dict(connection.execute(
            "SELECT * FROM pdf_sync_documents WHERE reference_id = ?", (reference_id,)
        ).fetchone())


def sync_reference(database: LibraryDatabase, reference_id: int, password: str | None = None,
                   resolution: str | None = None, signed_approval: str | None = None) -> dict:
    """Reconcile and atomically save one original PDF. Pending revisions survive failures."""
    reference = database.get_reference(reference_id)
    if not reference or not reference.path.is_file():
        raise SyncError("The original PDF is missing or inaccessible. Relink it in the library.")
    with _document_lock(database, reference.path):
        return _sync_reference(database, reference_id, reference.path, password, resolution, signed_approval)


def _sync_reference(database: LibraryDatabase, reference_id: int, path: Path,
                    password: str | None, resolution: str | None, signed_approval: str | None) -> dict:
    source_hash = file_hash(path)
    state = _state(database, reference_id)
    if state["staged_json"]:
        stage = json.loads(state["staged_json"])
        if source_hash == stage["target_hash"]:
            _finish(database, reference_id, stage)
        elif source_hash == stage["source_hash"]:
            with database._connect() as connection:
                connection.execute("UPDATE pdf_sync_documents SET staged_json = NULL WHERE reference_id = ?",
                                   (reference_id,))
        elif resolution:
            with database._connect() as connection:
                connection.execute("UPDATE pdf_sync_documents SET staged_json = NULL WHERE reference_id = ?",
                                   (reference_id,))
        else:
            raise SyncConflict("The PDF changed during an interrupted save. Choose which version to keep.")
        state = _state(database, reference_id)

    links = _links(database, reference_id)
    changed = state["file_hash"] != source_hash
    records = {}
    if changed or resolution:
        with _open(path, password) as document:
            records = _records(document)
        known_present = any(link["native_id"] in records for link in links if link["applied_signature"])
        previously_saved = any(link["applied_signature"] for link in links)
        if state["file_hash"] and previously_saved and not known_present and not resolution:
            raise SyncConflict("The PDF may have been replaced or its annotations removed outside Reference Hub. "
                               "Choose which version to keep.")
        conflicts = [link for link in links if link["pending"] and
                     link["applied_signature"] != records.get(link["native_id"], {}).get("signature") and
                     not (link["annotation_id"] is None and link["native_id"] not in records)]
        if conflicts and not resolution:
            raise SyncConflict("The same annotations changed in both the PDF and Reference Hub. "
                               "Choose which version to keep.")
        if resolution == "pdf":
            # Preserve the pre-resolution library, including all pending edits.
            from reference_hub.storage import backup_database_file
            backup_database_file(database.path)
            with database._connect() as connection:
                for link in links:
                    if link["pending"]:
                        connection.execute("DELETE FROM annotations WHERE reference_id = ? AND id = ?",
                                           (reference_id, link["annotation_id"]))
                        connection.execute("DELETE FROM pdf_annotation_links WHERE reference_id = ? AND native_id = ?",
                                           (reference_id, link["native_id"]))
            links = _links(database, reference_id)
        elif resolution == "hub":
            with database._connect() as connection:
                for link in links:
                    current = records.get(link["native_id"], {}).get("signature")
                    if current != link["applied_signature"]:
                        connection.execute(
                            """UPDATE pdf_annotation_links SET pending = 1, revision = revision + 1
                               WHERE reference_id = ? AND native_id = ?""",
                            (reference_id, link["native_id"]),
                        )
            links = _links(database, reference_id)
        _import_records(database, reference_id, records, links)
        links = _links(database, reference_id)

    pending = [link for link in links if link["pending"]]
    if not pending:
        with database._connect() as connection:
            connection.execute("UPDATE pdf_sync_documents SET file_hash = ? WHERE reference_id = ?",
                               (source_hash, reference_id))
        return {"written": False, "backup": state["backup_path"]}

    mode = path.stat().st_mode
    if not mode & 0o222 or not os.access(path, os.W_OK) or not os.access(path.parent, os.W_OK):
        raise SyncError("The original PDF or its folder is read-only. Check its permissions and retry.")
    with _open(path, password) as document:
        signed = has_populated_signature(document)
        if signed and signed_approval != source_hash:
            raise SignedPdfError(source_hash)
        if signed and not document.can_save_incrementally():
            raise SyncError("This signed PDF cannot be updated incrementally. Its original file was not changed.")
    # A backup is also made for an explicitly chosen overwrite of external edits.
    backup = _backup(path, source_hash) if not state["backup_path"] or resolution == "hub" else Path(state["backup_path"])
    if not backup.is_file():
        backup = _backup(path, source_hash)
    with database._connect() as connection:
        connection.execute("UPDATE pdf_sync_documents SET backup_path = ? WHERE reference_id = ?",
                           (str(backup), reference_id))
    annotations = {item.id: item for item in database.list_annotations(reference_id)}
    entries = []
    descriptor, temp_name = tempfile.mkstemp(prefix=".reference-hub-", suffix=".pdf", dir=path.parent)
    os.close(descriptor)
    temporary = Path(temp_name)
    rewrite = None
    try:
        shutil.copy2(path, temporary)
        if file_hash(temporary) != source_hash:
            raise SyncConflict("The PDF changed while preparing the save. Retry.")
        with _open(temporary, password) as document:
            if document.metadata.get("encryption"):
                authentication = document.authenticate(password or "")
                if not authentication & 4 and not document.permissions & fitz.PDF_PERM_ANNOTATE:
                    raise SyncError("This PDF does not permit annotations with the supplied password. "
                                    "Open it with the owner password to save changes.")
            if signed and not document.can_save_incrementally():
                raise SyncError("This signed PDF cannot be updated incrementally. Its original file was not changed.")
            for link in pending:
                native_id = link["native_id"]
                old_page = records.get(native_id, {}).get("page_number", link["page_number"])
                annotation = annotations.get(link["annotation_id"])
                if annotation is None:
                    _delete_native(document, old_page, native_id)
                elif resolution == "hub" and native_id in records:
                    _delete_native(document, old_page, native_id)
                    _write_annotation(document, annotation, native_id)
                elif not _update_native(document, annotation, native_id):
                    _delete_native(document, old_page, native_id)
                    _write_annotation(document, annotation, native_id)
                entries.append({"id": native_id, "revision": link["revision"]})
            if document.can_save_incrementally():
                document.saveIncr()
            else:
                descriptor, other_name = tempfile.mkstemp(prefix=".reference-hub-rewrite-", suffix=".pdf", dir=path.parent)
                os.close(descriptor)
                rewrite = Path(other_name)
                document.save(str(rewrite), garbage=0, encryption=fitz.PDF_ENCRYPT_KEEP)
        if rewrite is not None:
            # Close the source document before replacing it on Windows.
            os.chmod(rewrite, mode)
            os.replace(rewrite, temporary)
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        with _open(temporary, password) as document:
            signatures = _scan(document, {link["page_number"] - 1 for link in pending})
        for entry in entries:
            entry["signature"] = signatures.get(entry["id"], (None, None))[1]
        stage = {"source_hash": source_hash, "target_hash": file_hash(temporary), "entries": entries}
        with database._connect() as connection:
            connection.execute("UPDATE pdf_sync_documents SET staged_json = ? WHERE reference_id = ?",
                               (_json(stage), reference_id))
        if file_hash(path) != source_hash:
            raise SyncConflict("The PDF changed before replacement. Your edits remain in the library.")
        os.replace(temporary, path)
        if os.name != "nt":
            try:
                directory = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            except OSError:
                pass
        _finish(database, reference_id, stage)
        return {"written": True, "backup": str(backup), "file_hash": stage["target_hash"]}
    finally:
        temporary.unlink(missing_ok=True)
        if rewrite is not None:
            rewrite.unlink(missing_ok=True)
