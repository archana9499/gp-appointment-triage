import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS slots (
    id TEXT PRIMARY KEY,
    clinician TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    message TEXT NOT NULL,
    details TEXT NOT NULL,
    urgency TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT NOT NULL,
    slot_id TEXT REFERENCES slots(id)
);
CREATE TABLE IF NOT EXISTS bookings (
    request_id INTEGER PRIMARY KEY REFERENCES requests(id),
    slot_id TEXT NOT NULL UNIQUE REFERENCES slots(id),
    booked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class DecisionError(Exception):
    pass


class Store:
    def __init__(self, path, slots):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.executemany(
                "INSERT OR IGNORE INTO slots VALUES (:id, :clinician, :starts_at, :label)",
                slots,
            )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def check_availability(self, clinician):
        with self.connect() as db:
            rows = db.execute(
                """SELECT s.* FROM slots s
                   WHERE s.clinician = ? AND NOT EXISTS (
                       SELECT 1 FROM bookings b WHERE b.slot_id = s.id
                   ) ORDER BY s.starts_at, s.id""",
                (clinician,),
            )
            return [dict(row) for row in rows]

    def record(self, message, details, urgency, status, note, slot_id=None):
        with self.connect() as db:
            cursor = db.execute(
                """INSERT INTO requests (message, details, urgency, status, note, slot_id)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (message, json.dumps(details), urgency, status, note, slot_id),
            )
            return self._get(db, cursor.lastrowid)

    def list_requests(self):
        with self.connect() as db:
            rows = db.execute(
                """SELECT r.*, s.label AS slot_label FROM requests r
                   LEFT JOIN slots s ON s.id = r.slot_id
                   ORDER BY CASE r.urgency WHEN 'emergency' THEN 0 WHEN 'urgent' THEN 1
                   WHEN 'unknown' THEN 2 ELSE 3 END, r.id DESC"""
            )
            return [self._serialize(row) for row in rows]

    def decide(self, request_id, decision):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            item = self._get(db, request_id)
            if item is None:
                raise KeyError(request_id)
            if decision == "confirm":
                if item["status"] == "confirmed":
                    return item
                if item["status"] != "pending" or not item["slot_id"] or item["urgency"] == "emergency":
                    raise DecisionError("This request cannot be confirmed.")
                cursor = db.execute(
                    """INSERT INTO bookings (request_id, slot_id) VALUES (?, ?)
                       ON CONFLICT(slot_id) DO NOTHING""",
                    (request_id, item["slot_id"]),
                )
                if cursor.rowcount == 0:
                    status, note = "needs_review", "That slot has been booked. Review this request manually."
                else:
                    status, note = "confirmed", "Appointment booked."
            else:
                if item["status"] not in {"pending", "needs_review"}:
                    raise DecisionError("This request cannot be rejected.")
                status, note = "rejected", "Request rejected by staff."
            db.execute("UPDATE requests SET status = ?, note = ? WHERE id = ?", (status, note, request_id))
            return self._get(db, request_id)

    @staticmethod
    def _serialize(row):
        item = dict(row)
        item["details"] = json.loads(item["details"])
        return item

    def _get(self, db, request_id):
        row = db.execute(
            """SELECT r.*, s.label AS slot_label FROM requests r
               LEFT JOIN slots s ON s.id = r.slot_id WHERE r.id = ?""",
            (request_id,),
        ).fetchone()
        return self._serialize(row) if row else None

