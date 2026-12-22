"""SQLite history of check results."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from .checks import CheckResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    up INTEGER NOT NULL,
    latency_ms REAL,
    detail TEXT,
    checked_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_checks_name_time ON checks(name, checked_at);
"""


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)

    def add(self, r: CheckResult) -> None:
        self.db.execute("INSERT INTO checks(name, up, latency_ms, detail, checked_at) VALUES (?,?,?,?,?)",
                        (r.name, int(r.up), r.latency_ms, r.detail, r.checked_at))
        self.db.commit()

    def last_state(self, name: str) -> bool | None:
        row = self.db.execute("SELECT up FROM checks WHERE name=? ORDER BY checked_at DESC, id DESC LIMIT 1",
                              (name,)).fetchone()
        return None if row is None else bool(row[0])

    def failed_since(self, name: str, times: int) -> float | None:
        """Time of the first failure if the last checks all failed and there are at least that many."""
        rows = self.db.execute("SELECT up, checked_at FROM checks WHERE name=? ORDER BY checked_at DESC, id DESC LIMIT ?",
                               (name, times)).fetchall()
        return rows[-1][1] if len(rows) == times and not any(up for up, _ in rows) else None

    def open_incident(self, name: str) -> float | None:
        row = self.db.execute("SELECT started_at FROM incidents WHERE name=? AND ended_at IS NULL", (name,)).fetchone()
        return row[0] if row else None

    def start_incident(self, name: str, at: float, detail: str) -> None:
        self.db.execute("INSERT INTO incidents(name, started_at, detail) VALUES (?,?,?)", (name, at, detail))
        self.db.commit()

    def end_incident(self, name: str, at: float) -> None:
        self.db.execute("UPDATE incidents SET ended_at=? WHERE name=? AND ended_at IS NULL", (at, name))
        self.db.commit()

    def incidents(self, names: list[str], limit: int = 10) -> list[tuple[str, float, float | None, str]]:
        marks = ",".join("?" * len(names))
        return self.db.execute(f"SELECT name, started_at, ended_at, detail FROM incidents WHERE name IN ({marks})"
                               " ORDER BY started_at DESC LIMIT ?", (*names, limit)).fetchall()

    def uptime(self, name: str, since_seconds: float, now: float | None = None) -> float | None:
        now = now or time.time()
        row = self.db.execute("SELECT AVG(up), COUNT(*) FROM checks WHERE name=? AND checked_at>=?",
                              (name, now - since_seconds)).fetchone()
        return None if not row[1] else round(row[0] * 100, 2)

    def recent(self, name: str, limit: int = 60) -> list[tuple[int, float, str, float]]:
        rows = self.db.execute(
            "SELECT up, latency_ms, detail, checked_at FROM checks WHERE name=? ORDER BY checked_at DESC, id DESC LIMIT ?",
            (name, limit)).fetchall()
        return list(reversed(rows))

    def prune(self, keep_days: int = 90) -> int:
        cur = self.db.execute("DELETE FROM checks WHERE checked_at < ?", (time.time() - keep_days * 86400,))
        self.db.execute("DELETE FROM incidents WHERE ended_at < ?", (time.time() - 365 * 86400,))
        self.db.commit()
        return cur.rowcount
