import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from .preferences import relative_preference

REVIEW_NOTE = "AI triage is unavailable or returned invalid data. Review the original message manually."
REQUIRED_DETAILS = {"name": "name", "date_of_birth": "date of birth", "phone": "phone number", "reason": "reason"}


def missing_fields(details):
    return [
        field for field in REQUIRED_DETAILS
        if not isinstance(details.get(field), str) or not details[field].strip()
    ]


def missing_details(details):
    return [REQUIRED_DETAILS[field] for field in missing_fields(details)]


def clarification_for(details):
    fields = missing_fields(details)
    if not fields:
        return None
    labels = [REQUIRED_DETAILS[field] for field in fields]
    requested = " and ".join((", ".join(labels[:-1]), labels[-1])) if len(labels) > 1 else labels[0]
    return {
        "fields": [{"name": field, "label": REQUIRED_DETAILS[field]} for field in fields],
        "message": f"Hello, thank you for your appointment request. Please reply with your {requested} "
                   "so we can review your request. Thank you.",
    }


def is_emergency(item):
    return (
        item["status"] == "escalated" or item["urgency"] == "emergency"
        or item["details"].get("urgency") == "Emergency"
    )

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
CREATE TABLE IF NOT EXISTS decision_audit (
    request_id INTEGER NOT NULL REFERENCES requests(id),
    staff_id TEXT NOT NULL REFERENCES staff(id),
    action TEXT NOT NULL CHECK (action IN ('confirm', 'reject')),
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (request_id, action)
);
"""


class DecisionError(Exception):
    pass


class Store:
    def __init__(self, path, slots):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.retry_lock = Lock()
        self.retries_in_progress = set()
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
            db.execute("BEGIN IMMEDIATE")
            slot_id, note = self._available_suggestion(db, slot_id, note)
            cursor = db.execute(
                """INSERT INTO requests (message, details, urgency, status, note, slot_id)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (message, json.dumps(details), urgency, status, note, slot_id),
            )
            return self._get(db, cursor.lastrowid)

    @staticmethod
    def _available_suggestion(db, slot_id, note):
        if slot_id and db.execute("SELECT 1 FROM bookings WHERE slot_id = ?", (slot_id,)).fetchone():
            return None, "The suggested slot has just been booked. Review this request manually."
        return slot_id, note

    def update_triage(self, request_id, assess):
        with self.retry_lock:
            if request_id in self.retries_in_progress:
                raise DecisionError("AI triage is already running for this request.")
            self.retries_in_progress.add(request_id)
        try:
            with self.connect() as db:
                item = self._get(db, request_id)
                if item is None:
                    raise KeyError(request_id)
                if is_emergency(item):
                    raise DecisionError("Emergency requests must be escalated immediately.")
            details, urgency, status, note, slot_id = assess(item)
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                current = self._get(db, request_id)
                if current is None or any(current[field] != item[field] for field in ("status", "urgency", "details")):
                    raise DecisionError("This request changed while AI triage was running.")
                slot_id, note = self._available_suggestion(db, slot_id, note)
                db.execute(
                    """UPDATE requests SET details = ?, urgency = ?, status = ?, note = ?, slot_id = ?
                       WHERE id = ?""",
                    (json.dumps(details), urgency, status, note, slot_id, request_id),
                )
                return self._get(db, request_id)
        finally:
            with self.retry_lock:
                self.retries_in_progress.remove(request_id)

    def list_requests(self):
        with self.connect() as db:
            rows = db.execute(
                """SELECT r.*, s.label AS slot_label FROM requests r
                   LEFT JOIN slots s ON s.id = r.slot_id
                   ORDER BY CASE r.urgency WHEN 'emergency' THEN 0 WHEN 'soon' THEN 1
                   WHEN 'unknown' THEN 2 ELSE 3 END, r.id DESC"""
            )
            audit = {}
            for event in db.execute("SELECT * FROM decision_audit ORDER BY occurred_at"):
                audit.setdefault(event["request_id"], []).append(dict(event))
            return [self._serialize(row, audit.get(row["id"], [])) for row in rows]

    def decide(self, request_id, decision, staff_id):
        with self.retry_lock, self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            item = self._get(db, request_id)
            if item is None:
                raise KeyError(request_id)
            if is_emergency(item):
                raise DecisionError("Emergency requests must be escalated and cannot be booked.")
            if request_id in self.retries_in_progress:
                raise DecisionError("AI triage is running for this request. Try again when it finishes.")
            if decision == "confirm":
                if item["status"] == "booked":
                    return item
                if item["status"] != "pending" or not item["slot_id"]:
                    raise DecisionError("This request cannot be confirmed.")
                if not item["can_confirm"]:
                    raise DecisionError("Complete the mandatory patient details before confirming.")
                cursor = db.execute(
                    """INSERT INTO bookings (request_id, slot_id) VALUES (?, ?)
                       ON CONFLICT(slot_id) DO NOTHING""",
                    (request_id, item["slot_id"]),
                )
                if cursor.rowcount == 0:
                    status, note = "pending", "That slot has been booked. Review this request manually."
                else:
                    status, note = "booked", "Appointment booked."
                    db.execute(
                        """UPDATE requests SET slot_id = NULL,
                           note = 'The suggested slot has been booked. Review this request manually.'
                           WHERE slot_id = ? AND status = 'pending' AND id <> ?""",
                        (item["slot_id"], request_id),
                    )
            else:
                if item["status"] not in {"pending"}:
                    raise DecisionError("This request cannot be rejected.")
                status, note = "rejected", "Request rejected by staff."
            db.execute(
                "UPDATE requests SET status = ?, note = ?, slot_id = ? WHERE id = ?",
                (status, note, item["slot_id"] if status == "booked" else None, request_id),
            )
            if status in {"booked", "rejected"}:
                db.execute(
                    "INSERT INTO decision_audit (request_id, staff_id, action) VALUES (?, ?, ?)",
                    (request_id, staff_id, decision),
                )
            return self._get(db, request_id)

    @staticmethod
    def _serialize(row, audit):
        item = dict(row)
        item["audit"] = audit
        item["details"] = json.loads(item["details"])
        details = item["details"]
        if "reference_date" not in details and (original := relative_preference(item["message"])):
            details.update(preference_text=original, preferred_day=None, preferred_date=None)
        emergency = is_emergency(item)
        item["can_confirm"] = bool(
            not emergency and item["status"] == "pending" and item["slot_id"]
            and item["urgency"] in {"soon", "routine"} and not missing_details(details)
        )
        item["can_retry"] = (
            not emergency and item["status"] == "pending" and item["urgency"] == "unknown"
            and not item["slot_id"] and item["note"] == REVIEW_NOTE
        )
        item["clarification"] = (
            clarification_for(details) if not emergency and item["status"] == "pending" and not item["can_retry"]
            else None
        )
        return item

    def _get(self, db, request_id):
        row = db.execute(
            """SELECT r.*, s.label AS slot_label FROM requests r
               LEFT JOIN slots s ON s.id = r.slot_id WHERE r.id = ?""",
            (request_id,),
        ).fetchone()
        if row is None:
            return None
        audit = db.execute(
            "SELECT * FROM decision_audit WHERE request_id = ? ORDER BY occurred_at", (request_id,)
        )
        return self._serialize(row, [dict(event) for event in audit])


