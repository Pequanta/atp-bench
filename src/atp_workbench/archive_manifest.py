"""Pinned roles in a workbench archive. Legacy links stored hashes keyed by filename."""
import json
from pathlib import Path
import re

from .render import digest

FORMAT = "atp-workbench-archive-v1"
DEFAULT_NAME = "workbench-archive.json"
LEGACY_PATHS = {
    "proof_export": "offline/proof-export.json",
    "task_report": "inline/report.json",
    "receiver_log": "inline/receiver-diagnostic.log",
    "control_source": "control/PrimitiveTriple.lean",
    "compilation": "control/compilation.json",
    "replay": "control/fresh-replay.json",
}
CONTROL_ROLES = {"control_source", "compilation", "replay"}


def record_bytes(record):
    return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def load_manifest(path):
    from omegaclaw.specification import parse_json

    manifest = parse_json(path.read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("format") != FORMAT
            or set(manifest) - {"format", "artifacts", "control_declaration"}):
        raise ValueError("Unsupported workbench archive manifest.")
    roles = manifest.get("artifacts")
    required = {"proof_export", "task_report"}
    allowed = required | CONTROL_ROLES | {"receiver_log", "parent_check"}
    if not isinstance(roles, dict) or not required <= roles.keys() <= allowed:
        raise ValueError("Archive manifest requires proof_export and task_report and recognized artifact roles.")
    if roles.keys() & (CONTROL_ROLES | {"parent_check"}) and not CONTROL_ROLES <= roles.keys():
        raise ValueError("A Lean control requires control_source, compilation and replay roles.")
    if "control_declaration" in manifest and (not CONTROL_ROLES <= roles.keys() or
            not isinstance(manifest["control_declaration"], str) or not manifest["control_declaration"].strip()):
        raise ValueError("control_declaration must name a declaration in the supplied Lean control.")
    paths = set()
    for role, record in roles.items():
        if role == "parent_check" and isinstance(record, dict) and "record" in record:
            if (set(record) != {"record", "sha256"} or not isinstance(record["record"], dict)
                    or record["sha256"] != digest(record_bytes(record["record"]))):
                raise ValueError("Content hash mismatch for inline parent_check.")
            continue
        if (not isinstance(record, dict) or set(record) != {"path", "sha256"}
                or not isinstance(record["path"], str) or not isinstance(record["sha256"], str)
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", record["sha256"])):
            raise ValueError(f"Archive role {role} requires a relative path and a sha256 content address.")
        relative = Path(record["path"])
        if relative == Path(".") or relative.is_absolute() or ".." in relative.parts or relative in paths:
            raise ValueError(f"Archive role {role} requires a distinct path inside the archive.")
        paths.add(relative)
    return manifest


class ArchiveFiles:
    def __init__(self, directory, inventory):
        self.directory = directory
        self.manifest = inventory.get("format") == FORMAT
        self.roles = inventory["artifacts"] if self.manifest else {
            role: {"path": name, "sha256": inventory.get(name)} for role, name in LEGACY_PATHS.items()
        }

    def read(self, role):
        record = self.roles[role]
        if role == "parent_check" and "record" in record:
            raw = record_bytes(record["record"])
            if digest(raw) != record["sha256"]:
                raise ValueError("Content hash mismatch for inline parent_check.")
            return raw
        path = self.directory / record["path"]
        if self.manifest and not path.resolve().is_relative_to(self.directory):
            raise ValueError(f"Archive role {role} resolves outside the archive.")
        raw = path.read_bytes()
        if digest(raw) != record["sha256"]:
            raise ValueError(f"Content hash mismatch for {role} ({record['path']}).")
        return raw
