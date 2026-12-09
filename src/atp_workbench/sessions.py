"""Operational inbox and conversation history, independent of the proof journal."""
import json
from pathlib import Path
import sqlite3
import time
import uuid

from .intake import TIME_LIMIT, managed_request, statement_text


def aborted_report(report):
    return report.get("execution_settled") is True and (
        report.get("reason") == "USER_ABORTED" or
        (report.get("operation_states") or {}).get("cycle-1") == "cancelled")


def active_report_cycle(report):
    from persistent_atp_client.models import LIFECYCLES, TERMINAL_LIFECYCLES
    entry = (report.get("operation_execution") or {}).get("cycle-1", {})
    return entry.get("lifecycle") in LIFECYCLES - TERMINAL_LIFECYCLES and bool(entry.get("operation_ref"))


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
            if "abort_requested" not in columns:
                self.db.execute("ALTER TABLE conversations ADD COLUMN abort_requested INTEGER NOT NULL DEFAULT 0")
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
            SELECT * FROM conversations WHERE (acknowledged=0 OR phase='stopping')
              AND phase NOT IN ('expired','needs-attention','unavailable','aborted') AND next_check<=?
            ORDER BY next_check,number LIMIT 1
        """, (time.time(),)).fetchone()

    def advance(self, number, phase, *, delay=0.05, diagnostic=None):
        with self.db:
            self.db.execute("UPDATE conversations SET phase=?,next_check=?,diagnostic=? WHERE number=? AND phase!='aborted'",
                            (phase, time.time() + delay, diagnostic, number))

    def claim_dispatch(self, number):
        with self.db:
            return self.db.execute("""UPDATE conversations SET phase='dispatching'
                WHERE number=? AND phase='queued' AND abort_requested=0""", (number,)).rowcount == 1

    def request_abort(self, number):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.get(number)
            if row is None:
                raise ValueError("No saved theorems.")
            if row["report"]:
                if row["phase"] not in {"aborted", "cycle-finished"} and active_report_cycle(json.loads(row["report"])):
                    self.db.execute("UPDATE conversations SET abort_requested=1, phase='stopping', next_check=0 WHERE number=?",
                                    (row["number"],))
            elif row["phase"] not in {"expired", "unavailable", "aborted"}:
                self.db.execute("""UPDATE conversations SET abort_requested=1, next_check=0, phase=CASE phase
                    WHEN 'queued' THEN 'aborted' WHEN 'needs-attention' THEN 'dispatching' ELSE phase END
                    WHERE number=?""", (row["number"],))
            return self.get(row["number"])

    def expire(self, number):
        with self.db:
            self.db.execute("UPDATE conversations SET phase='expired' WHERE number=? AND phase='queued'",
                            (number,))

    def record(self, number, report, receipt):
        with self.db:
            phase = "stopping" if active_report_cycle(report) else "reported"
            self.db.execute("""UPDATE conversations SET phase=CASE WHEN abort_requested THEN ? ELSE 'reported' END,
                            report=?,receipt=?,diagnostic=NULL WHERE number=?""",
                            (phase, json.dumps(report, ensure_ascii=False), receipt, number))

    def acknowledged(self, number):
        with self.db:
            row = self.get(number)
            cancelled = row["abort_requested"] and aborted_report(json.loads(row["report"]))
            self.db.execute("""UPDATE conversations SET phase=CASE WHEN phase='stopping' THEN phase ELSE ? END,
                            acknowledged=1,diagnostic=NULL WHERE number=?""",
                            ("aborted" if cancelled else "done", number))
