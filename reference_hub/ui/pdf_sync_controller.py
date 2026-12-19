"""Debounced, durable PDF saving through an isolated worker process."""

from __future__ import annotations

from collections import OrderedDict
import json
from pathlib import Path
import sys

from PySide6.QtCore import QEventLoop, QObject, QProcess, QTimer, Signal

from reference_hub.services.native_pdf_sync import has_pending


class PdfSyncController(QObject):
    completed = Signal(int, bool, str, bool)
    signatureRequired = Signal(int, str)
    idle = Signal()

    def __init__(self, database, parent=None):
        super().__init__(parent)
        self.database = database
        self.queue = OrderedDict()
        self.current = None
        self.errors = {}
        self.signed_blocked = {}
        self.signed_approvals = {}
        self.signed_resolutions = {}
        self.process = QProcess(self)
        self.process.started.connect(self._send)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._start_next)

    def schedule(self, reference_id: int, password=None, resolution=None, *, immediate=False):
        if reference_id in self.signed_blocked:
            return False
        if resolution is None:
            resolution = self.signed_resolutions.pop(reference_id, None)
        self.queue[reference_id] = (password, resolution)
        self.errors.pop(reference_id, None)
        self.timer.start(0 if immediate else 500)
        return True

    def request_signature_retry(self, reference_id: int):
        self.signed_blocked.pop(reference_id, None)
        self.errors.pop(reference_id, None)

    def approve_signed(self, reference_id: int, source_hash: str, password=None):
        if self.signed_blocked.get(reference_id) != source_hash:
            return
        self.signed_approvals[reference_id] = source_hash
        self.request_signature_retry(reference_id)
        self.schedule(reference_id, password, self.signed_resolutions.pop(reference_id, None), immediate=True)

    def _start_next(self):
        if self.current is not None:
            return
        if not self.queue:
            self.idle.emit()
            return
        reference_id, (password, resolution) = self.queue.popitem(last=False)
        self.current = (reference_id, password, resolution)
        self.request = {"database": str(self.database.path), "reference": reference_id,
                        "password": password, "resolution": resolution,
                        "signed_approval": self.signed_approvals.get(reference_id)}
        if getattr(sys, "frozen", False):
            program, arguments = sys.executable, ["--pdf-sync-worker"]
        else:
            program = sys.executable
            if Path(program).name.lower() == "pythonw.exe":
                program = str(Path(program).with_name("python.exe"))
            arguments = ["-m", "reference_hub.services.native_pdf_worker"]
            self.process.setWorkingDirectory(str(Path(__file__).resolve().parents[2]))
        self.process.start(program, arguments)

    def _send(self):
        self.process.write((json.dumps(self.request) + "\n").encode())
        self.process.closeWriteChannel()

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self.current is not None:
            self._complete({"ok": False, "message": self.process.errorString()})

    def _finished(self, code, status):
        if self.current is None:
            return
        output = bytes(self.process.readAllStandardOutput()).decode("utf-8", "replace")
        try:
            result = json.loads(output.splitlines()[-1])
        except (ValueError, IndexError):
            error = bytes(self.process.readAllStandardError()).decode("utf-8", "replace")
            result = {"ok": False, "message": error or "The PDF saving process stopped unexpectedly."}
        self._complete(result)

    def _complete(self, result):
        reference_id, password, resolution = self.current
        self.current = None
        ok = bool(result.get("ok"))
        message = result.get("message", "") if not ok else ("PDF saved" if result.get("written") else "PDF annotations up to date")
        conflict = bool(result.get("conflict"))
        if result.get("signed_hash"):
            source_hash = result["signed_hash"]
            self.signed_blocked[reference_id] = source_hash
            self.signed_resolutions[reference_id] = resolution
            self.signed_approvals.pop(reference_id, None)
            self.errors[reference_id] = (message, False)
            self.queue.pop(reference_id, None)
            self.signatureRequired.emit(reference_id, source_hash)
            self.timer.start(0)
            return
        if not ok:
            self.errors[reference_id] = (message, conflict)
            self.queue.pop(reference_id, None)
        else:
            if result.get("written") and reference_id in self.signed_approvals:
                self.signed_approvals[reference_id] = result["file_hash"]
            if has_pending(self.database, reference_id):
                self.queue.setdefault(reference_id, (password, None))
                message = "Saving PDF annotations…"
        self.completed.emit(reference_id, ok, message, conflict)
        self.timer.start(0)

    def flush(self, reference_id: int, password=None, resolution=None, timeout_ms=180_000) -> bool:
        if reference_id in self.signed_blocked:
            return False
        if resolution is not None or has_pending(self.database, reference_id):
            self.schedule(reference_id, password, resolution, immediate=True)
        if self.current is None and not self.queue:
            return reference_id not in self.errors
        loop = QEventLoop()
        timeout = QTimer()
        timeout.setSingleShot(True)
        self.idle.connect(loop.quit)
        timeout.timeout.connect(loop.quit)
        timeout.start(timeout_ms)
        self.timer.stop()
        self._start_next()
        if self.current is not None or self.queue:
            loop.exec()
        timeout.stop()
        self.idle.disconnect(loop.quit)
        return (self.current is None and not self.queue and reference_id not in self.errors
                and not has_pending(self.database, reference_id))
