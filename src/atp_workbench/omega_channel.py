"""Boundary to the engine's local managed-task host."""
import json
from pathlib import Path


def open_host(home: Path, profile=None):
    if profile and profile["mode"] == "live":
        from omegaclaw.workbench import LiveTaskHost
        return LiveTaskHost(home, profile)
    try:
        from omegaclaw.workbench import ReferenceTaskHost
    except ImportError as exc:
        raise RuntimeError("The reference engine is unavailable in this installation.") from exc
    return ReferenceTaskHost(home / "engine")


def resolve_profile(mode):
    from omegaclaw.workbench import ReferenceTaskHost
    if mode == "live":
        from omegaclaw.workbench_live import live_profile
        return live_profile()
    if mode != "reference":
        raise ValueError("Unknown engine mode.")
    return ReferenceTaskHost.profile()


def saved_profile(row):
    # All releases before this column used the local scripted host exclusively.
    return json.loads(row["profile"]) if row["profile"] else resolve_profile("reference")


def cancel_cycle(host, request_id, proof_id, reference):
    from omegaclaw.frameworks.tasks import _identity
    from persistent_atp_client.models import CancelRequest, OperationRef, TERMINAL_LIFECYCLES

    adapter = host.adapter
    cycle_id = _identity(task_identity(request_id), "cycle-1")
    ref = OperationRef(**reference)
    if ref.workspace_id != adapter.workspace:
        raise ValueError("Proof-cycle workspace differs from the selected theorem.")
    snapshot = adapter.client.snapshot(adapter.client.attach(ref))
    if snapshot.request_id != cycle_id or snapshot.proof_id != proof_id or snapshot.ref != ref:
        raise ValueError("Receiver operation differs from the selected proof cycle.")
    if (snapshot.lifecycle not in TERMINAL_LIFECYCLES and snapshot.lifecycle != "cancelling"
            and host.service.formal is not None):
        adapter.control("cancel", CancelRequest(_identity(cycle_id, "abort"), ref))
    return snapshot


def task_identity(request_id):
    from omegaclaw.frameworks.tasks import _identity
    return _identity("terminal/" + request_id, request_id)


def abort_search(host, request_id):
    """Stop this task's search; leave audit, export and delivery to the coordinator.

    Called only by the workspace worker, between durable task transitions.
    Return True if the task was never handed off.
    """
    from omegaclaw.frameworks.tasks import _identity
    from persistent_atp_client.models import TERMINAL_LIFECYCLES

    adapter = host.adapter
    identity = task_identity(request_id)
    state = adapter.state.snapshot()
    task = state["tasks"].get(identity)
    if task is None:
        return True

    cycle_id = _identity(identity, "cycle-1")
    intent = state["intents"].get(cycle_id)
    if intent:
        if (intent["task_id"] != identity or intent["kind"] != "proof-cycle"
                or intent["arguments"]["proof"] != task["proof_id"]):
            raise ValueError("Proof-cycle ownership differs from the selected theorem.")
        if intent.get("request") and not intent.get("ref"):
            # Recover an admission lost between receiver commit and local checkpoint.
            # This lookup never resubmits the prepared operation.
            adapter._recover_cached_intent(intent, None)
            intent = adapter.state.intent(cycle_id)

    if intent and intent.get("ref"):
        if (intent.get("snapshot") or {}).get("lifecycle") not in TERMINAL_LIFECYCLES:
            cancel_cycle(host, request_id, task["proof_id"], intent["ref"])
    elif task["phase"] == "cycle":
        # A reservation or prepared request without a receiver admission consumed
        # no cycle. Exclude it from the coordinator's execution settlement.
        steps = {name: key for name, key in task["steps"].items() if name != "cycle-1"}
        adapter.tasks._finish_step(task, "status", None, reason="USER_ABORTED", steps=steps, cycles=0)
    elif task["phase"] == "create" and not task["steps"]:
        adapter.tasks._finish_step(task, "report", None, reason="USER_ABORTED")
    # An already submitted creation can finish. The next tick suppresses cycle-1.
    return False
