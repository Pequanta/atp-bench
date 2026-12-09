"""Read-only terminal views over saved requests and retained engine evidence."""
from datetime import datetime, timezone
import hashlib
import json
import re

from .omega_channel import saved_profile
from .sessions import aborted_report


PHASES = {
    "queued": "Queued.", "dispatching": "Handing the saved theorem to the engine.",
    "create": "Creating the proof record.", "cycle": "Running a proof cycle.",
    "status": "Reading receiver status.", "audit": "Checking the journal.",
    "export": "Collecting evidence.", "report": "Preparing the report.",
    "reported": "Report received.", "done": "Report received.",
    "needs-attention": "Execution settlement unknown. Delivery needs attention.",
    "expired": "Deadline passed before dispatch.", "unavailable": "Readiness check failed before dispatch.",
    "aborted": "Aborted.",
    "stopping": "Waiting for the receiver to stop the search.", "cycle-finished": "Search finished.",
}


def display_text(value):
    return "".join(c if c.isprintable() or c in "\n\t" else "�" for c in str(value))


def digest(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def profile_text(profile, request):
    cycles, calls, seconds = (request[k] for k in ("max_cycles", "max_research", "timeout_seconds"))
    parts = ["Scripted reference" if profile["mode"] == "reference" else "Live",
             "one cycle" if cycles == 1 else f"{cycles} cycles",
             "zero research calls" if calls == 0 else f"{calls} research calls",
             "four-minute deadline" if seconds == 240 else f"{seconds}-second deadline"]
    if profile.get("binding"):
        pin = profile["binding"]
        parts.extend([pin["deployment_id"] + " / " + pin["profile"], pin["environment_hash"]])
        formal = profile["formal"]
        parts.extend([f"search {formal['max_steps']} steps / {formal['wall_clock_ms']} ms",
                      f"replay {formal['replay_steps']} steps / {formal['replay_wall_clock_ms']} ms"])
    if not profile["native_search"] and not profile["independent_replay"]:
        parts.append("native search and Lean replay unavailable")
    else:
        parts.extend(["native search available" if profile["native_search"] else "native search unavailable",
                      "independent Lean replay available" if profile["independent_replay"] else "Lean replay unavailable"])
    return " · ".join(parts) + "."


def checked_export(home, row, report):
    from omegaclaw.workbench_evidence import check_task_origin, inspect_export
    if not report.get("export"):
        raise ValueError("Receiver supplied no proof export.")
    try:
        pointer = report["export"].get("export_artifact")
        if not isinstance(pointer, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", pointer):
            raise ValueError("Invalid export reference")
        check_task_origin(row["request_id"], report)
        profile = saved_profile(row)
        directory = home / ("engine/receiver/artifacts" if profile["mode"] == "reference" else "exports")
        raw = (directory / pointer[7:]).read_bytes()
        if digest(raw) != pointer:
            raise ValueError("Export content hash mismatch")
        return raw, inspect_export(raw, report, json.loads(row["request"])["spec"], profile)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"Could not validate proof export: {exc}") from exc


def current_details(home, row, report):
    try:
        _, details = checked_export(home, row, report)
        return details, None
    except ValueError as exc:
        return {}, str(exc)


def outcome(profile, details):
    if details.get("verified"):
        return "Lean-verified. Exact parent alignment, independent replay and gate admission recorded."
    if profile["mode"] == "reference":
        return "Provisional. Native search and independent Lean replay were unavailable in this profile."
    attempt = details.get("attempt", {})
    budget = attempt.get("budget", {})
    if attempt.get("outcome") == "budget-exhausted":
        return (f"Unresolved. Search exhausted {budget.get('consumed_steps', 'unknown')} of "
                f"{budget.get('admitted_max_steps', 'unknown')} steps. Obstruction: {attempt.get('obstruction') or 'unknown'}.")
    stage = details.get("target", {}).get("stopped_stage")
    if stage == "admission":
        return "Independent replay recorded. Parent gate admission is unconfirmed."
    if stage == "replay" and details.get("replays"):
        return "Witness recorded. Independent replay status: " + ", ".join(map(str, details["replays"])) + "."
    if stage == "replay" or attempt.get("outcome") == "proved-pending-replay":
        return "Witness recorded. Awaiting accepted independent Lean replay."
    if attempt.get("outcome") == "stagnated":
        reason = attempt.get("obstruction")
        description = ("Search exhausted its proposed alternatives" if reason == "alternatives-exhausted"
                       else "Search stagnated")
        result = f"{description} after {budget.get('consumed_steps', 'unknown')} of {budget.get('admitted_max_steps', 'unknown')} steps."
        if reason and reason != "alternatives-exhausted":
            result += f" Recorded reason: {reason}."
        if stage == "native-search" and details["target"].get("certificate_ids") == []:
            result += " No proof witness was produced."
        return result
    return "Unverified. No accepted parent replay established."


def summary(row, home, *, details=None):
    report = json.loads(row["report"]) if row["report"] else {}
    profile = saved_profile(row)
    checked, diagnostic = details or (current_details(home, row, report) if report else ({}, None))
    settled = report.get("execution_settled")
    execution = PHASES.get(row["phase"], "Processing.") if not report else "Settlement unknown."
    if settled is True:
        execution = ("Settled after one scripted reference cycle." if
                     profile["mode"] == "reference" and report.get("cycles_used") == 1 else "Settled.")
    elif settled is False:
        execution = "Receiver work may still be running."
    if row["abort_requested"]:
        if not report and row["phase"] == "aborted":
            execution = "Aborted before dispatch."
        elif row["phase"] == "aborted" or aborted_report(report):
            execution = "Aborted. Proof search stopped."
        elif row["phase"] == "stopping":
            execution = "Abort requested. Waiting for the receiver to stop the search."
        elif row["phase"] == "cycle-finished":
            execution = "The search finished before cancellation took effect."
        elif settled:
            execution += " The search finished before cancellation took effect."
        else:
            execution = "Abort requested. " + execution
    pending = "pending-review" in (report.get("reason"), (report.get("cycle") or {}).get("cycle_disposition"))
    review = ("The receiver reported pending review. This profile provides no review action."
              if pending else "No researcher decision available.")
    math = outcome(profile, checked) if report else "Awaiting a receiver report."
    if row["phase"] in {"unavailable", "expired"} or (row["phase"] == "aborted" and not report):
        math = "No proof work was admitted."
    lines = [f"Theorem #{row['number']}", profile_text(profile, json.loads(row["request"])),
             "Execution: " + execution, "Mathematical outcome: " + math,
             "Review: " + review, "Available inspection: Show submitted statement · Show run evidence · "
             "Show lean · Show replay · Show certificate · Show trace"]
    if report.get("reason") and not pending:
        lines.append("Receiver reason: " + str(report["reason"]))
    for error in report.get("errors", []):
        lines.append("Receiver diagnostic: " + str(error.get("summary") or error.get("error_code")))
    for issue in (diagnostic, row["diagnostic"]):
        if issue:
            lines.append("Diagnostic: " + issue)
    return display_text("\n".join(lines))


def evidence(row):
    if row["report"] is None:
        return "The coordinator has not supplied a final report yet."
    return json.dumps(json.loads(row["report"]), ensure_ascii=True, indent=2, sort_keys=True)


def readable_evidence(store, row):
    from .archives import linked_records
    report = json.loads(row["report"]) if row["report"] else {}
    details = current_details(store.home, row, report) if report else ({}, None)
    submitted = datetime.fromtimestamp(row["deadline"] - json.loads(row["request"])["timeout_seconds"], timezone.utc)
    lines = [f"Current workbench run · task {report.get('task_id') or row['request_id']}",
             "Submitted: " + submitted.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
             summary(row, store.home, details=details), "Target: " + row["statement"],
             "Statement SHA-256: " + digest(row["statement"].encode()),
             "Proof: " + str(report.get("proof_id") or "unassigned"),
             "Coordinator export: " + str((report.get("export") or {}).get("export_artifact") or "unavailable")]
    attempt = details[0].get("attempt", {})
    proof = details[0].get("verified", {})
    lines.extend(["Search actor: " + str(attempt.get("author") or "unknown"),
                  "Parent source: " + str(attempt.get("source") or "unavailable"),
                  "Environment: " + str(attempt.get("environment") or "unavailable"),
                  "Replay receipt: " + str(proof.get("receipt_artifact") or "unavailable")])
    if attempt:
        budget = attempt["budget"]
        disposition = ("produced a witness for replay" if attempt["outcome"] == "proved-pending-replay"
                       else attempt["outcome"])
        lines.append(f"Parent search {attempt['run_id']} · {disposition} · "
                     f"{budget.get('consumed_steps', 'unknown')} of {budget.get('admitted_max_steps', 'unknown')} steps")
        lines.append("Provider check record: " + str(attempt.get("binding") or "unavailable"))
    if proof:
        lines.extend([f"Verified parent declaration: {proof['lean_name']} · {proof['declaration_id']}",
                      f"Proof journal revision: {details[0]['revision']}",
                      "Independent replayer: " + proof["replay_actor"],
                      "Accepted alignments: " + ", ".join(proof["alignments"]),
                      f"Replayed certificate: {proof['certificate_hash']} · {proof['replay_id']}"])
    for operation, entry in report.get("operation_execution", {}).items():
        ref = entry.get("operation_ref") or {}
        lines.append(f"Receiver {operation} · {ref.get('operation_id', 'unknown')} · {entry.get('lifecycle', 'unknown')}")
    lines.extend(linked_records(store, row))
    return display_text("\n".join(lines))
