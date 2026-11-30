"""Operational inbox and conversation history, independent of the proof journal."""
import json
from pathlib import Path
import sqlite3
import time
import uuid

from .intake import TIME_LIMIT, managed_request, statement_text


class Sessions:
    def __init__(self, home: Path):
        self.db = sqlite3.connect(home / "workbench.sqlite3", timeout=10)
        self.db.row_factory = sqlite3.Row
        self.home = home
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    number INTEGER PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
                    statement TEXT NOT NULL, request TEXT NOT NULL, deadline REAL NOT NULL,
                    phase TEXT NOT NULL DEFAULT 'queued', next_check REAL NOT NULL DEFAULT 0,
                    diagnostic TEXT, report TEXT, receipt TEXT, acknowledged INTEGER DEFAULT 0
                )
            """)

            self.db.execute("""
                CREATE INDEX IF NOT EXISTS pending_conversations ON conversations(next_check,number)
                WHERE acknowledged=0 AND phase NOT IN ('expired','needs-attention')
            """)

            columns = {r["name"] for r in self.db.execute("PRAGMA table_info(conversations)")}
            if "profile" not in columns:
                self.db.execute("ALTER TABLE conversations ADD COLUMN profile TEXT")
            self.db.execute("""CREATE TABLE IF NOT EXISTS evidence_links (
                number INTEGER NOT NULL, directory TEXT NOT NULL, inventory TEXT NOT NULL,
                PRIMARY KEY(number,directory))""")

    def links(self, number):
        return self.db.execute("SELECT directory,inventory FROM evidence_links WHERE number=? ORDER BY rowid", (number,))

    def link(self, number, directory, inventory, *, replace=False):
        self.get(number)
        with self.db:
            on_conflict = "DO UPDATE SET inventory=excluded.inventory" if replace else "DO NOTHING"
            self.db.execute(f"INSERT INTO evidence_links VALUES (?,?,?) ON CONFLICT(number,directory) {on_conflict}",
                            (number, str(directory), json.dumps(inventory)))

    def close(self):
        self.db.close()

    def submit(self, text, *, request_id=None, profile=None):
        text = statement_text(text)
        request_id = request_id or uuid.uuid4().hex
        from .omega_channel import resolve_profile
        profile = profile if profile is not None else resolve_profile("reference")
        deadline = time.time() + TIME_LIMIT
        with self.db:
            self.db.execute("""
                INSERT INTO conversations(request_id,statement,request,deadline,profile) VALUES (?,?,?,?,?)
                ON CONFLICT(request_id) DO NOTHING
            """, (request_id, text, json.dumps(managed_request(text, deadline, workspace=profile["mode"])), deadline, json.dumps(profile)))
            row = self.db.execute("SELECT * FROM conversations WHERE request_id=?", (request_id,)).fetchone()
            if row["statement"] != text:
                raise ValueError("This submission identity already belongs to another theorem.")
        return row

    def get(self, number=None):
        if number is None:
            return self.db.execute("SELECT * FROM conversations ORDER BY number DESC LIMIT 1").fetchone()
        row = self.db.execute("SELECT * FROM conversations WHERE number=?", (number,)).fetchone()
        if row is None:
            raise ValueError(f"There is no saved theorem #{number}.")
        return row

    def history(self):
        return self.db.execute("SELECT number,statement,phase FROM conversations ORDER BY number DESC")

    def due(self):
        return self.db.execute("""
            SELECT * FROM conversations WHERE acknowledged=0
              AND phase NOT IN ('expired','needs-attention','unavailable') AND next_check<=?
            ORDER BY next_check,number LIMIT 1
        """, (time.time(),)).fetchone()

    def advance(self, number, phase, *, delay=0.05, diagnostic=None):
        with self.db:
            self.db.execute("UPDATE conversations SET phase=?,next_check=?,diagnostic=? WHERE number=?",
                            (phase, time.time() + delay, diagnostic, number))

    def expire(self, number):
        with self.db:
            self.db.execute("UPDATE conversations SET phase='expired' WHERE number=? AND phase='queued'",
                            (number,))

    def record(self, number, report, receipt):
        with self.db:
            self.db.execute("UPDATE conversations SET phase='reported',report=?,receipt=?,diagnostic=NULL WHERE number=?",
                            (json.dumps(report, ensure_ascii=False), receipt, number))

    def acknowledged(self, number):
        with self.db:
            self.db.execute("UPDATE conversations SET phase='done',acknowledged=1,diagnostic=NULL WHERE number=?",
                            (number,))
