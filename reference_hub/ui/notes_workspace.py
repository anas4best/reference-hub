"""Markdown editing and browsing for the personal study workspace."""

from __future__ import annotations

import re
import sqlite3

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLabel, QInputDialog, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QStackedWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget,
)

from reference_hub.services.personal_notes import NoteConflict, NoteStore, PersonalNote


class MarkdownHighlighter(QSyntaxHighlighter):
    def __init__(self, document) -> None:
        super().__init__(document)
        self.formats = {}
        for name, color in (("heading", "#90aaff"), ("bold", "#e6d6a2"), ("code", "#79d9bd"), ("link", "#83c8ff")):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            if name in ("heading", "bold"):
                fmt.setFontWeight(700)
            self.formats[name] = fmt

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        fenced = self.previousBlockState() == 1
        if text.lstrip().startswith("```") or text.lstrip().startswith("~~~"):
            self.setCurrentBlockState(0 if fenced else 1)
            self.setFormat(0, len(text), self.formats["code"])
            return
        self.setCurrentBlockState(1 if fenced else 0)
        if fenced:
            self.setFormat(0, len(text), self.formats["code"])
            return
        if re.match(r"^#{1,6}\s", text):
            self.setFormat(0, len(text), self.formats["heading"])
        for pattern, kind in ((r"\*\*.+?\*\*", "bold"), (r"`[^`]+`", "code"), (r"\[[^\]]+\]\([^)]+\)", "link")):
            for match in re.finditer(pattern, text):
                self.setFormat(match.start(), len(match.group()), self.formats[kind])


