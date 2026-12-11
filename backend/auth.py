import hashlib
import hmac
import secrets
from time import time

SESSION_COOKIE = "gp_staff_session"
SESSION_SECONDS = 8 * 60 * 60
AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS staff (
    id TEXT PRIMARY KEY,
    password_salt BLOB NOT NULL,
    password_hash BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS staff_sessions (
    token_hash BLOB PRIMARY KEY,
    staff_id TEXT NOT NULL REFERENCES staff(id),
    expires_at INTEGER NOT NULL
);
"""


def password_hash(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=2, maxmem=64 * 1024**2)


def session_hash(token):
    return hashlib.sha256(token.encode("utf-8")).digest()


class StaffAuth:
    def __init__(self, store, username, password):
        self.store = store
        self.dummy_salt = secrets.token_bytes(16)
        if bool(username) != bool(password):
            raise ValueError("Set both STAFF_USERNAME and STAFF_PASSWORD")
        if username and (len(username) > 80 or not 12 <= len(password) <= 256):
            raise ValueError("Staff username must be at most 80 characters and password 12–256 characters")
        with store.connect() as db:
            db.executescript(AUTH_SCHEMA)
            if username:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT * FROM staff WHERE id = ?", (username,)).fetchone()
                if row is None or not hmac.compare_digest(
                    password_hash(password, row["password_salt"]), row["password_hash"]
                ):
                    salt = secrets.token_bytes(16)
                    db.execute(
                        """INSERT INTO staff VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE
                           SET password_salt = excluded.password_salt, password_hash = excluded.password_hash""",
                        (username, salt, password_hash(password, salt)),
                    )
                    db.execute("DELETE FROM staff_sessions WHERE staff_id = ?", (username,))

    def login(self, username, password):
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM staff WHERE id = ?", (username,)).fetchone()
            salt = row["password_salt"] if row else self.dummy_salt
            candidate = password_hash(password, salt)
            if row is None or not hmac.compare_digest(candidate, row["password_hash"]):
                return None
            now = int(time())
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM staff_sessions WHERE expires_at <= ?", (now,))
            db.execute(
                "INSERT INTO staff_sessions VALUES (?, ?, ?)",
                (session_hash(token), username, now + SESSION_SECONDS),
            )
            return token

    def staff_id(self, token):
        if not token or len(token) != 43:
            return None
        with self.store.connect() as db:
            row = db.execute(
                "SELECT staff_id FROM staff_sessions WHERE token_hash = ? AND expires_at > ?",
                (session_hash(token), int(time())),
            ).fetchone()
            return row["staff_id"] if row else None

    def logout(self, token):
        with self.store.connect() as db:
            db.execute("DELETE FROM staff_sessions WHERE token_hash = ?", (session_hash(token),))
