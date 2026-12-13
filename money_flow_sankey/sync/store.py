"""SQLite store for fetched bookings, sync state and run log (lives next to the daemon, never in git)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import date, datetime, timezone
from pathlib import Path

from ..load import Transaction

SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
    source TEXT NOT NULL, ext_id TEXT NOT NULL, account TEXT, account_name TEXT, booking_date TEXT NOT NULL,
    amount REAL NOT NULL, counterparty TEXT, counter_iban TEXT, purpose TEXT, raw TEXT, fetched_at TEXT,
    UNIQUE (source, ext_id));
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT, started TEXT,
    ok INTEGER, error TEXT);
"""


def ext_id_fallback(account: str, t: Transaction) -> str:
    """Stable id for bookings without a bank reference."""
    key = "|".join([account, t.booking_date.isoformat(), f"{t.amount:.2f}", t.counterparty, t.purpose])
    return "h:" + hashlib.sha1(key.encode()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        # one connection shared by the tick loop and the Telegram thread: every write and every
        # read-change-save of a state key holds this lock
        self.lock = threading.RLock()
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    def add_bookings(self, source: str, rows: list[tuple[str, Transaction, dict]]) -> int:
        n = 0
        with self.lock, self.db:
            for ext_id, t, raw in rows:
                cur = self.db.execute(
                    "INSERT OR IGNORE INTO bookings VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (source, ext_id, t.account, t.account_name, t.booking_date.isoformat(), t.amount, t.counterparty,
                     t.counter_iban, t.purpose, json.dumps(raw, ensure_ascii=False, default=str), _now()))
                n += cur.rowcount
        return n

    def transactions(self) -> list[Transaction]:
        with self.lock:
            rows = self.db.execute("SELECT source, account, account_name, booking_date, amount, counterparty, counter_iban, purpose "
                                   "FROM bookings ORDER BY booking_date").fetchall()
        return [Transaction(booking_date=date.fromisoformat(d), amount=b, counterparty=g or "", counter_iban=gi or "",
                            purpose=z or "", account=k or "", account_name=kn or "", source=src)
                for src, k, kn, d, b, g, gi, z in rows]

    def get(self, key: str, default=None):
        with self.lock:
            row = self.db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key: str, value) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, json.dumps(value, default=str)))

    def log_run(self, source: str, ok: bool, error: str = "") -> None:
        with self.lock, self.db:
            self.db.execute("INSERT INTO runs (source, started, ok, error) VALUES (?,?,?,?)",
                            (source, _now(), int(ok), error[:500]))

    def failures_in_a_row(self, source: str) -> int:
        n = 0
        with self.lock:
            rows = self.db.execute("SELECT ok FROM runs WHERE source=? ORDER BY id DESC", (source,)).fetchall()
        for (ok,) in rows:
            if ok:
                break
            n += 1
        return n

    def last_run(self, source: str):
        with self.lock:
            return self.db.execute("SELECT started, ok, error FROM runs WHERE source=? ORDER BY id DESC LIMIT 1",
                                   (source,)).fetchone()
