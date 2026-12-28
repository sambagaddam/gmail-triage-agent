"""SQLite storage. Email bodies are never saved, only the headers and the verdict."""
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .gmail import Email
from .triage import Verdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    subject TEXT NOT NULL,
    received_ms INTEGER NOT NULL,
    importance TEXT NOT NULL,
    action TEXT NOT NULL,
    category TEXT NOT NULL,
    note TEXT NOT NULL,
    due TEXT,
    suspicious INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Store:
    """Opens a connection per call, so any thread may use it."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _write(self, sql: str, args=()) -> int:
        with closing(self._connect()) as db, db:
            return db.execute(sql, args).rowcount

    def _read(self, sql: str, args=()) -> list[dict]:
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute(sql, args)]

    def known_ids(self) -> set[str]:
        return {row["id"] for row in self._read("SELECT id FROM items")}

    def add(self, email: Email, verdict: Verdict) -> None:
        self._write(
            "INSERT OR REPLACE INTO items (id, thread_id, sender, subject, received_ms, importance,"
            " action, category, note, due, suspicious) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                email.id, email.thread_id, email.sender, email.subject, email.received_ms,
                verdict.importance, verdict.action, verdict.category, verdict.note, verdict.due,
                int(verdict.suspicious),
            ),
        )

    def items(self, status: str = "open") -> list[dict]:
        return self._read(
            "SELECT * FROM items WHERE status = ? ORDER BY"
            " CASE importance WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,"
            " due IS NULL, due, received_ms DESC",
            (status,),
        )

    def set_status(self, item_id: str, status: str) -> bool:
        return self._write("UPDATE items SET status = ? WHERE id = ?", (status, item_id)) > 0

    def forget_older_than(self, days: int, except_ids: set[str]) -> None:
        """Items still matched by the Gmail query stay, or they would be judged and billed again."""
        cutoff = int((time.time() - days * 86400) * 1000)
        old = self._read("SELECT id FROM items WHERE received_ms < ?", (cutoff,))
        for row in old:
            if row["id"] not in except_ids:
                self._write("DELETE FROM items WHERE id = ?", (row["id"],))

    def set_meta(self, key: str, value: str) -> None:
        self._write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    def get_meta(self, key: str) -> str | None:
        rows = self._read("SELECT value FROM meta WHERE key = ?", (key,))
        return rows[0]["value"] if rows else None
