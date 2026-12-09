"""Follow the pinned receiver's durable event streams without opening a writer."""
from contextlib import closing, contextmanager
import json
import sqlite3

from .omega_channel import saved_profile, task_identity
from .render import checked_export, display_text


@contextmanager
def _read_db(path):
    if not path.is_file():
        yield None
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        yield db


def _journal_line(revision, event):
    changes = []
    for op in event["ops"]:
        fields = op.get("fields", {})
        change = op.get("label") or op.get("rel") or op.get("field") or op["op"]
        status = fields.get("status") if isinstance(fields, dict) else None
        if op.get("field") in {"status", "lifecycle", "phase"}:
            status = op.get("value")
        changes.append(f"{change} ({status})" if status else change)
    return display_text(f"Journal r{revision} · {event['actor']} · " + ", ".join(changes))


class ProofEvents:
    def __init__(self, home, row):
        from commit_gate.canon import content_hash
        from omegaclaw.frameworks.tasks import _identity

        self.home = home
        profile = saved_profile(row)
        self.workspace = profile["mode"]
        root = home / "live" / content_hash(profile)[7:] if self.workspace == "live" else home / "engine"
        self.receiver = root / "receiver"
        task = task_identity(row["request_id"])
        self.steps = {_identity(task, step): step for step in ("create", "cycle-1", "research-1", "audit", "export")}
        self.create_id = _identity(task, "create")
        self.sequence = self.revision = 0
        self.proof_id = None

    def read(self, row):
        # These request IDs are the coordinator's original theorem/step identities.
        # Select all of them on every poll, including before admission is observed.
        with _read_db(self.receiver / "receiver-v2.sqlite3") as db:
            if db and db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
                markers = ",".join("?" for _ in self.steps)
                rows = db.execute(f"""SELECT e.sequence, r.request_id, e.event_type, e.observation_version
                    FROM events e JOIN requests r USING(operation_id)
                    WHERE r.principal='trusted-reference' AND r.workspace_id=? AND r.request_id IN ({markers})
                    AND e.sequence>? ORDER BY e.sequence""", (self.workspace, *self.steps, self.sequence))
                for sequence, request, event, version in rows:
                    self.sequence = sequence
                    yield display_text(f"Receiver #{sequence} · {self.steps[request]} · {event} (v{version})")
                if self.proof_id is None:
                    creation = db.execute("""SELECT result FROM requests WHERE principal='trusted-reference'
                        AND workspace_id=? AND request_id=? AND lifecycle='succeeded'""",
                                          (self.workspace, self.create_id)).fetchone()
                    if creation and creation[0]:
                        self.proof_id = json.loads(creation[0]).get("proof_id")

        if self.proof_id:
            with _read_db(self.receiver / "journal.sqlite3") as db:
                if db:
                    for revision, payload in db.execute("""SELECT revision,payload FROM journal
                            WHERE proof_id=? AND revision>? ORDER BY revision""", (self.proof_id, self.revision)):
                        self.revision = revision
                        yield _journal_line(revision, json.loads(payload))

        # A retained export can outlive its receiver directory.
        report = json.loads(row["report"]) if row["report"] else {}
        if report.get("export") and (report.get("revision") or 0) > self.revision:
            try:
                raw, _ = checked_export(self.home, row, report)
            except ValueError:
                # The final summary includes the validation diagnostic.
                return
            for event in json.loads(raw)["events"][self.revision:]:
                self.revision += 1
                yield _journal_line(self.revision, event)
