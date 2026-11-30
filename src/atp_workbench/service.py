"""Drive durable submissions after the terminal detaches."""
import json
import logging
import os
import select
import signal
import sys
import time

from .omega_channel import open_host
from .protocol import open_wakeup
from .runtime import claim_service, workspace
from .sessions import Sessions


def process(store, host, row):
    number = row["number"]
    if row["receipt"] is not None:
        host.acknowledge(row["request_id"], row["receipt"])
        store.acknowledged(number)
        return
    if row["phase"] == "queued":
        # Mark ambiguous delivery before touching the engine. Recovery always
        # reuses the original identity, literal request and absolute deadline.
        store.advance(number, "dispatching")
    result = host.step(row["request_id"], json.loads(row["request"]))
    if "receipt" in result:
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
    host = None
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
            try:
                if host is None:
                    host = open_host(home)
                process(store, host, row)
            except Exception as exc:
                logging.exception("Unable to advance theorem #%d", row["number"])
                # The engine may already have admitted the request. Preserve
                # both its identity and any locally committed final receipt.
                current = store.get(row["number"])
                phase = current["phase"]
                if time.time() >= row["deadline"] + 30:
                    phase = "needs-attention"
                store.advance(row["number"], phase, delay=5, diagnostic=str(exc)[:500])
    finally:
        if host is not None:
            host.close()
        store.close()
        os.close(wakeup)
        os.close(lock)


if __name__ == "__main__":
    serve(workspace(sys.argv[1]), int(sys.argv[2]))
