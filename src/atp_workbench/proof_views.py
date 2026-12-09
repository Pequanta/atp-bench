"""Render individual artifacts from the selected theorem's retained proof export."""
import json

from .render import checked_export


PARTS = ("lean", "replay", "certificate", "trace")

# The accepted proof supplies exact artifact hashes. Earlier stages identify
# the current parent's artifacts through the declaration, replay or certificate.
_FIELDS = {
    "lean": ("source_artifact_hash", "declaration_ids", "lean_source_artifact", "Lean source"),
    "replay": ("receipt_artifact", "replay_ids", "receipt_artifact", "replay receipt"),
    "certificate": ("certificate_hash", "certificate_ids", "artifact_hash", "proof certificate"),
}


def _artifact(raw, details, kind):
    verified_field, target_field, node_field, label = _FIELDS[kind]
    address = details.get("verified", {}).get(verified_field)
    if address:
        # checked_export already validated the bundle and its artifact hashes.
        return bytes.fromhex(json.loads(raw)["artifacts"][address])

    from omegaclaw.deployed_refinement import exported_service

    ids = details["target"][target_field]
    if not ids:
        raise ValueError(f"No {label} was recorded for this theorem.")
    if len(ids) != 1:
        raise ValueError(f"Multiple records could supply the {label} for this theorem.")
    _, service = exported_service(raw)
    address = service.view.node(ids[0]).fields.get(node_field)
    if not address:
        raise ValueError(f"No {label} was recorded for this theorem.")
    return service.artifacts.get(address)


def _format_trace(root):
    if root is None:
        raise ValueError("The saved certificate contains no proof trace.")
    lines = []
    pending = [(root, 0)]
    while pending:
        node, depth = pending.pop()
        if not (isinstance(node, dict) and isinstance(node.get("goal"), str)
                and isinstance(node.get("command"), str) and isinstance(node.get("subgoals"), list)):
            raise ValueError("Invalid goal or tactic in the saved proof trace.")
        indent = "  " * depth
        lines.append(indent + "⊢ " + node["goal"].replace("\n", "\n" + indent + "  "))
        lines.append(indent + "  " + node["command"].replace("\n", "\n" + indent + "  "))
        pending.extend((child, depth + 1) for child in reversed(node["subgoals"]))
    return "\n".join(lines) + "\n"


def proof_view(home, row, part):
    if row["report"] is None:
        raise ValueError(f"Theorem #{row['number']} has no saved final report.")
    raw, details = checked_export(home, row, json.loads(row["report"]))
    try:
        data = _artifact(raw, details, "certificate" if part == "trace" else part)
        if part == "lean":
            return data.decode("utf-8")
        record = json.loads(data)
        if not isinstance(record, dict):
            raise ValueError("Expected a JSON object in the saved artifact.")
        if part == "trace":
            return _format_trace(record.get("proof_trace"))
        return json.dumps(record, indent=2, ensure_ascii=False) + "\n"
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"Incomplete {part} artifact in the saved export: {exc}") from exc
