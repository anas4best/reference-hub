"""Persistent reading activity and calendar-based analytics."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Callable
import time as monotonic_time

from reference_hub.database import LibraryDatabase


def local_now() -> datetime:
    return datetime.now().astimezone()


class AnalyticsStore:
    def __init__(self, database: LibraryDatabase) -> None:
        self.db = database

    def setting(self, key: str, default: str) -> str:
        with self.db._connect() as conn:
            row = conn.execute("SELECT value FROM workspace_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.db._connect() as conn:
            conn.execute("INSERT INTO workspace_settings(key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    def finalize_interrupted(self) -> None:
        # Only persisted checkpoints count. Never infer time while the app was closed.
        with self.db._connect() as conn:
            conn.execute("UPDATE reading_sessions SET ended_at = last_activity_at WHERE ended_at IS NULL")

    def start(self, reference_id: int, page: int, now: datetime) -> int:
        stamp = now.isoformat(timespec="milliseconds")
        with self.db._connect() as conn:
            cursor = conn.execute("INSERT INTO reading_sessions(reference_id, started_at, last_activity_at) "
                                  "VALUES (?, ?, ?)", (reference_id, stamp, stamp))
            session = int(cursor.lastrowid)
            conn.execute("INSERT INTO session_pages VALUES (?, ?, ?)", (session, page, stamp))
        return session

    def checkpoint(self, session: int, end: datetime, segments: list[tuple[str, float]],
                   page: int | None = None, finished: bool = False) -> None:
        stamp = end.isoformat(timespec="milliseconds")
        seconds = sum(value for _, value in segments)
        with self.db._connect() as conn:
            conn.execute("UPDATE reading_sessions SET seconds = seconds + ?, last_activity_at = ?, "
                         "ended_at = CASE WHEN ? THEN ? ELSE ended_at END WHERE id = ?",
                         (seconds, stamp, finished, stamp, session))
            conn.executemany("INSERT INTO reading_activity(session_id, day, seconds) VALUES (?, ?, ?) "
                             "ON CONFLICT(session_id, day) DO UPDATE SET seconds = seconds + excluded.seconds",
                             ((session, day, value) for day, value in segments))
            if page is not None:
                conn.execute("INSERT OR IGNORE INTO session_pages VALUES (?, ?, ?)", (session, page, stamp))

    def goals(self) -> list[dict]:
        with self.db._connect() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM reading_goals ORDER BY period, metric")]

    def set_goal(self, period: str, metric: str, target: int, enabled: bool) -> None:
        if period not in ("daily", "weekly") or metric not in ("minutes", "pages") or target < 1:
            raise ValueError("Choose a valid goal and a positive target.")
        with self.db._connect() as conn:
            conn.execute("INSERT INTO reading_goals(period, metric, target, enabled) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(period, metric) DO UPDATE SET target = excluded.target, enabled = excluded.enabled",
                         (period, metric, target, int(enabled)))

    def set_completed(self, reference_id: int, completed: bool) -> None:
        with self.db._connect() as conn:
            if completed:
                conn.execute("INSERT OR IGNORE INTO reading_completions VALUES (?, ?)",
                             (reference_id, local_now().isoformat()))
            else:
                conn.execute("DELETE FROM reading_completions WHERE reference_id = ?", (reference_id,))

    def remember_page_count(self, reference_id: int, count: int) -> None:
        with self.db._connect() as conn:
            conn.execute("INSERT INTO reference_page_counts VALUES (?, ?) ON CONFLICT(reference_id) "
                         "DO UPDATE SET total_pages = excluded.total_pages", (reference_id, count))

    def report(self, days: int | None, today: date | None = None) -> dict:
        today = today or local_now().date()
        first = today - timedelta(days=days - 1) if days else None
        with self.db._connect() as conn:
            earliest = conn.execute("SELECT MIN(substr(started_at, 1, 10)) FROM reading_sessions").fetchone()[0]
            if first is None:
                first = date.fromisoformat(earliest) if earliest else today
                first = min(first, today)
            start, end = first.isoformat(), today.isoformat()
            activity = {r["day"]: {"seconds": r["seconds"], "pages": 0} for r in conn.execute(
                "SELECT day, SUM(seconds) AS seconds FROM reading_activity WHERE day BETWEEN ? AND ? GROUP BY day",
                (start, end))}
            for row in conn.execute("SELECT substr(visited_at, 1, 10) AS day, COUNT(*) AS pages FROM session_pages "
                                    "WHERE substr(visited_at, 1, 10) BETWEEN ? AND ? GROUP BY day", (start, end)):
                activity.setdefault(row["day"], {"seconds": 0, "pages": 0})["pages"] = row["pages"]
            sessions = conn.execute("SELECT COUNT(*) FROM reading_sessions WHERE substr(started_at, 1, 10) BETWEEN ? AND ?",
                                    (start, end)).fetchone()[0]
            refs = [dict(row) for row in conn.execute(
                """SELECT r.id, r.title, c.name AS subject, p.last_page, pc.total_pages,
                   CASE WHEN done.reference_id IS NULL THEN 0 ELSE 1 END AS completed,
                   MIN(s.started_at) AS first_read, MAX(s.last_activity_at) AS last_read,
                   COUNT(DISTINCT CASE WHEN substr(s.started_at,1,10) BETWEEN ? AND ? THEN s.id END) AS sessions,
                   COALESCE((SELECT SUM(a.seconds) FROM reading_activity a JOIN reading_sessions x ON x.id=a.session_id
                     WHERE x.reference_id=r.id AND a.day BETWEEN ? AND ?), 0) AS seconds,
                   (SELECT COUNT(*) FROM session_pages sp JOIN reading_sessions x ON x.id=sp.session_id
                     WHERE x.reference_id=r.id AND substr(sp.visited_at,1,10) BETWEEN ? AND ?) AS pages,
                   (SELECT COUNT(DISTINCT sp.page_number) FROM session_pages sp JOIN reading_sessions x ON x.id=sp.session_id
                     WHERE x.reference_id=r.id) AS unique_pages
                   FROM library_references r JOIN categories c ON c.id=r.category_id
                   LEFT JOIN reading_progress p ON p.reference_id=r.id
                   LEFT JOIN reference_page_counts pc ON pc.reference_id=r.id
                   LEFT JOIN reading_completions done ON done.reference_id=r.id
                   LEFT JOIN reading_sessions s ON s.reference_id=r.id
                   GROUP BY r.id ORDER BY seconds DESC, r.title""", (start, end, start, end, start, end))]
            completed = conn.execute("SELECT COUNT(*) FROM reading_completions").fetchone()[0]
            active = conn.execute("SELECT COUNT(DISTINCT s.reference_id) FROM reading_sessions s "
                                  "LEFT JOIN reading_completions c ON c.reference_id=s.reference_id "
                                  "WHERE c.reference_id IS NULL").fetchone()[0]
            all_days = {r[0] for r in conn.execute("SELECT DISTINCT day FROM reading_activity WHERE seconds > 0")}
        streak_day = today if today.isoformat() in all_days else today - timedelta(days=1)
        streak = 0
        while streak_day.isoformat() in all_days:
            streak += 1
            streak_day -= timedelta(days=1)
        subjects: dict[str, dict] = {}
        for ref in refs:
            subject = subjects.setdefault(ref["subject"], {"seconds": 0, "pages": 0})
            subject["seconds"] += ref["seconds"]
            subject["pages"] += ref["pages"]
        seconds = sum(v["seconds"] for v in activity.values())
        pages = sum(v["pages"] for v in activity.values())
        span = max(1, (today - first).days + 1)
        return {"start": first, "today": today, "tracking_since": earliest, "activity": activity,
                "seconds": seconds, "pages": pages, "sessions": sessions, "completed": completed,
                "reading": active, "streak": streak, "daily_seconds": seconds / span,
                "daily_pages": pages / span, "references": refs, "subjects": subjects}

    def goal_progress(self, today: date | None = None) -> list[dict]:
        today = today or local_now().date()
        with self.db._connect() as conn:
            values = {(r["day"]): (r["seconds"], r["pages"]) for r in conn.execute(
                """SELECT day, SUM(seconds) AS seconds, SUM(pages) AS pages FROM (
                   SELECT day, seconds, 0 AS pages FROM reading_activity
                   UNION ALL SELECT substr(visited_at,1,10), 0, 1 FROM session_pages
                   ) WHERE day BETWEEN ? AND ? GROUP BY day""",
                ((today - timedelta(days=today.weekday())).isoformat(), today.isoformat()))}
        week_start = (today - timedelta(days=today.weekday())).isoformat()
        output = []
        for goal in self.goals():
            days = [today.isoformat()] if goal["period"] == "daily" else [d for d in values if d >= week_start]
            index = 0 if goal["metric"] == "minutes" else 1
            value = sum(values.get(d, (0, 0))[index] for d in days)
            output.append({**goal, "current": value / 60 if index == 0 else value})
        return output


def day_segments(start: datetime, seconds: float) -> list[tuple[str, float]]:
    segments = []
    cursor = start
    remaining = seconds
    while remaining > 0.000001:
        midnight = datetime.combine(cursor.date() + timedelta(days=1), time.min, tzinfo=cursor.tzinfo)
        duration = min(remaining, (midnight - cursor).total_seconds())
        if duration <= 0:
            break
        segments.append((cursor.date().isoformat(), duration))
        cursor += timedelta(seconds=duration)
        remaining -= duration
    return segments


class ReadingTracker:
    """Checkpoint only foreground interaction windows using a monotonic clock."""

    def __init__(self, store: AnalyticsStore, idle_seconds: int = 120,
                 monotonic: Callable = monotonic_time.monotonic, now: Callable = local_now) -> None:
        self.store, self.idle_seconds = store, idle_seconds
        self.monotonic, self.now = monotonic, now
        self.session = self.reference = None
        self.anchor = self.last_input = 0.0
        self.wall = None
        self.seen: set[int] = set()
        self.store.finalize_interrupted()

    def interact(self, reference: int, page: int) -> None:
        moment = self.monotonic()
        if self.session is not None and (moment - self.last_input >= self.idle_seconds or moment - self.anchor > 20):
            self.advance()
        if self.session is not None and self.reference != reference:
            self.pause()
        if self.session is None:
            self.wall = self.now()
            self.anchor = self.last_input = moment
            self.reference = reference
            self.session = self.store.start(reference, page, self.wall)
            self.seen = {page}
        else:
            self.last_input = moment
            if page not in self.seen:
                self.advance()
                if self.session is not None:
                    self.store.checkpoint(self.session, self.wall, [], page)
                    self.seen.add(page)

    def advance(self) -> None:
        if self.session is None:
            return
        moment = self.monotonic()
        gap = moment - self.anchor
        # A long gap can mean suspension or a stalled application. Discard it.
        if gap < 0 or gap > 20:
            self.store.checkpoint(self.session, self.wall, [], finished=True)
            self.session = self.reference = None
            return
        duration = max(0.0, min(moment, self.last_input + self.idle_seconds) - self.anchor)
        if duration:
            end = self.wall + timedelta(seconds=duration)
            self.store.checkpoint(self.session, end, day_segments(self.wall, duration))
            self.wall = end
            self.anchor += duration
        if moment >= self.last_input + self.idle_seconds:
            self.store.checkpoint(self.session, self.wall, [], finished=True)
            self.session = self.reference = None

    def pause(self) -> None:
        self.advance()
        if self.session is not None:
            self.store.checkpoint(self.session, self.wall, [], finished=True)
            self.session = self.reference = None
