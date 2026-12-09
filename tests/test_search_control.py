"""Per-theorem cancellation and live event delivery through the terminal."""
from contextlib import closing
import json
import os
import select
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from atp_workbench.cli import main
from atp_workbench.omega_channel import open_host
from atp_workbench.runtime import claim_service
from atp_workbench.service import process
from atp_workbench.sessions import Sessions


def advance_until(store, host, number, predicate):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        row = store.get(number)
        if predicate(row):
            return row
        process(store, host, row)
        time.sleep(.02)
    raise AssertionError(dict(store.get(number)))


def test_abort_queued_prevents_stale_dispatch_and_preserves_selection(tmp_path, monkeypatch, capsys):
    with closing(Sessions(tmp_path)) as store:
        row = store.submit("Prove A.")
        store.submit("Prove B.")
        commands = iter(["open 1", "abort", "wait", "exit"])
        monkeypatch.setattr("builtins.input", lambda _: next(commands))
        assert main(["--home", str(tmp_path)]) == 0
        assert "Aborted before dispatch." in capsys.readouterr().out
        process(store, None, row)  # A worker had read the queued row before the abort.
        assert store.get(1)["phase"] == "aborted" and not store.get(2)["abort_requested"]
        assert store.due()["number"] == 2
        assert main(["--home", str(tmp_path), "abort", "1"]) == 0
        assert main(["--home", str(tmp_path), "wait", "1"]) == 1
        assert not (tmp_path / "engine").exists()


def test_abort_between_creation_and_cycle_survives_restart(tmp_path):
    with closing(Sessions(tmp_path)) as store:
        row = store.submit("True")
        with closing(open_host(tmp_path)) as host:
            advance_until(store, host, row["number"], lambda r: r["phase"] == "cycle")
            store.request_abort(row["number"])
    with closing(Sessions(tmp_path)) as store, closing(open_host(tmp_path)) as host:
        stopped = advance_until(store, host, 1, lambda r: r["acknowledged"])
        report = json.loads(stopped["report"])
        assert stopped["phase"] == "aborted" and report["reason"] == "USER_ABORTED"
        assert "cycle-1" not in report["requests"] and report["cycles_used"] == 0
        assert report["execution_settled"] and report["export"]["export_artifact"]


@pytest.mark.parametrize("report_first", [False, True], ids=["running", "reported-but-running"])
def test_live_wait_and_abort_during_search(tmp_path, monkeypatch, report_first):
    from omegaclaw.service import OperationService

    # Only the executor is simulated. The workbench, live host, receiver, control
    # admission, journal, and report handoff use their normal implementations.
    def search(operation, proof, *, cancelled, on_progress, **kwargs):
        for phase in ("selecting", "searching"):
            on_progress({"phase": phase, "proof_id": proof})
        end = time.monotonic() + 12
        while not cancelled() and time.monotonic() < end:
            time.sleep(.01)
        return {"proof_id": proof, "lifecycle": "cancelled" if cancelled() else "failed"}

    def restore(root, config):
        service = OperationService(root / "receiver", workspace="live")
        service.formal = SimpleNamespace(ready=lambda: True, config=SimpleNamespace(mode="scripted-test"))
        service.cycles = SimpleNamespace(run=search)
        return service

    monkeypatch.setattr("omegaclaw.workbench_live.restore_live", restore)
    profile = {"mode": "live", "native_search": True, "independent_replay": False}
    args = [sys.executable, "-m", "atp_workbench", "--home", str(tmp_path)]
    lock = claim_service(tmp_path)  # The test drives this workspace's worker.
    try:
        with closing(Sessions(tmp_path)) as store, closing(open_host(tmp_path, profile)) as host:
            store.submit("Prove A.", profile=profile)
            store.submit("Prove B.", profile=profile)
            advance_until(store, host, 2, lambda r: r["phase"] == "cycle")
            advance_until(store, host, 1, lambda r: any(
                i.get("ref") and i["kind"] == "proof-cycle" for i in host.adapter.state.snapshot()["intents"].values()))
            if report_first:
                # The coordinator's observation window closed before executor cleanup.
                task, = [t for t in host.adapter.state.snapshot()["tasks"].values() if t["cycles"]]
                host.adapter.observe(task["steps"]["cycle-1"])
                host.adapter.tasks._finish_step(task, "report", None, reason="FINALIZATION_DEADLINE_REACHED")
                original = advance_until(store, host, 1, lambda r: r["acknowledged"])["report"]
                assert json.loads(original)["execution_settled"] is False
                assert "Abort requested" in subprocess.check_output([*args, "abort", "1"], text=True, timeout=5)
            with subprocess.Popen([*args, "wait", "1"], stdout=subprocess.PIPE) as watcher:
                try:
                    output = b""
                    end = time.monotonic() + 6
                    while b"cycle-1 \xc2\xb7 searching" not in output:
                        assert select.select([watcher.stdout], [], [], max(0, end - time.monotonic()))[0], output
                        chunk = os.read(watcher.stdout.fileno(), 8192)
                        assert chunk, output
                        output += chunk
                    assert watcher.poll() is None
                    if not report_first:
                        assert store.get(1)["report"] is None
                        # Recover an accepted cycle whose admission response was lost.
                        cycle, = [i for i in host.adapter.state.snapshot()["intents"].values() if i["kind"] == "proof-cycle"]
                        host.adapter.state.patch(cycle["id"], ref=None)
                    for _ in range(2):
                        abort = subprocess.check_output([*args, "abort", "1"], text=True, timeout=5)
                        assert "Abort requested" in abort
                    stopped = advance_until(store, host, 1, lambda r: r["phase"] == "aborted")
                    output += watcher.communicate(timeout=5)[0]
                finally:
                    if watcher.poll() is None:
                        watcher.kill()
                assert watcher.returncode == 0
            assert stopped["phase"] == "aborted"
            report = json.loads(stopped["report"])
            if report_first:
                assert stopped["report"] == original
            else:
                assert report["operation_states"]["cycle-1"] == "cancelled" and report["execution_settled"]
                assert report["export"]
            assert store.get(2)["phase"] == "cycle" and not store.get(2)["abort_requested"]
            lines = output.decode().splitlines()
            assert "Execution: Aborted. Proof search stopped." in lines
            db_path = host.service.root / "receiver-v2.sqlite3"
            with closing(sqlite3.connect(db_path)) as db:
                assert db.execute("SELECT count(*) FROM controls").fetchone()[0] == 1
                rows = db.execute("""SELECT sequence,request_id,event_type,events.observation_version
                    FROM events JOIN requests USING(operation_id) ORDER BY sequence""")
                steps = {key: step for step, key in report["requests"].items()}
                expected = [f"Receiver #{seq} · {steps[key]} · {evt} (v{v})"
                            for seq, key, evt, v in rows if key in steps]
            assert [line for line in lines if line.startswith("Receiver #")] == expected
            assert [line.split(" · ")[0] for line in lines if line.startswith("Journal r")] == [
                f"Journal r{n}" for n in range(1, report["revision"] + 1)]
    finally:
        os.close(lock)
