"""Reading analytics dashboard using the existing dark workspace styling."""

from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QProgressBar, QPushButton, QSpinBox, QTableWidget, QToolTip,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from reference_hub.services.reading_analytics import AnalyticsStore


def duration_text(seconds: float) -> str:
    if 0 < seconds < 60:
        return f"{max(1, round(seconds))}s"
    minutes = round(seconds / 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def label(text: str, role: str = "muted") -> QLabel:
    widget = QLabel(text)
    widget.setProperty("role", role)
    widget.setWordWrap(True)
    return widget


class ActivityChart(QWidget):
    def __init__(self, heatmap: bool = False) -> None:
        super().__init__()
        self.heatmap = heatmap
        self.report = {}
        self.period = "Daily"
        self.hits = []
        self.setMouseTracking(True)
        self.setMinimumHeight(155 if heatmap else 190)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        for rect, description in self.hits:
            if rect.contains(event.position()):
                QToolTip.showText(event.globalPosition().toPoint(), description, self)
                return
        QToolTip.hideText()

    def update_data(self, report: dict, period: str = "Daily") -> None:
        self.report, self.period = report, period
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        self.hits = []
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.report:
            return
        activity = self.report["activity"]
        today = self.report["today"]
        painter.setPen(QColor("#91a0b6"))
        if self.heatmap:
            end = today + timedelta(days=6 - today.weekday())
            start = end - timedelta(days=7 * 52 - 1)
            cell = min(15.0, max(4.0, (self.width() - 48) / 52), (self.height() - 42) / 7)
            for day in range(7):
                if day in (0, 2, 4):
                    painter.drawText(QPointF(0, 22 + day * (cell + 3) + cell), ("Mon", "", "Wed", "", "Fri", "", "")[day])
            for index in range(364):
                current = start + timedelta(days=index)
                value = activity.get(current.isoformat(), {})
                seconds = value.get("seconds", 0)
                color = "#202c3c" if seconds <= 0 else "#245e65" if seconds < 900 else "#319687" if seconds < 3600 else "#52d6bd"
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color))
                rect = QRectF(40 + (index // 7) * (cell + 2), 20 + (index % 7) * (cell + 3), cell, cell)
                painter.drawRoundedRect(rect, 2, 2)
                self.hits.append((rect, f"{current:%b %d, %Y} · {duration_text(seconds)} · {value.get('pages', 0)} pages"))
            painter.setPen(QColor("#91a0b6"))
            painter.drawText(QPointF(40, 13), start.strftime("%b %Y"))
            painter.drawText(QPointF(max(100, 40 + 52 * (cell + 2) - 75), 13), today.strftime("%b %Y"))
            return
        buckets = {}
        for day, value in activity.items():
            current = date.fromisoformat(day)
            key = current if self.period == "Daily" else current - timedelta(days=current.weekday()) if self.period == "Weekly" else current.replace(day=1)
            buckets[key] = buckets.get(key, 0) + value["seconds"]
        if self.period == "Daily":
            first = max(self.report["start"], today - timedelta(days=89))
            keys = [first + timedelta(days=i) for i in range((today - first).days + 1)]
        else:
            keys = sorted(buckets)[-(104 if self.period == "Weekly" else 60):]
        if not keys or not any(buckets.values()):
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No tracked activity in this range.")
            return
        maximum = max(buckets.get(key, 0) for key in keys) or 1
        left, top, bottom = 48, 12, self.height() - 30
        painter.drawText(QPointF(0, top + 9), duration_text(maximum))
        width = max(1, self.width() - left - 8) / len(keys)
        for index, key in enumerate(keys):
            height = (bottom - top) * buckets.get(key, 0) / maximum
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#52d6bd"))
            rect = QRectF(left + index * width, bottom - height, max(1, width - 3), height)
            painter.drawRoundedRect(rect, 2, 2)
            self.hits.append((QRectF(left + index * width, top, width, bottom - top),
                              f"{key:%b %d, %Y} · {duration_text(buckets.get(key, 0))}"))
            if index % max(1, len(keys) // 5) == 0:
                painter.setPen(QColor("#91a0b6"))
                painter.drawText(QPointF(left + index * width, bottom + 18), key.strftime("%b %d" if self.period != "Monthly" else "%b %y"))


class GoalDialog(QDialog):
    def __init__(self, store: AnalyticsStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Reading goal")
        layout = QFormLayout(self)
        self.period = QComboBox()
        self.period.addItems(["daily", "weekly"])
        self.metric = QComboBox()
        self.metric.addItems(["minutes", "pages"])
        self.target = QSpinBox()
        self.target.setRange(1, 100000)
        self.target.setValue(30)
        self.enabled = QCheckBox("Enabled")
        self.enabled.setChecked(True)
        layout.addRow("Period", self.period)
        layout.addRow("Measure", self.metric)
        layout.addRow("Target", self.target)
        layout.addRow(self.enabled)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self.period.currentTextChanged.connect(self._load)
        self.metric.currentTextChanged.connect(self._load)
        self._load()

    def _load(self, *_args) -> None:
        goal = next((g for g in self.store.goals() if g["period"] == self.period.currentText()
                     and g["metric"] == self.metric.currentText()), None)
        self.target.setValue(goal["target"] if goal else 30 if self.metric.currentText() == "minutes" else 10)
        self.enabled.setChecked(bool(goal["enabled"]) if goal else True)

    def save(self) -> None:
        self.store.set_goal(self.period.currentText(), self.metric.currentText(), self.target.value(), self.enabled.isChecked())


class AnalyticsPage(QWidget):
    idleChanged = Signal(int)

    def __init__(self, store: AnalyticsStore) -> None:
        super().__init__()
        self.store = store
        self.report = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 28, 34, 32)
        layout.setSpacing(18)
        header = QHBoxLayout()
        header.addWidget(label("Reading Analytics", "title"))
        header.addStretch(1)
        self.range = QComboBox()
        self.range.addItems(["7 days", "30 days", "90 days", "All time"])
        self.range.setCurrentIndex(1)
        self.range.currentIndexChanged.connect(self.refresh)
        header.addWidget(self.range)
        layout.addLayout(header)
        self.since = label("")
        layout.addWidget(self.since)
        self.cards = QGridLayout()
        self.cards.setSpacing(10)
        layout.addLayout(self.cards)
        layout.addWidget(label("Reading activity", "section"))
        self.chart_period = QComboBox()
        self.chart_period.addItems(["Daily", "Weekly", "Monthly"])
        self.chart_period.currentTextChanged.connect(self._chart)
        layout.addWidget(self.chart_period, 0, Qt.AlignmentFlag.AlignLeft)
        self.chart = ActivityChart()
        layout.addWidget(self.chart)
        layout.addWidget(label("Activity heatmap · last 52 weeks in selected range", "small"))
        self.heatmap = ActivityChart(True)
        layout.addWidget(self.heatmap)
        layout.addWidget(label("Reading goals", "section"))
        self.goal_rows = QVBoxLayout()
        layout.addLayout(self.goal_rows)
        goals = QPushButton("Configure goals")
        goals.clicked.connect(self._goals)
        layout.addWidget(goals, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(label("References · sorted by reading time", "section"))
        self.refs = self._table(["Reference", "Subject", "Time", "Pages read", "Unique all time", "Position / total", "Coverage", "Sessions", "First read", "Last read", "Status"])
        layout.addWidget(self.refs)
        self.complete = QPushButton("Toggle completion for selected reference")
        self.complete.clicked.connect(self._complete)
        layout.addWidget(self.complete, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(label("Subjects", "section"))
        self.subjects = self._table(["Subject", "Time", "Pages"])
        layout.addWidget(self.subjects)
        settings = QHBoxLayout()
        settings.addWidget(label("Pause after inactivity"))
        self.idle = QSpinBox()
        self.idle.setRange(1, 60)
        self.idle.setSuffix(" min")
        self.idle.setValue(max(1, min(60, int(store.setting("idle_seconds", "120")) // 60)))
        self.idle.valueChanged.connect(self._idle_changed)
        settings.addWidget(self.idle)
        settings.addStretch(1)
        layout.addLayout(settings)
        self.refresh()

    @staticmethod
    def _table(headers) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.horizontalHeader().setStretchLastSection(True)
        table.verticalHeader().hide()
        table.setMinimumHeight(140)
        table.setMaximumHeight(300)
        return table

    @staticmethod
    def _fill(table, rows) -> None:
        table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                table.setItem(row, col, QTableWidgetItem(str(value)))
        table.resizeColumnsToContents()

    def refresh(self, *_args) -> None:
        days = (7, 30, 90, None)[self.range.currentIndex()]
        self.report = self.store.report(days)
        r = self.report
        self.since.setText(f"Reliable tracking since {r['tracking_since']}. Older reading positions are excluded."
                           if r["tracking_since"] else "No tracked reading yet. Open a PDF and interact with the reader to begin.")
        while self.cards.count():
            widget = self.cards.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        values = [("Reading time", duration_text(r["seconds"])), ("Pages read", str(r["pages"])),
                  ("Sessions", str(r["sessions"])), ("Books completed", str(r["completed"])),
                  ("Currently reading", str(r["reading"])), ("Daily time avg.", duration_text(r["daily_seconds"])),
                  ("Daily pages avg.", f"{r['daily_pages']:.1f}"),
                  ("Current streak", f"{r['streak']} {'day' if r['streak'] == 1 else 'days'}")]
        for index, (name, value) in enumerate(values):
            card = QFrame()
            card.setObjectName("analyticsCard")
            card.setStyleSheet("QFrame#analyticsCard {background:#131d2b;border:1px solid #26344a;border-radius:11px;}")
            box = QVBoxLayout(card)
            box.addWidget(label(name, "small"))
            number = QLabel(value)
            number.setStyleSheet("font-size:22px;font-weight:700;color:#edf2fa;border:0;")
            box.addWidget(number)
            self.cards.addWidget(card, index // 4, index % 4)
        self._chart()
        self.heatmap.update_data(r)
        refs = r["references"]
        self._fill(self.refs, [(x["title"], x["subject"], duration_text(x["seconds"]),
                               x["pages"], x["unique_pages"],
                               f"{x['last_page'] or 1} / {x['total_pages'] or '—'}",
                               f"{100 * x['unique_pages'] / x['total_pages']:.1f}%" if x["total_pages"] else "—",
                               x["sessions"], (x["first_read"] or "—")[:10], (x["last_read"] or "—")[:10],
                               "Completed" if x["completed"] else "Reading" if x["first_read"] else "Untracked") for x in refs])
        self._fill(self.subjects, [(name, duration_text(v["seconds"]), v["pages"]) for name, v in r["subjects"].items()])
        while self.goal_rows.count():
            widget = self.goal_rows.takeAt(0).widget()
            if widget:
                widget.deleteLater()
        goals = self.store.goal_progress()
        if not goals:
            self.goal_rows.addWidget(label("No goals configured."))
        for goal in goals:
            row = QWidget()
            box = QVBoxLayout(row)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(label(f"{goal['period'].capitalize()} {goal['metric']} · "
                                f"{goal['current']:.1f} / {goal['target']}" + ("" if goal["enabled"] else " · Disabled")))
            progress = QProgressBar()
            progress.setRange(0, goal["target"] * 100)
            progress.setValue(min(goal["target"] * 100, round(goal["current"] * 100)))
            box.addWidget(progress)
            self.goal_rows.addWidget(row)

    def _chart(self, *_args) -> None:
        if self.report:
            self.chart.update_data(self.report, self.chart_period.currentText())

    def _goals(self) -> None:
        dialog = GoalDialog(self.store, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            dialog.save()
            self.refresh()

    def _complete(self) -> None:
        row = self.refs.currentRow()
        if row >= 0 and row < len(self.report["references"]):
            ref = self.report["references"][row]
            self.store.set_completed(ref["id"], not ref["completed"])
            self.refresh()

    def _idle_changed(self, minutes: int) -> None:
        self.store.set_setting("idle_seconds", str(minutes * 60))
        self.idleChanged.emit(minutes * 60)
