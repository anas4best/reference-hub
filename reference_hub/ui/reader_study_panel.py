"""Contents, bookmarks and document search for the current reader."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path
import sys

from PySide6.QtCore import QObject, QProcess, QSize, Qt, Signal
from PySide6.QtGui import QAbstractTextDocumentLayout, QTextDocument
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTabWidget, QToolButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from reference_hub.database import LibraryDatabase

RESULT_ROLE = int(Qt.ItemDataRole.UserRole) + 1


class SearchResultDelegate(QStyledItemDelegate):
    """Draw the matched part of a snippet using the reader's accent color."""

    def _document(self, item, width: int) -> QTextDocument:
        result = item.data(RESULT_ROLE)
        document = QTextDocument()
        document.setDocumentMargin(0)
        document.setHtml(
            f'<div style="color:#aebbd0;font-size:11px">Page {result["page"]}</div>'
            f'<div style="color:#edf2fa;font-size:12px">{escape(result["before"])}'
            f'<span style="background:#ffe36e;color:#172033;font-weight:600">{escape(result["match"])}</span>'
            f'{escape(result["after"])}</div>'
        )
        document.setTextWidth(max(80, width))
        return document

    def paint(self, painter, option, index) -> None:
        if not index.data(RESULT_ROLE):
            super().paint(painter, option, index)
            return
        style_option = QStyleOptionViewItem(option)
        self.initStyleOption(style_option, index)
        style_option.text = ""
        style = style_option.widget.style() if style_option.widget else None
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, style_option, painter, style_option.widget)
        painter.save()
        painter.translate(option.rect.left() + 6, option.rect.top() + 5)
        painter.setClipRect(0, 0, option.rect.width() - 12, option.rect.height() - 10)
        context = QAbstractTextDocumentLayout.PaintContext()
        document = self._document(index, option.rect.width() - 12)
        try:
            document.documentLayout().draw(painter, context)
        finally:
            painter.restore()

    def sizeHint(self, option, index) -> QSize:
        if not index.data(RESULT_ROLE):
            return super().sizeHint(option, index)
        view = self.parent()
        width = max(80, view.viewport().width()) if isinstance(view, QListWidget) else 260
        document = self._document(index, width - 12)
        return QSize(width, min(110, round(document.size().height()) + 12))


class StudyWorker(QObject):
    message = Signal(object)
    ended = Signal()

    def __init__(self, request: dict, parent: QObject) -> None:
        super().__init__(parent)
        self.request = request
        self.process = QProcess(self)
        self.buffer = b""
        self.cancelled = False
        self.received_error = False
        self.process.started.connect(self._send)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)

    def start(self) -> None:
        if getattr(sys, "frozen", False):
            self.process.start(sys.executable, ["--pdf-study-worker"])
        else:
            self.process.setWorkingDirectory(str(Path(__file__).resolve().parents[2]))
            self.process.start(sys.executable, ["-m", "reference_hub.services.pdf_study_worker"])

    def _send(self) -> None:
        self.process.write((json.dumps(self.request) + "\n").encode())
        self.process.closeWriteChannel()

    def _read(self) -> None:
        self.buffer += bytes(self.process.readAllStandardOutput())
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            if self.cancelled:
                continue
            try:
                message = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if message.get("type") == "error":
                self.received_error = True
            self.message.emit(message)

    def _error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart and not self.cancelled:
            self.received_error = True
            self.message.emit({"type": "error", "message": self.process.errorString()})
            self.ended.emit()
            self.deleteLater()

    def _finished(self, code: int, status: QProcess.ExitStatus) -> None:
        self._read()
        if not self.cancelled and (code != 0 or status == QProcess.ExitStatus.CrashExit) and not self.received_error:
            self.message.emit({"type": "error", "message": "The PDF worker stopped unexpectedly."})
        self.ended.emit()
        self.deleteLater()

    def cancel(self, wait: bool = False) -> None:
        self.cancelled = True
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            if wait:
                self.process.waitForFinished(1000)


