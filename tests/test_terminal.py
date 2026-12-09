"""Terminal delivery, evidence and restart tests using the real local reference host."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from atp_workbench.intake import managed_request
from atp_workbench.omega_channel import open_host
from atp_workbench.runtime import claim_service, workspace
from atp_workbench.service import process
from atp_workbench.sessions import Sessions

APP = Path(__file__).resolve().parents[1]
STATEMENT = "Prove that every proposition implies itself."


def test_submission_identity_and_literal_input(tmp_path):
    with closing(Sessions(tmp_path)) as store:
        first = store.submit(STATEMENT, request_id="retry")
        assert store.submit(STATEMENT, request_id="retry")["request"] == first["request"]
        with pytest.raises(ValueError, match="another theorem"):
            store.submit("True", request_id="retry")
        with pytest.raises(ValueError, match="control character"):
            store.submit("Prove P\x1b[2J")
        assert len(list(store.history())) == 1
        assert json.loads(first["request"])["spec"]["theorem"] == STATEMENT


def test_expired_managed_task_starts_no_proof(tmp_path):
    with closing(open_host(tmp_path)) as host:
        request = managed_request(STATEMENT, time.time() - 60)
        for _ in range(12):
            result = host.step("old", request)
            if "report" in result:
                break
        report = result["report"]
        assert report["proof_id"] is None and not report["requests"]
        assert not report["formal_verified"] and report["reason"] == "TASK_DEADLINE_REACHED"


def test_restart_at_lost_result_and_ack(tmp_path):
    with closing(Sessions(tmp_path)) as store:
        original = store.submit(STATEMENT)
        with closing(open_host(tmp_path)) as host:
            # Lose the handoff after the engine has checkpointed its final report.
            end = time.monotonic() + 15
            while time.monotonic() < end:
                result = host.step(original["request_id"], json.loads(original["request"]))
                if "report" in result:
                    break
                time.sleep(.025)
            assert result["report"]["cycles_used"] == 1

        with closing(open_host(tmp_path)) as recovered:
            process(store, recovered, store.get(original["number"]))
            saved = store.get(original["number"])
            assert json.loads(saved["report"]) == result["report"]
            # Now lose the confirmation between engine ACK and local commit.
            recovered.acknowledge(saved["request_id"], saved["receipt"])

        with closing(open_host(tmp_path)) as again:
            process(store, again, store.get(original["number"]))
            assert store.get(original["number"])["acknowledged"]
            assert len(again.adapter.state.snapshot()["tasks"]) == 1
            from commit_gate.store import JournalStore
            with closing(JournalStore(str(tmp_path / "engine/receiver/journal.sqlite3"))) as journal:
                assert journal.proof_ids() == [result["report"]["proof_id"]]
                assert journal.verify_chain(journal.proof_ids()[0]) == result["report"]["revision"]


def test_prompt_detaches_and_background_service_finishes(tmp_path):
    env = dict(os.environ, ATP_WORKBENCH_HOME=str(tmp_path))
    cmd = [sys.executable, "-m", "atp_workbench"]

    def run(*args, text=None):
        return subprocess.run([*cmd, *args], env=env, input=text, text=True, capture_output=True,
                              timeout=30, check=True).stdout

    try:
        assert "Saved as theorem #1" in run(text=STATEMENT + "\n:preview\nsubmit\nexit\n")
        assert "Provisional" in run("wait", "1", "--timeout", "20")
        assert claim_service(tmp_path) is None
        # A fresh prompt restores the result. Inspecting it creates zero new work.
        assert "Provisional" in run(text="what happened?\nexit\n")
        evidence = json.loads(run("evidence"))
        assert evidence["literal_target"] == STATEMENT
        assert evidence["formal_verified"] is False
        assert evidence["execution_settled"] is True
        assert evidence["evidence_matches_status"] is True
        assert len(run("list").splitlines()) == 1
        assert "service is stopped" in run("shutdown")
        wait_for_stop(tmp_path)
        assert json.loads(run("evidence")) == evidence
    finally:
        run("shutdown")
        wait_for_stop(tmp_path)


def wait_for_stop(home):
    end = time.monotonic() + 8
    while time.monotonic() < end:
        lock = claim_service(home)
        if lock is not None:
            os.close(lock)
            return
        time.sleep(.05)
    pytest.fail("workspace service did not release its lock")


def test_private_workspace(tmp_path):
    public = tmp_path / "public"
    public.mkdir()
    public.chmod(0o755)
    with pytest.raises(ValueError, match="private workspace"):
        workspace(public)


def test_concurrent_first_launches(tmp_path):
    env = dict(os.environ, ATP_WORKBENCH_HOME=str(tmp_path))
    cmd = [sys.executable, "-m", "atp_workbench"]
    try:
        with subprocess.Popen([*cmd, "submit", "Prove A."], env=env, stdout=subprocess.PIPE) as first:
            second = subprocess.run([*cmd, "submit", "Prove B."], env=env, capture_output=True, timeout=10)
            assert first.wait(timeout=10) == second.returncode == 0
        for number in ("1", "2"):
            completed = subprocess.run([*cmd, "wait", number, "--timeout", "20"], env=env,
                                       text=True, capture_output=True, timeout=25, check=True)
            assert "Provisional" in completed.stdout
        with closing(Sessions(tmp_path)) as store:
            reports = [json.loads(store.get(n)["report"]) for n in (1, 2)]
            assert len({r["proof_id"] for r in reports}) == 2
            assert {r["literal_target"] for r in reports} == {"Prove A.", "Prove B."}
    finally:
        subprocess.run([*cmd, "shutdown"], env=env, capture_output=True, timeout=15, check=True)


def test_pasted_draft_is_literal_and_confirmation_is_the_only_admission(tmp_path, monkeypatch, capsys):
    from atp_workbench.cli import interact
    first = "Prove the following claim."
    last = "Derive and verify any supporting lemmas used."
    lines = [first, "",
             "Let m and n be natural numbers with 0 < n < m, gcd(m,n) = 1, and exactly one of m,n even.",
             "Define a = m² - n², b = 2*m*n, c = m² + n².",
             "Then a, b, and c are strictly positive; a² + b² = c²; a and b are coprime;",
             "a and c are coprime; b and c are coprime; a and c are odd, and b is even.",
             "status", "exit", "Prove every conclusion under the original assumptions.", last, ""]
    with closing(Sessions(tmp_path)) as store:
        inputs = iter([*lines, ":preview", "submit", "exit"])

        def read(prompt):
            if prompt.startswith("Submit"):
                assert not list(store.history())
                assert "\n".join(lines) in capsys.readouterr().out
            return next(inputs)

        monkeypatch.setattr("builtins.input", read)
        monkeypatch.setattr("atp_workbench.cli.notify", lambda home: None)
        monkeypatch.setattr("atp_workbench.cli.ensure_service", lambda home: None)
        interact(store, tmp_path)
        assert len(list(store.history())) == 1
        row = store.get()
        assert json.loads(row["request"])["spec"]["theorem"] == row["statement"] == "\n".join(lines)


def test_draft_cancel_edit_eof_and_total_byte_limit(monkeypatch, capsys):
    from atp_workbench.cli import draft

    def enter(lines):
        inputs = iter(lines)

        def read(prompt):
            try:
                return next(inputs)
            except StopIteration:
                raise EOFError

        monkeypatch.setattr("builtins.input", read)
        return draft()

    assert enter(["A", "", "exit", ":cancel"]) is None
    assert enter(["unfinished"]) is None
    assert enter(["a", ":preview", "cancel"]) is None
    assert enter(["α" * 4095, "β", ":preview", "edit", " revised", "::preview", ":preview",
                  "submit"])[0] == " revised\n:preview"
    assert "8192 UTF-8 bytes" in capsys.readouterr().out


def test_multiline_script_argument_reaches_coordinator_once(tmp_path):
    statement = "Prove the following claim.\n\nLet P be a proposition.\n\tP → P.\n"
    cmd = [sys.executable, "-m", "atp_workbench", "--home", str(tmp_path)]
    try:
        receipt = subprocess.check_output([*cmd, "submit", statement], text=True, timeout=15)
        assert "one cycle · zero research calls" in receipt
        settled = subprocess.check_output([*cmd, "wait", "--timeout", "15"], text=True, timeout=20)
        assert "Settled after one scripted reference cycle" in settled
        machine = json.loads(subprocess.check_output([*cmd, "evidence"], text=True))
        assert machine["literal_target"] == statement
        state = json.loads((tmp_path / "engine/omega/workflow.json").read_bytes())
        task, = state["tasks"].values()
        assert task["request"]["spec"]["theorem"] == statement
        with closing(Sessions(tmp_path)) as store:
            assert store.get()["deadline"] == task["request"]["expires_at"]
            assert task["request"]["timeout_seconds"] == managed_request(statement, None)["timeout_seconds"]
    finally:
        subprocess.run([*cmd, "shutdown"], check=True, timeout=15, capture_output=True)


def test_primitive_triple_preview_then_one_real_managed_task(tmp_path):
    import select
    statement = (
        "Prove the following claim.\n\n"
        "Let m and n be natural numbers with 0 < n < m, gcd(m,n) = 1, and exactly one of m,n even.\n"
        "Define a = m² - n², b = 2*m*n, c = m² + n².\n\n"
        "Then a, b, and c are strictly positive; a² + b² = c²; a and b are coprime; "
        "a and c are coprime; b and c are coprime; a and c are odd, and b is even.\n"
        "Prove every conclusion under the original assumptions.\nDerive and verify any supporting lemmas used."
    )
    cmd = [sys.executable, "-m", "atp_workbench", "--home", str(tmp_path)]
    terminal = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        terminal.stdin.write((statement + "\n:preview\n").encode())
        terminal.stdin.flush()
        preview = b""
        while b"Submit, Edit or Cancel? " not in preview:
            assert select.select([terminal.stdout], [], [], 5)[0], "terminal never reached confirmation"
            chunk = os.read(terminal.stdout.fileno(), 16384)
            assert chunk
            preview += chunk
        assert statement.encode() in preview
        with closing(Sessions(tmp_path)) as store:
            assert not list(store.history())
        assert not (tmp_path / "engine").exists()
        confirmed = time.time()
        terminal.communicate(b"Submit\nexit\n", timeout=10)
        result = subprocess.run([*cmd, "wait"], capture_output=True, text=True, timeout=20, check=True)
        assert "Settled after one scripted reference cycle" in result.stdout
        with closing(Sessions(tmp_path)) as store:
            assert len(list(store.history())) == 1
            row = store.get(1)
            assert json.loads(row["report"])["literal_target"] == row["statement"] == statement
            assert row["deadline"] >= confirmed + json.loads(row["request"])["timeout_seconds"]
        tasks = json.loads((tmp_path / "engine/omega/workflow.json").read_bytes())["tasks"]
        task, = tasks.values()
        assert task["request"]["spec"]["theorem"] == statement
    finally:
        if terminal.poll() is None:
            terminal.kill()
        terminal.wait(timeout=10)
        subprocess.run([*cmd, "shutdown"], check=True, timeout=15, capture_output=True)
