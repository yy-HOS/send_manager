"""Receiver-side SQLite storage for Clinic Call."""

import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from threading import Lock
from uuid import uuid4

LOCATIONS = ("CARM_1", "CARM_2", "ULTRASOUND", "CONSULTATION")
PUBLIC_FIELDS = (
    "call_id, location, status, created_at, acknowledged_at, "
    "cancelled_at, last_reminded_at, revision"
)
DATABASE_LOCK = Lock()


class CallError(Exception):
    def __init__(self, status, code, call=None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.call = call


def timestamp():
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


class CallStore:
    def __init__(self, path):
        self.path = path
        with self.connection() as db:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise sqlite3.OperationalError("WAL mode unavailable")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS calls (
                    call_id TEXT PRIMARY KEY,
                    location TEXT NOT NULL CHECK(location IN
                        ('CARM_1','CARM_2','ULTRASOUND','CONSULTATION')),
                    sender_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    acknowledged_at TEXT,
                    cancelled_at TEXT,
                    last_reminded_at TEXT,
                    revision INTEGER NOT NULL DEFAULT 1,
                    CHECK((status='pending' AND acknowledged_at IS NULL AND cancelled_at IS NULL)
                       OR (status='acknowledged' AND acknowledged_at IS NOT NULL AND cancelled_at IS NULL)
                       OR (status='cancelled' AND acknowledged_at IS NULL AND cancelled_at IS NOT NULL))
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_pending_per_location
                    ON calls(location) WHERE status='pending';
                CREATE TABLE IF NOT EXISTS request_map (
                    sender_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    location TEXT NOT NULL,
                    call_id TEXT NOT NULL REFERENCES calls(call_id),
                    PRIMARY KEY(sender_id, request_id)
                );
                CREATE TABLE IF NOT EXISTS operation_map (
                    sender_id TEXT NOT NULL,
                    operation_id TEXT NOT NULL,
                    call_id TEXT NOT NULL REFERENCES calls(call_id),
                    operation TEXT NOT NULL,
                    result_status INTEGER NOT NULL,
                    PRIMARY KEY(sender_id, operation_id)
                );
            """)

    @contextmanager
    def connection(self):
        # Serialize connections within the receiver process on SQLite 3.49.1.
        with DATABASE_LOCK, closing(
            sqlite3.connect(self.path, timeout=2, isolation_level=None)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    @contextmanager
    def write(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    @staticmethod
    def read_call(db, call_id):
        row = db.execute(
            f"SELECT {PUBLIC_FIELDS} FROM calls WHERE call_id=?", (call_id,)
        ).fetchone()
        if row is None:
            raise CallError(404, "call_not_found")
        return dict(row)

    def get(self, call_id):
        with self.connection() as db:
            return self.read_call(db, call_id)

    def calls(self, *, pending=False, limit=50):
        with self.connection() as db:
            if pending:
                rows = db.execute(
                    f"SELECT {PUBLIC_FIELDS} FROM calls WHERE status='pending' ORDER BY rowid"
                )
            else:
                rows = db.execute(
                    f"SELECT {PUBLIC_FIELDS} FROM calls ORDER BY rowid DESC LIMIT ?", (limit,)
                )
            return [dict(row) for row in rows]

    def request(self, sender_id, request_id):
        with self.connection() as db:
            mapping = db.execute(
                "SELECT call_id FROM request_map WHERE sender_id=? AND request_id=?",
                (sender_id, request_id),
            ).fetchone()
            if mapping is None:
                raise CallError(404, "request_not_found")
            return self.read_call(db, mapping["call_id"])

    def create(self, sender_id, request_id, location):
        if location not in LOCATIONS:
            raise CallError(422, "invalid_location")
        with self.write() as db:
            mapping = db.execute(
                "SELECT location, call_id FROM request_map WHERE sender_id=? AND request_id=?",
                (sender_id, request_id),
            ).fetchone()
            if mapping:
                if mapping["location"] != location:
                    raise CallError(409, "request_id_conflict")
                return False, self.read_call(db, mapping["call_id"])

            pending = db.execute(
                "SELECT call_id FROM calls WHERE location=? AND status='pending'", (location,)
            ).fetchone()
            created = pending is None
            if created:
                call_id = str(uuid4())
                db.execute(
                    "INSERT INTO calls(call_id, location, sender_id, created_at) VALUES (?, ?, ?, ?)",
                    (call_id, location, sender_id, timestamp()),
                )
            else:
                call_id = pending["call_id"]
            db.execute(
                "INSERT INTO request_map(sender_id, request_id, location, call_id) VALUES (?, ?, ?, ?)",
                (sender_id, request_id, location, call_id),
            )
            return created, self.read_call(db, call_id)

    def acknowledge(self, call_id):
        with self.write() as db:
            db.execute(
                """UPDATE calls SET status='acknowledged', acknowledged_at=?, revision=revision+1
                   WHERE call_id=? AND status='pending'""",
                (timestamp(), call_id),
            )
            call = self.read_call(db, call_id)
            if call["status"] == "cancelled":
                raise CallError(409, "already_cancelled", call)
            return call

    def cancel(self, sender_id, call_id, operation_id):
        with self.write() as db:
            call = self.read_call(db, call_id)
            owner = db.execute("SELECT sender_id FROM calls WHERE call_id=?", (call_id,)).fetchone()
            if owner["sender_id"] != sender_id:
                raise CallError(403, "not_call_owner")
            operation = db.execute(
                """SELECT call_id, operation, result_status FROM operation_map
                   WHERE sender_id=? AND operation_id=?""",
                (sender_id, operation_id),
            ).fetchone()
            if operation:
                if operation["call_id"] != call_id or operation["operation"] != "cancel":
                    raise CallError(409, "operation_id_conflict")
                result = operation["result_status"]
            else:
                db.execute(
                    """UPDATE calls SET status='cancelled', cancelled_at=?, revision=revision+1
                       WHERE call_id=? AND status='pending'""",
                    (timestamp(), call_id),
                )
                call = self.read_call(db, call_id)
                result = 409 if call["status"] == "acknowledged" else 200
                db.execute(
                    "INSERT INTO operation_map VALUES (?, ?, ?, 'cancel', ?)",
                    (sender_id, operation_id, call_id, result),
                )
        if result == 409:
            raise CallError(409, "already_acknowledged", call)
        return call
