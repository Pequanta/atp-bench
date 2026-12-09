"""Drive durable submissions after the terminal detaches."""
import json
import logging
import os
import select
import signal
import sys
import time

from .omega_channel import abort_search, cancel_cycle, open_host, saved_profile
from .protocol import open_wakeup
from .runtime import claim_service, workspace
from .sessions import Sessions


def process(store, host, row):
    number = row["number"]
    if row["phase"] == "stopping":
        # A deadline can produce a final report while its admitted cycle is
        # still running. Observe the original cycle without rewriting that report.
        report = json.loads(row["report"])
        snapshot = cancel_cycle(host, row["request_id"], report["proof_id"],
                                report["operation_execution"]["cycle-1"]["operation_ref"])
        if not row["acknowledged"]:
            host.retain_export(report)
            host.acknowledge(row["request_id"], row["receipt"])
            store.acknowledged(number)
        if snapshot.lifecycle in {"succeeded", "failed", "cancelled"}:
            if (snapshot.result or {}).get("execution_settled") is True:
                store.advance(number, "aborted" if snapshot.lifecycle == "cancelled" else "cycle-finished")
            else:
                store.advance(number, "needs-attention", diagnostic="The receiver could not confirm search settlement.")
        else:
            store.advance(number, "stopping", delay=.2)
        return
    if row["receipt"] is not None:
        host.retain_export(json.loads(row["report"]))
        host.acknowledge(row["request_id"], row["receipt"])
        store.acknowledged(number)
        return
    if row["phase"] == "queued":
        # Mark ambiguous delivery before touching the engine. Recovery always
        # reuses the original identity, literal request and absolute deadline.
        if not store.claim_dispatch(number):
            return
    if store.get(number)["abort_requested"] and abort_search(host, row["request_id"]):
        store.advance(number, "aborted")
        return
    result = host.step(row["request_id"], json.loads(row["request"]))
    if "receipt" in result:
        # A missing export must never hide the coordinator's immutable final report.
        try:
            host.retain_export(result["report"])
        finally:
            store.record(number, result["report"], result["receipt"])
    else:
        store.advance(number, result["phase"])


def serve(home, lock=None):
    if lock is None:
        lock = claim_service(home)
        if lock is None:
            raise ValueError("A service is already running for this workspace.")
    stopping = False

    def stop(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    wakeup = open_wakeup(home)
    store = Sessions(home)
    hosts = {}
    try:
        while not stopping:
            row = store.due()
            if select.select([wakeup], [], [], 0.2 if row is None else 0)[0]:
                if b"Q" in os.read(wakeup, 4096):
                    break
            if row is None:
                continue
            if row["phase"] == "queued" and time.time() >= row["deadline"]:
                store.expire(row["number"])
                continue
            profile = None
            try:
                profile = saved_profile(row)
                key = json.dumps(profile, sort_keys=True)
                if key not in hosts:
                    hosts[key] = open_host(home, profile)
                host = hosts[key]
                if row["phase"] == "queued" and profile["mode"] == "live":
                    from omegaclaw.workbench_live import check_live
                    check_live(host.service, profile)
                    if time.time() >= row["deadline"]:
                        store.expire(row["number"])
                        continue
                process(store, host, row)
            except Exception as exc:
                logging.exception("Unable to advance theorem #%d", row["number"])
                # The engine may already have admitted the request. Preserve
                # both its identity and any locally committed final receipt.
                current = store.get(row["number"])
                phase = current["phase"]
                if phase == "queued" and profile and profile["mode"] == "live":
                    phase = "unavailable"
                elif time.time() >= row["deadline"] + 30:
                    phase = "needs-attention"
                store.advance(row["number"], phase, delay=5, diagnostic=str(exc)[:500])
    finally:
        for host in hosts.values():
            host.close()
        store.close()
        os.close(wakeup)
        os.close(lock)


if __name__ == "__main__":
    serve(workspace(sys.argv[1]), int(sys.argv[2]))
