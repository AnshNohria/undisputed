"""SQLite storage: cases, a log of every action, and seller corrections."""
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager

from .models import Case, Invoice, Status

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, status TEXT NOT NULL, link_id TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invoices (id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proofs (case_id TEXT PRIMARY KEY, type TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, case_id TEXT, at REAL NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS corrections (id INTEGER PRIMARY KEY, case_id TEXT, at REAL NOT NULL, message TEXT, ai TEXT, seller TEXT);
CREATE TABLE IF NOT EXISTS webhooks (event_id TEXT PRIMARY KEY, at REAL NOT NULL);
"""


class Store:
    def __init__(self, path: str):
        self._path = path
        with self.transaction() as db:
            for statement in SCHEMA.strip().split(";\n"):
                db.execute(statement)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """One writer at a time, so two clicks can't both act on a case."""
        db = sqlite3.connect(self._path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    @staticmethod
    def get(db: sqlite3.Connection, case_id: str) -> Case | None:
        row = db.execute("SELECT body FROM cases WHERE id = ?", (case_id,)).fetchone()
        return Case.model_validate_json(row["body"]) if row else None

    @staticmethod
    def find_by_link(db: sqlite3.Connection, link_id: str) -> Case | None:
        row = db.execute("SELECT body FROM cases WHERE link_id = ? AND link_id != ''", (link_id,)).fetchone()
        return Case.model_validate_json(row["body"]) if row else None

    @staticmethod
    def all(db: sqlite3.Connection) -> list[Case]:
        return [Case.model_validate_json(r["body"]) for r in db.execute("SELECT body FROM cases ORDER BY rowid")]

    @staticmethod
    def invoices(db: sqlite3.Connection) -> list[Invoice]:
        return [Invoice.model_validate_json(r["body"]) for r in db.execute("SELECT body FROM invoices ORDER BY rowid")]

    @staticmethod
    def save_invoice(db: sqlite3.Connection, invoice: Invoice) -> None:
        db.execute("INSERT INTO invoices VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET body = excluded.body",
                   (invoice.id, invoice.model_dump_json()))

    @staticmethod
    def save(db: sqlite3.Connection, case: Case, action: str, **detail) -> None:
        db.execute("INSERT INTO cases VALUES (?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                   "status = excluded.status, link_id = excluded.link_id, body = excluded.body",
                   (case.id, Status(case.status), case.link_id, case.model_dump_json()))
        db.execute("INSERT INTO events (case_id, at, action, detail) VALUES (?, ?, ?, ?)",
                   (case.id, time.time(), action, json.dumps(detail, ensure_ascii=False)))

    @staticmethod
    def save_proof(db: sqlite3.Connection, case_id: str, kind: str, data: bytes) -> None:
        db.execute("INSERT OR REPLACE INTO proofs VALUES (?, ?, ?)", (case_id, kind, data))

    @staticmethod
    def proof(db: sqlite3.Connection, case_id: str) -> tuple[str, bytes] | None:
        row = db.execute("SELECT type, data FROM proofs WHERE case_id = ?", (case_id,)).fetchone()
        return (row["type"], row["data"]) if row else None

    @staticmethod
    def events(db: sqlite3.Connection, case_id: str) -> list[dict]:
        rows = db.execute("SELECT at, action, detail FROM events WHERE case_id = ? ORDER BY id", (case_id,))
        return [{"at": r["at"], "action": r["action"], "detail": json.loads(r["detail"])} for r in rows]

    @staticmethod
    def add_correction(db: sqlite3.Connection, case: Case, before: str) -> None:
        db.execute("INSERT INTO corrections (case_id, at, message, ai, seller) VALUES (?, ?, ?, ?, ?)",
                   (case.id, time.time(), case.message, before, case.reading.model_dump_json()))

    @staticmethod
    def first_time(db: sqlite3.Connection, event_id: str) -> bool:
        """False if this webhook was already handled. Razorpay can send one twice."""
        return db.execute("INSERT OR IGNORE INTO webhooks VALUES (?, ?)", (event_id, time.time())).rowcount == 1

    @staticmethod
    def clear(db: sqlite3.Connection) -> None:
        for table in ("cases", "invoices", "proofs", "events", "corrections", "webhooks"):
            db.execute(f"DELETE FROM {table}")