class MarkdownEditor(QWidget):
    saved = Signal()

    def __init__(self, store: NoteStore) -> None:
        super().__init__()
        self.store = store
        self.note: PersonalNote | None = None
        self.expected = ""
        self.dirty = False
        self.loading = False
        self.blocked = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        modes = QHBoxLayout()
        self.edit_mode = QPushButton("Edit")
        self.preview_mode = QPushButton("Preview")
        for button in (self.edit_mode, self.preview_mode):
            button.setCheckable(True)
            modes.addWidget(button)
        self.edit_mode.clicked.connect(lambda: self._mode(False))
        self.preview_mode.clicked.connect(lambda: self._mode(True))
        self.status = QLabel("No note selected")
        self.status.setProperty("role", "small")
        modes.addStretch(1)
        modes.addWidget(self.status)
        layout.addLayout(modes)
        self.format_bar = QWidget()
        tools = QGridLayout(self.format_bar)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(3)
        for index, (text, tip, prefix, suffix) in enumerate((
            ("H", "Heading", "## ", ""), ("B", "Bold (Ctrl+B)", "**", "**"),
            ("I", "Italic (Ctrl+I)", "*", "*"), ("•", "Bulleted list", "- ", ""),
            ("1.", "Numbered list", "1. ", ""), ("</>", "Code block", "\n```\n", "\n```\n"),
            ("Link", "Insert link", "[", "](https://example.com)"),
            ("Table", "Insert table", "\n| Column | Column |\n| --- | --- |\n| Value | Value |\n", ""),
            ("$x$", "LaTeX equation", "$", "$"),
        )):
            button = QToolButton()
            button.setText(text)
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False, a=prefix, b=suffix: self._insert(a, b))
            tools.addWidget(button, index // 5, index % 5)
        layout.addWidget(self.format_bar)
        self.stack = QStackedWidget()
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("Write your Markdown notes here…")
        self.editor.setStyleSheet("QPlainTextEdit {font-family:monospace;font-size:14px;line-height:150%;padding:10px;}")
        self.highlighter = MarkdownHighlighter(self.editor.document())
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(True)
        self.stack.addWidget(self.editor)
        self.stack.addWidget(self.preview)
        layout.addWidget(self.stack, 1)
        self.conflict_bar = QWidget()
        conflict = QHBoxLayout(self.conflict_bar)
        conflict.setContentsMargins(0, 0, 0, 0)
        conflict.addWidget(QLabel("File changed externally. Draft preserved."))
        copy = QPushButton("Save copy")
        copy.clicked.connect(self._save_copy)
        reload_button = QPushButton("Reload")
        reload_button.clicked.connect(self._reload)
        conflict.addWidget(copy)
        conflict.addWidget(reload_button)
        layout.addWidget(self.conflict_bar)
        self.conflict_bar.hide()
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.flush)
        self.maximum_delay = QTimer(self)
        self.maximum_delay.setSingleShot(True)
        self.maximum_delay.timeout.connect(self.flush)
        self.watch = QTimer(self)
        self.watch.setInterval(3000)
        self.watch.timeout.connect(self._check_external)
        self.watch.start()
        self.editor.textChanged.connect(self._changed)
        for key, mark in (("Ctrl+B", "**"), ("Ctrl+I", "*")):
            shortcut = QShortcut(QKeySequence(key), self.editor)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(lambda m=mark: self._insert(m, m))
        self._mode(False)
        self.setEnabled(False)

    def _mode(self, preview: bool) -> None:
        self.edit_mode.setChecked(not preview)
        self.preview_mode.setChecked(preview)
        self.format_bar.setVisible(not preview)
        if preview:
            self.preview.setMarkdown(self.editor.toPlainText())
        self.stack.setCurrentIndex(int(preview))

    def _insert(self, prefix: str, suffix: str) -> None:
        cursor = self.editor.textCursor()
        selected = cursor.selectedText().replace("\u2029", "\n")
        cursor.insertText(prefix + selected + suffix)
        if not selected and suffix:
            cursor.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, len(suffix))
        self.editor.setTextCursor(cursor)
        self.editor.setFocus()

    def load(self, note: PersonalNote | None) -> bool:
        if not self.flush():
            return False
        self.loading = True
        self.note = note
        self.dirty = self.blocked = False
        self.conflict_bar.hide()
        self.setEnabled(note is not None)
        try:
            if note:
                draft = self.store.read_draft(note.id)
                try:
                    content, self.expected = self.store.read(note)
                except FileNotFoundError:
                    if not draft:
                        raise
                    content, self.expected = draft
                    self.blocked = self.dirty = True
                    self.conflict_bar.show()
                else:
                    if draft and draft[0] == content:
                        self.store.clear_draft(note.id)
                    elif draft:
                        content, draft_expected = draft
                        self.blocked = draft_expected != self.expected
                        self.expected = draft_expected
                        self.dirty = True
                        self.conflict_bar.setVisible(self.blocked)
                self.editor.setPlainText(content)
                self.status.setText("Recovered draft" if self.dirty else "Saved")
                if self.dirty and not self.blocked:
                    self.debounce.start(750)
            else:
                self.editor.clear()
                self.status.setText("No note selected")
            self._mode(False)
        except (OSError, UnicodeError, ValueError) as error:
            self.editor.clear()
            self.status.setText(f"Can't open note: {error}")
            self.setEnabled(False)
        finally:
            self.loading = False
        return True

    def _changed(self) -> None:
        if self.loading or not self.note:
            return
        self.dirty = True
        self.status.setText("Saving…")
        self.debounce.start(750)
        if not self.maximum_delay.isActive():
            self.maximum_delay.start(5000)

    def flush(self) -> bool:
        self.debounce.stop()
        self.maximum_delay.stop()
        if not self.dirty or not self.note:
            return True
        content = self.editor.toPlainText()
        try:
            # Keep a durable draft before attempting to replace the Markdown file.
            self.store.save_draft(self.note.id, content, self.expected)
        except OSError as error:
            self.status.setText(f"Draft couldn't be saved: {error}")
            return False
        if self.blocked:
            self.status.setText("Draft saved")
            return True
        try:
            self.expected = self.store.save(self.note, content, self.expected)
            self.dirty = False
            self.status.setText("Saved")
            self.saved.emit()
        except NoteConflict:
            self.blocked = True
            self.conflict_bar.show()
            self.status.setText("Draft saved")
        except (OSError, sqlite3.Error) as error:
            self.status.setText(f"Draft saved · {error}")
        return True

    def _check_external(self) -> None:
        if not self.note or self.loading or self.blocked:
            return
        try:
            _, current = self.store.read(self.note)
            if current != self.expected:
                self.blocked = True
                self.conflict_bar.show()
                self.status.setText("File changed externally")
        except (OSError, UnicodeError):
            self.blocked = True
            self.conflict_bar.show()
            self.status.setText("File unavailable")

    def _save_copy(self) -> None:
        if not self.note or not self.note.reference_id:
            self.status.setText("This reference was removed. Copy the text into a new note.")
            return
        try:
            new = self.store.create(self.note.reference_id, self.note.title + " (copy)",
                                    self.note.page_number, self.editor.toPlainText())
            self.store.clear_draft(self.note.id)
            self.dirty = False
            self.load(new)
            self.saved.emit()
        except (OSError, ValueError) as error:
            self.status.setText(f"Couldn't save copy: {error}")

    def _reload(self) -> None:
        if not self.note:
            return
        if QMessageBox.question(self, "Reload note?", "Discard the local draft and load the file from disk?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.read(self.note)
            self.store.clear_draft(self.note.id)
            self.dirty = False
            self.load(self.note)
        except (OSError, UnicodeError) as error:
            self.status.setText(f"Couldn't reload: {error}")


class NotesWorkspace(QWidget):
    navigateToPdf = Signal(int, int, str)
    closeRequested = Signal()

    def __init__(self, store: NoteStore, reference_id: int | None = None, page_getter=None) -> None:
        super().__init__()
        self.store, self.reference_id, self.page_getter = store, reference_id, page_getter
        self.current_id: str | None = None
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        self.sidebar = QWidget()
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(0, 0, 0, 0)
        heading = QHBoxLayout()
        title = QLabel("Personal notes")
        title.setStyleSheet("font-size:17px;font-weight:700;")
        heading.addWidget(title, 1)
        if reference_id is not None:
            close = QToolButton()
            close.setText("×")
            close.setToolTip("Close notes panel")
            close.clicked.connect(self.closeRequested)
            heading.addWidget(close)
        side.addLayout(heading)
        self.subject = QComboBox()
        self.references = QComboBox()
        if reference_id is None:
            side.addWidget(QLabel("Subject"))
            side.addWidget(self.subject)
            side.addWidget(QLabel("Reference"))
            side.addWidget(self.references)
            self.subject.currentIndexChanged.connect(self._filters)
            self.references.currentIndexChanged.connect(self.refresh)
        self.list_widget = QListWidget()
        self.list_widget.currentItemChanged.connect(self._select)
        side.addWidget(self.list_widget, 1)
        actions = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.rename_button = QPushButton("Rename")
        self.delete_button = QPushButton("Delete")
        self.new_button.clicked.connect(self._new)
        self.rename_button.clicked.connect(self._rename)
        self.delete_button.clicked.connect(self._delete)
        for button in (self.new_button, self.rename_button, self.delete_button):
            actions.addWidget(button)
        side.addLayout(actions)
        self.go = QPushButton("Go to PDF page")
        self.go.clicked.connect(self._go)
        side.addWidget(self.go)
        self.editor = MarkdownEditor(store)
        self.editor.saved.connect(self._saved)
        if reference_id is None:
            self.sidebar.setMinimumWidth(230)
            self.sidebar.setMaximumWidth(300)
            root.addWidget(self.sidebar)
            root.addWidget(self.editor, 1)
            self._load_filters()
        else:
            root.setDirection(QHBoxLayout.Direction.TopToBottom)
            root.addWidget(self.sidebar)
            self.list_widget.setMaximumHeight(112)
            root.addWidget(self.editor, 1)
            self._refresh_list()

    def _load_filters(self) -> None:
        self.subject.blockSignals(True)
        self.subject.clear()
        self.subject.addItem("All subjects", None)
        for category in self.store.db.categories():
            self.subject.addItem(category["name"], category["id"])
        self.subject.blockSignals(False)
        self._filters()

    def _filters(self, *_args) -> None:
        self.references.blockSignals(True)
        self.references.clear()
        self.references.addItem("All references", None)
        for ref in self.store.db.list_references(category_id=self.subject.currentData()):
            self.references.addItem(ref.title, ref.id)
        self.references.blockSignals(False)
        self._refresh_list()

    def refresh(self, *_args) -> None:
        self._refresh_list()

    def _refresh_list(self, select_id: str | None = None) -> None:
        selected = select_id or self.current_id
        notes = self.store.list(self.reference_id if self.reference_id is not None else self.references.currentData(),
                                None if self.reference_id is not None else self.subject.currentData())
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        row = -1
        for index, note in enumerate(notes):
            context = f" · p. {note.page_number}" if note.page_number else ""
            prefix = "" if self.reference_id is not None else f"{note.category_name} / {note.reference_title}\n"
            item = QListWidgetItem(prefix + note.title + context)
            item.setData(Qt.ItemDataRole.UserRole, note.id)
            self.list_widget.addItem(item)
            if note.id == selected:
                row = index
        if row < 0 and notes:
            row = 0
        self.list_widget.setCurrentRow(row)
        self.list_widget.blockSignals(False)
        if row >= 0:
            note_id = self.list_widget.item(row).data(Qt.ItemDataRole.UserRole)
            if note_id != self.current_id:
                self._open(note_id)
        elif self.current_id:
            if self.editor.load(None):
                self.current_id = None
        self._update_actions()

    def _open(self, note_id: str) -> None:
        note = self.store.get(note_id)
        if self.editor.load(note):
            self.current_id = note_id
        self._update_actions()

    def _select(self, current, previous) -> None:
        if current:
            self._open(current.data(Qt.ItemDataRole.UserRole))

    def _update_actions(self) -> None:
        note = self.store.get(self.current_id) if self.current_id else None
        self.rename_button.setEnabled(note is not None)
        self.delete_button.setEnabled(note is not None)
        self.go.setEnabled(bool(note and note.reference_id))
        self.go.setText("Go to PDF page" if note and note.page_number else "Open PDF")

    def _saved(self) -> None:
        # Keep the editor and cursor in place while updating the list after a save.
        if self.editor.note and self.editor.note.id != self.current_id:
            self.current_id = self.editor.note.id
            self._refresh_list(self.current_id)

    def select_note(self, note_id: str) -> None:
        self._refresh_list(note_id)

    def _new(self) -> None:
        if not self.flush():
            return
        ref_id = self.reference_id
        if ref_id is None:
            refs = self.store.db.list_references()
            if not refs:
                QMessageBox.information(self, "Add a reference", "Add a PDF reference before creating a note.")
                return
            choices = [f"{r.category_name} / {r.title} · {r.id}" for r in refs]
            choice, ok = QInputDialog.getItem(self, "Choose reference", "Reference", choices, 0, False)
            if not ok:
                return
            ref_id = refs[choices.index(choice)].id
        title, ok = QInputDialog.getText(self, "New note", "Note title")
        if not ok or not title.strip():
            return
        page = self.page_getter() if self.page_getter else None
        if self.reference_id is None:
            number, ok = QInputDialog.getInt(self, "PDF page", "Page number (0 for no page)", 0, 0, 100000)
            if not ok:
                return
            page = number or None
        try:
            note = self.store.create(ref_id, title, page)
            if self.reference_id is None:
                self.subject.blockSignals(True)
                self.subject.setCurrentIndex(0)
                self.subject.blockSignals(False)
                self._filters()
            self._refresh_list(note.id)
            self.editor.editor.setFocus()
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Couldn't create note", str(error))

    def _rename(self) -> None:
        if not self.current_id:
            return
        note = self.store.get(self.current_id)
        title, ok = QInputDialog.getText(self, "Rename note", "Note title", text=note.title)
        if ok and title.strip():
            self.store.rename(note.id, title)
            self._refresh_list(note.id)

    def _delete(self) -> None:
        if not self.current_id:
            return
        note = self.store.get(self.current_id)
        if QMessageBox.question(self, "Delete note?", f"Delete “{note.title}”?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        if not self.flush():
            return
        try:
            self.store.delete(note)
            self.editor.dirty = False
            self.editor.load(None)
            self.current_id = None
            self._refresh_list()
        except OSError as error:
            QMessageBox.warning(self, "Couldn't delete note", str(error))

    def _go(self) -> None:
        if self.current_id:
            note = self.store.get(self.current_id)
            if note.reference_id:
                self.navigateToPdf.emit(note.reference_id, note.page_number or 0, note.id)

    def flush(self) -> bool:
        return self.editor.flush()