class ReaderStudyPanel(QFrame):
    goToPage = Signal(int)
    searchMatch = Signal(object)
    matchesChanged = Signal()

    def __init__(self, database: LibraryDatabase, reference_id: int, document, parent=None) -> None:
        super().__init__(parent)
        self.database = database
        self.reference_id = reference_id
        self.document = document
        self.current_page = 1
        self.outline_worker: StudyWorker | None = None
        self.search_worker: StudyWorker | None = None
        self.outline_loaded = False
        self.results: list[dict] = []
        self.results_by_page: dict[int, list[int]] = {}
        self.setObjectName("studyPanel")
        self.setFixedWidth(310)
        self.setStyleSheet(
            "QFrame#studyPanel { background:#111925; border:1px solid #26344a; border-radius:10px; }"
            "QTreeWidget, QListWidget { background:#141d2b; border:1px solid #2a374b; border-radius:7px; }"
            "QTreeWidget::item:selected, QListWidget::item:selected { background:#263b61; }"
            "QTabBar::tab { background:#182233; color:#b6c5e3; padding:7px 8px; }"
            "QTabBar::tab:selected { background:#263b61; color:#edf2fa; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("Study tools")
        title.setStyleSheet("font-size:15px;font-weight:700;border:0;color:#edf2fa;")
        header.addWidget(title)
        header.addStretch(1)
        self.close_button = QToolButton()
        self.close_button.setText("×")
        self.close_button.setToolTip("Close study tools")
        header.addWidget(self.close_button)
        layout.addLayout(header)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        contents = QWidget()
        contents_layout = QVBoxLayout(contents)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemClicked.connect(self._outline_clicked)
        self.tree.itemActivated.connect(self._outline_clicked)
        contents_layout.addWidget(self.tree, 1)
        self.outline_status = self._status_label("Open Contents to load the document outline.")
        contents_layout.addWidget(self.outline_status)
        self.tabs.addTab(contents, "Contents")

        bookmarks = QWidget()
        bookmark_layout = QVBoxLayout(bookmarks)
        self.add_button = QPushButton("Bookmark this page")
        self.add_button.clicked.connect(self._add_bookmark)
        bookmark_layout.addWidget(self.add_button)
        self.bookmarks = QListWidget()
        self.bookmarks.itemClicked.connect(self._bookmark_clicked)
        self.bookmarks.itemActivated.connect(self._bookmark_clicked)
        bookmark_layout.addWidget(self.bookmarks, 1)
        self.remove_button = QPushButton("Remove selected bookmark")
        self.remove_button.clicked.connect(self._remove_bookmark)
        bookmark_layout.addWidget(self.remove_button)
        self.bookmark_status = self._status_label("")
        bookmark_layout.addWidget(self.bookmark_status)
        self.tabs.addTab(bookmarks, "Bookmarks")

        search = QWidget()
        search_layout = QVBoxLayout(search)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Find text in this PDF…")
        self.query.returnPressed.connect(self.start_search)
        search_layout.addWidget(self.query)
        find = QPushButton("Find in PDF")
        find.clicked.connect(self.start_search)
        search_layout.addWidget(find)
        self.search_status = self._status_label("Enter text to search this PDF.")
        search_layout.addWidget(self.search_status)
        navigation = QHBoxLayout()
        self.previous = QPushButton("Prev result")
        self.next = QPushButton("Next result")
        self.previous.clicked.connect(lambda: self._step_result(-1))
        self.next.clicked.connect(lambda: self._step_result(1))
        navigation.addWidget(self.previous)
        navigation.addWidget(self.next)
        search_layout.addLayout(navigation)
        self.result_list = QListWidget()
        self.result_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.result_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.result_list.setItemDelegate(SearchResultDelegate(self.result_list))
        self.result_list.currentRowChanged.connect(self._result_selected)
        search_layout.addWidget(self.result_list, 1)
        self.tabs.addTab(search, "Search")
        self.tabs.currentChanged.connect(self._tab_changed)
        self._refresh_bookmarks()
        self._update_result_buttons()

    @staticmethod
    def _status_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "small")
        label.setWordWrap(True)
        return label

    def activate(self) -> None:
        self._tab_changed(self.tabs.currentIndex())

    def _tab_changed(self, index: int) -> None:
        if index == 0 and not self.outline_loaded and not self.outline_worker:
            self.outline_status.setText("Loading document outline…")
            worker = StudyWorker({**self.document.study_request(), "operation": "outline"}, self)
            self.outline_worker = worker
            worker.message.connect(self._outline_message)
            worker.ended.connect(lambda: self._outline_ended(worker))
            worker.start()
        elif index == 1:
            self._refresh_bookmarks()
        elif index == 2:
            self.query.setFocus()

    def _outline_ended(self, worker) -> None:
        if self.outline_worker is worker:
            self.outline_worker = None

    def _outline_message(self, message: dict) -> None:
        if message["type"] == "error":
            self.outline_status.setText(f"Contents couldn't be loaded. {message['message']}")
        if message["type"] != "outline":
            return
        self.outline_loaded = True
        self.tree.clear()
        stack = []
        for level, title, page in message["items"]:
            while len(stack) >= level:
                stack.pop()
            item = QTreeWidgetItem([" ".join(str(title).split())])
            if stack:
                stack[-1].addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            stack.append(item)
            if 1 <= page <= self.document.page_count:
                item.setData(0, Qt.ItemDataRole.UserRole, page)
                item.setToolTip(0, f"Go to page {page}")
            else:
                item.setToolTip(0, "This entry has no local PDF page.")
        self.outline_status.setText("" if message["items"] else "This PDF has no built-in Table of Contents.")
        self.tree.expandToDepth(0)

    def _outline_clicked(self, item, *_args) -> None:
        page = item.data(0, Qt.ItemDataRole.UserRole)
        if page:
            self.goToPage.emit(page)

    def set_current_page(self, page: int) -> None:
        self.current_page = page
        self.add_button.setText(f"Bookmark page {page}")

    def _refresh_bookmarks(self) -> None:
        self.bookmarks.clear()
        for page in self.database.list_bookmarks(self.reference_id):
            item = QListWidgetItem(f"Page {page}")
            item.setData(Qt.ItemDataRole.UserRole, page)
            self.bookmarks.addItem(item)
        self.bookmark_status.setText("Bookmarks are saved separately from reading progress."
                                     if self.bookmarks.count() else "No bookmarks yet. Reading progress is saved automatically.")
        self.remove_button.setEnabled(self.bookmarks.count() > 0)
        self.set_current_page(self.current_page)

    def _add_bookmark(self) -> None:
        try:
            added = self.database.add_bookmark(self.reference_id, self.current_page)
        except Exception as error:
            self.bookmark_status.setText(f"Bookmark couldn't be saved. {error}")
            return
        self._refresh_bookmarks()
        if not added:
            self.bookmark_status.setText(f"Page {self.current_page} is already bookmarked.")

    def _remove_bookmark(self) -> None:
        item = self.bookmarks.currentItem()
        if item:
            try:
                self.database.remove_bookmark(self.reference_id, item.data(Qt.ItemDataRole.UserRole))
            except Exception as error:
                self.bookmark_status.setText(f"Bookmark couldn't be removed. {error}")
                return
            self._refresh_bookmarks()
            self.bookmark_status.setText("Bookmark removed.")
        else:
            self.bookmark_status.setText("Select a bookmark to remove it.")

    def _bookmark_clicked(self, item) -> None:
        self.goToPage.emit(item.data(Qt.ItemDataRole.UserRole))

    def start_search(self) -> None:
        if self.search_worker:
            self.search_worker.cancel()
            self.search_worker = None
        self.results = []
        self.results_by_page = {}
        self.result_list.clear()
        self.matchesChanged.emit()
        self._update_result_buttons()
        query = self.query.text().strip()
        if not query:
            self.search_status.setText("Enter text to search this PDF.")
            return
        self.search_status.setText("Searching…")
        worker = StudyWorker({**self.document.study_request(), "operation": "search", "query": query}, self)
        self.search_worker = worker
        worker.message.connect(lambda message: self._search_message(worker, message))
        worker.ended.connect(lambda: self._search_ended(worker))
        worker.start()

    def _search_ended(self, worker) -> None:
        if self.search_worker is worker:
            self.search_worker = None

    def _search_message(self, worker, message: dict) -> None:
        if worker is not self.search_worker:
            return
        kind = message["type"]
        if kind == "matches":
            items = []
            for result in message["items"]:
                self.results_by_page.setdefault(result["page"], []).append(len(self.results))
                self.results.append(result)
                snippet = result["before"] + result["match"] + result["after"]
                item = QListWidgetItem(f"Page {result['page']}\n{snippet}")
                item.setData(RESULT_ROLE, result)
                item.setToolTip(f"Page {result['page']}\n{snippet}")
                items.append(item)
            for item in items:
                self.result_list.addItem(item)
            self.search_status.setText(f"Searching… {len(self.results)} matches found")
            self._update_result_buttons()
            if self.current_page in self.results_by_page:
                self.matchesChanged.emit()
        elif kind == "progress":
            self.search_status.setText(f"Searching page {message['page']:,} of {message['total']:,} · {len(self.results)} matches")
        elif kind == "done":
            count = len(self.results)
            self.search_status.setText(f"{count:,} matches" if count else "No matches found in this PDF.")
        elif kind == "error":
            self.search_status.setText(f"Search couldn't finish. {message['message']}")

    def _update_result_buttons(self) -> None:
        self.previous.setEnabled(bool(self.results))
        self.next.setEnabled(bool(self.results))

    def _step_result(self, delta: int) -> None:
        if not self.results:
            return
        current = self.result_list.currentRow()
        target = (current + delta) % len(self.results) if current >= 0 else (0 if delta > 0 else len(self.results) - 1)
        self.result_list.setCurrentRow(target)

    def _result_selected(self, row: int) -> None:
        if 0 <= row < len(self.results):
            self.searchMatch.emit(self.results[row])
            self.matchesChanged.emit()

    def page_matches(self, page: int) -> tuple[list[list], int | None]:
        selected = self.result_list.currentRow()
        matches = []
        active = None
        for index in self.results_by_page.get(page, []):
            if index == selected:
                active = len(matches)
            matches.append(self.results[index]["positions"])
        return matches, active

    def stop(self) -> None:
        for worker in (self.outline_worker, self.search_worker):
            if worker:
                worker.cancel(wait=True)
        self.outline_worker = None
        self.search_worker = None
