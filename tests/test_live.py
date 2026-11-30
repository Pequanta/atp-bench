"""Admission checks plus opt-in qualification through the actual terminal entry point."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from atp_workbench.cli import main
from atp_workbench.omega_channel import saved_profile
from atp_workbench.render import current_details, profile_text
from atp_workbench.sessions import Sessions

APP = Path(__file__).resolve().parents[1]


def test_unconfigured_live_admits_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PERSISTENT_ATP_FORMAL_URL", raising=False)
    assert main(["--home", str(tmp_path), "--mode", "live", "submit", "True"]) == 1
    assert "PERSISTENT_ATP_FORMAL_URL is required" in capsys.readouterr().err
    with closing(Sessions(tmp_path)) as store:
        assert not list(store.history())
    assert not (tmp_path / "service.lock").exists()


def test_live_profile_uses_provider_evidence_and_ceiling(tmp_path, monkeypatch):
    from omegaclaw.formal_runtime import FormalWorkflow
    from omegaclaw.workbench_live import check_live, live_profile, restore_live
    from types import SimpleNamespace

    fixture = APP.parent / "fixtures/formal_v2/examples/01-capabilities.json"
    caps = json.loads(fixture.read_bytes())["response"]["body"]
    deployment = caps["deployments"].pop("mcts-example")
    deployment.update(deployment_id="mcts-source-aware", available=True,
                      environment_hash="sha256:" + "a" * 64, profile_config_hashes={"puct": "sha256:" + "b" * 64},
                      model={"tactic_model_artifact": "sha256:" + "c" * 64})
    caps["deployments"]["mcts-source-aware"] = deployment
    checked = []

    class Client:
        timeout = 10

        def formal_capabilities(self):
            return caps

        def verify_mcts_checkpoint(self, model):
            checked.append(model)

    for key, value in {"FORMAL_URL": "http://localhost:8000", "FORMAL_DEPLOYMENT": "mcts-source-aware",
                       "FORMAL_PROFILE": "puct", "FORMAL_TOKEN": "private-formal-token", "FORMAL_MAX_STEPS": "200",
                       "INTAKE_PROVIDER": "DeepSeek", "INTAKE_TOOLCHAIN": "leanprover/lean4:v4.10.0-rc1"}.items():
        monkeypatch.setenv("PERSISTENT_ATP_" + key, value)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "private-intake-key")
    monkeypatch.setattr(FormalWorkflow, "client", lambda self: Client())
    profile = live_profile()
    assert checked == [deployment["model"]]
    assert profile["formal"]["max_steps"] == deployment["profiles"]["puct"]["max_steps"]
    assert profile["formal"]["replay_steps"] == deployment["verification"]["max_steps"]
    with closing(Sessions(tmp_path)) as store:
        row = store.submit("∀ p : Prop, p → p", profile=profile, request_id="retry")
        request = json.loads(row["request"])
        assert request["workspace"] == "live" and request["expires_at"] == row["deadline"]
        assert "private-" not in row["profile"]
        monkeypatch.setenv("PERSISTENT_ATP_FORMAL_PROFILE", "another")
        original = saved_profile(store.get())
        assert original["binding"]["environment_hash"] == deployment["environment_hash"]
        assert "mcts-source-aware / puct" in profile_text(original, request)
        assert store.submit(row["statement"], request_id="retry")["request"] == row["request"]

    def storage(root, *, workspace, profile, formal_config, intake_config):
        assert (workspace, profile) == ("live", "production")
        return SimpleNamespace(formal=SimpleNamespace(config=formal_config), intake=SimpleNamespace(config=intake_config))

    monkeypatch.setattr("omegaclaw.service.OperationService", storage)
    restored = restore_live(tmp_path / "live", original)
    assert restored.formal.config.profile == "puct"
    assert json.loads(Path(restored.formal.config.formal_binding_path).read_bytes()) == original["binding"]
    deployment["environment_hash"] = "sha256:" + "d" * 64
    with pytest.raises(ValueError, match="differs from the pinned formal binding"):
        check_live(restored, original)


def assert_parent_admitted(checked, terminal_output):
    target = checked["target"]
    attempt = checked["attempt"]
    budget = attempt.get("budget", {})
    diagnostic = (
        f"Parent admission stopped at {target['stopped_stage']}. "
        f"Search disposition: {attempt.get('outcome', 'unobserved')} "
        f"({attempt.get('obstruction') or 'unknown termination'}). "
        f"Consumed {budget.get('consumed_steps', 'unknown')} of {budget.get('admitted_max_steps', 'unknown')} steps. "
        f"Parent certificates: {len(target['certificate_ids'])}. Independent replay records: {len(target['replay_ids'])}."
    )
    verified = checked.get("verified", {})
    assert verified.get("certificate_id") in target["certificate_ids"] and (
        verified.get("replay_id") in target["replay_ids"] and verified.get("receipt_artifact")
    ), diagnostic
    assert "Lean-verified" in terminal_output, terminal_output


def test_positive_gate_explains_stagnation():
    checked = {"attempt": {"outcome": "stagnated", "obstruction": "alternatives-exhausted",
                           "budget": {"consumed_steps": 33, "admitted_max_steps": 100}},
               "target": {"stopped_stage": "native-search", "certificate_ids": [], "replay_ids": []}}
    with pytest.raises(AssertionError, match=r"stagnated \(alternatives-exhausted\).*33 of 100.*certificates: 0.*replay records: 0"):
        assert_parent_admitted(checked, "")


@pytest.mark.skipif(os.environ.get("ATP_QUALIFY_LIVE") != "1", reason="requires provisioned live MCTS and intake")
@pytest.mark.parametrize(("statement", "expected"), [("For every proposition P, P implies P.", "verified"),
                                                     ("The proposition False holds.", "budget-exhausted")])
def test_live_mcts_qualification(tmp_path, statement, expected):
    cmd = [sys.executable, str(APP / "atp"), "--home", str(tmp_path)]
    env = {**os.environ, "PERSISTENT_ATP_FORMAL_DEPLOYMENT": "mcts-source-aware",
           "PERSISTENT_ATP_FORMAL_PROFILE": "puct"}
    if expected == "budget-exhausted":
        env["PERSISTENT_ATP_FORMAL_MAX_STEPS"] = "4"
    try:
        submitted = subprocess.run([*cmd, "--mode", "live", "submit", statement], env=env, capture_output=True,
                                   text=True, timeout=45)
        assert submitted.returncode == 0, submitted.stderr
        assert "mcts-source-aware / puct" in submitted.stdout
        waited = subprocess.run([*cmd, "wait", "1"], env=env, capture_output=True, text=True, timeout=290)
        assert waited.returncode == 0, waited.stdout + waited.stderr
        with closing(Sessions(tmp_path)) as store:
            row = store.get(1)
            final = json.loads(row["report"])
            checked, issue = current_details(tmp_path, row, final)
            assert not issue, issue
            assert final["execution_settled"] is True, waited.stdout
            pin = saved_profile(row)["binding"]
            attempt = checked["attempt"]
            if expected == "verified":
                assert_parent_admitted(checked, waited.stdout)
            else:
                assert attempt["outcome"] == expected and attempt["obstruction"]
                assert attempt["budget"]["consumed_steps"] == attempt["budget"]["admitted_max_steps"] == 4
                assert not checked.get("verified") and "4 of 4" in waited.stdout
            assert attempt.get("environment") == pin["environment_hash"], waited.stdout
    finally:
        subprocess.run([*cmd, "shutdown"], env=env, check=True, timeout=15, capture_output=True)


def test_live_host_hands_off_via_managed_coordinator_and_retains_export(tmp_path, monkeypatch):
    # Exercise the real adapter, coordinator, journal and report handoff locally.
    # Substitute only the production service construction; this is a delivery test.
    import time
    from omegaclaw.service import OperationService
    from atp_workbench.omega_channel import open_host
    from atp_workbench.service import process

    profile = {"mode": "live", "native_search": True, "independent_replay": True}
    monkeypatch.setattr("omegaclaw.workbench_live.restore_live",
                        lambda root, config: OperationService(root / "receiver", workspace="live"))
    with closing(Sessions(tmp_path)) as store, closing(open_host(tmp_path, profile)) as host:
        row = store.submit("For every proposition P, P implies P.", profile=profile)
        end = time.monotonic() + 15
        while not row["acknowledged"] and time.monotonic() < end:
            process(store, host, row)
            row = store.get(1)
            time.sleep(.03)
        assert row["acknowledged"]
        task, = host.adapter.state.snapshot()["tasks"].values()
        assert task["request"]["workspace"] == "live"
        assert task["request"]["expires_at"] == row["deadline"]
        final = json.loads(row["report"])
        assert set(host.service.store.proof_ids()) == {final["proof_id"]}
        assert (tmp_path / "exports" / final["export"]["export_artifact"][7:]).is_file()
