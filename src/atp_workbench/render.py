"""Plain-language presentation of persisted session state."""
import json


PHASES = {
    "queued": "Waiting for the workbench.",
    "dispatching": "Handing the saved theorem to the engine.",
    "create": "Creating the proof record.",
    "cycle": "Running the reference cycle.",
    "status": "Reading the receiver's status.",
    "audit": "Checking the journal.",
    "export": "Collecting evidence.",
    "report": "Preparing the result.",
    "reported": "Result saved.",
    "done": "Finished.",
    "needs-attention": "The service could not reconcile this task before its reporting deadline.",
    "expired": "The deadline passed before dispatch. No proof work was started.",
}


def display_text(value):
    return "".join(c if c.isprintable() or c in "\n\t" else "�" for c in str(value))


def summary(row):
    heading = f"#{row['number']}  {display_text(row['statement'])}"
    if row["report"] is None:
        lines = [heading, PHASES.get(row["phase"], "Processing the saved task.")]
    else:
        report = json.loads(row["report"])
        lines = [heading, "Unverified. This scripted reference run performs no Lean replay."]
        settled = report.get("execution_settled")
        if settled is True:
            lines.append("The receiver has finished this task.")
        elif settled is False:
            lines.append("The receiver may still be working.")
        else:
            lines.append("The receiver's execution status is unknown.")
        if report.get("reason"):
            reason = display_text(report["reason"]).replace("_", " ").replace("-", " ").lower()
            lines.append("Reason: " + reason)
        for error in report.get("errors", []):
            detail = error.get("summary") or error.get("error_code")
            if detail:
                lines.append("Engine diagnostic: " + display_text(detail))
    if row["diagnostic"] and row["phase"] != "expired":
        prefix = "Diagnostic: " if row["phase"] == "needs-attention" else "Retrying the original request. "
        lines.append(prefix + display_text(row["diagnostic"]))
    return "\n".join(lines)


def evidence(row):
    if row["report"] is None:
        return "The coordinator has not supplied a final report yet."
    return json.dumps(json.loads(row["report"]), ensure_ascii=True, indent=2, sort_keys=True)
