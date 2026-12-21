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
        self.db.commit()
        return cur.rowcount
