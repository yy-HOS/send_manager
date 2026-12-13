"""Local journal of Sender create requests whose outcomes are not known."""

import sqlite3
from contextlib import closing


class PendingRequests:
    def __init__(self, path):
        self.path = path
        self.entries = {}
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS pending (
                        request_id TEXT PRIMARY KEY,
                        location TEXT NOT NULL UNIQUE
                    )
                """)
                self.entries.update(db.execute("SELECT request_id, location FROM pending"))

    def add(self, request_id, location):
        if self.path is not None:
            with closing(sqlite3.connect(self.path, timeout=0.5)) as db, db:
                db.execute("INSERT INTO pending VALUES (?, ?)", (request_id, location))
        self.entries[request_id] = location

    def remove(self, request_id):
        if self.path is not None:
            with closing(sqlite3.connect(self.path, timeout=0.5)) as db, db:
                db.execute("DELETE FROM pending WHERE request_id=?", (request_id,))
        self.entries.pop(request_id, None)
