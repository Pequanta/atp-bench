"""Read the exact terminal submission and proof export from the 18-step identity run."""
from contextlib import closing
import gzip
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from atp_workbench.cli import main
from atp_workbench.proof_views import proof_view
from atp_workbench.render import current_details, digest
from atp_workbench.sessions import Sessions
from omegaclaw.deployed_refinement import exported_service
from omegaclaw.export import referenced_artifacts
from omegaclaw import refinement_evidence


FIXTURE = Path(__file__).parent / "fixtures/mcts-identity"


@pytest.fixture
def admitted_run(tmp_path):
    saved = json.loads((FIXTURE / "submission.json").read_bytes())
    raw = gzip.decompress((FIXTURE / "export.json.gz").read_bytes())
    report, request = saved["report"], saved["request"]
    assert digest(raw) == report["export"]["export_artifact"]
    (tmp_path / "exports").mkdir()
    (tmp_path / "exports" / digest(raw)[7:]).write_bytes(raw)
    with closing(Sessions(tmp_path)) as store:
        with (patch("atp_workbench.sessions.time.time", return_value=request["expires_at"] - request["timeout_seconds"]),
              patch("atp_workbench.sessions.TIME_LIMIT", request["timeout_seconds"]),
              patch("atp_workbench.intake.TIME_LIMIT", request["timeout_seconds"])):
            row = store.submit(request["spec"]["theorem"], request_id=saved["request_id"], profile=saved["profile"])
        assert json.loads(row["request"]) == request
        store.record(1, report, "retained")
        store.acknowledged(1)
        details, error = current_details(tmp_path, store.get(1), report)
        assert error is None
        assert details["target"]["stopped_stage"] is None
        assert details["verified"]["kernel_root_type"] and details["verified"]["kernel_proof"]
    return saved, raw, details


def test_reopen_gate_admitted_mcts_parent_through_terminal(tmp_path, admitted_run, capsys, monkeypatch):
    saved, _, details = admitted_run
    args = ["--home", str(tmp_path)]
    for command in ("status", "wait"):
        assert main([*args, command, "1"]) == 0
        view = capsys.readouterr().out
        assert "Mathematical outcome: Lean-verified." in view
        if command == "wait":
            assert [line.split(" · ")[0] for line in view.splitlines() if line.startswith("Journal r")] == [
                f"Journal r{n}" for n in range(1, saved["report"]["revision"] + 1)]
    interactive = iter(["open 1", "show run evidence", "exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(interactive))
    assert main(args) == 0
    view = capsys.readouterr().out
    assert "18 of 100 steps" in view and "Proof journal revision: 9" in view
    assert "Independent replayer: omega-independent-replayer" in view
    assert "Verified parent declaration: forall_prop_self_imp" in view
    assert details["verified"]["certificate_hash"] in view and details["verified"]["receipt_artifact"] in view
    assert "Unverified." not in view
    assert main([*args, "evidence", "1"]) == 0
    assert json.loads(capsys.readouterr().out) == saved["report"]
    assert not (tmp_path / "engine").exists()


def test_proof_views_use_selected_theorem_and_validated_artifacts(tmp_path, admitted_run, capsys, monkeypatch):
    saved, raw, details = admitted_run
    args = ["--home", str(tmp_path)]
    _, service = exported_service(raw)
    proof = details["verified"]
    for part, key in (("lean", "source_artifact_hash"), ("replay", "receipt_artifact"), ("certificate", "certificate_hash")):
        assert main([*args, "show", part, "1"]) == 0
        output = capsys.readouterr().out
        artifact = service.artifacts.get(proof[key])
        if part == "lean":
            assert output.encode() == artifact
        else:
            assert json.loads(output) == json.loads(artifact)
            assert output.startswith("{\n  ")
    assert main([*args, "show", "trace"]) == 0
    trace = capsys.readouterr().out
    assert "⊢ ∀ (P : Prop), P → P\n  intro\n  ⊢ " in trace
    assert "simpa [Nat.Up]" in trace

    with closing(Sessions(tmp_path)) as store:
        store.submit("A second theorem.", profile=saved["profile"])
    assert main([*args, "show", "lean"]) == 1
    captured = capsys.readouterr()
    assert not captured.out and "Theorem #2 has no saved final report" in captured.err
    interactive = iter(["open 1", "show lean", "show trace", "show replay", "show certificate", "exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(interactive))
    assert main(args) == 0
    output = capsys.readouterr().out
    assert "theorem forall_prop_self_imp" in output and trace in output
    assert '"verification_cost": {' in output and '"proof_trace": {' in output

    (tmp_path / "exports" / digest(raw)[7:]).write_bytes(raw + b" ")
    assert main([*args, "show", "certificate", "1"]) == 1
    captured = capsys.readouterr()
    assert not captured.out and "Export content hash mismatch" in captured.err
    assert not (tmp_path / "engine").exists()


@pytest.mark.parametrize(("revision", "available", "missing"), [(3, "lean", "certificate"), (7, "trace", "replay")])
def test_proof_views_before_replay(tmp_path, admitted_run, revision, available, missing):
    saved, raw, _ = admitted_run
    bundle = json.loads(raw)
    bundle["events"] = bundle["events"][:revision]
    bundle["chain"] = bundle["chain"][:revision]
    bundle["head"] = bundle["chain"][-1][:2]
    blobs = bundle["artifacts"]
    refs = referenced_artifacts(bundle["events"], read=lambda ref: bytes.fromhex(blobs[ref]))
    bundle["artifacts"] = {ref: blobs[ref] for ref in refs}
    raw = json.dumps(bundle).encode()
    address = digest(raw)
    (tmp_path / "exports" / address[7:]).write_bytes(raw)
    report = dict(saved["report"], revision=revision, event_hash=bundle["head"][1], formal_verified=False,
                  export={"export_artifact": address})
    with closing(Sessions(tmp_path)) as store:
        store.record(1, report, "retained")
        assert "∀ (P : Prop), P → P" in proof_view(tmp_path, store.get(1), available)
        with pytest.raises(ValueError, match="was recorded for this theorem"):
            proof_view(tmp_path, store.get(1), missing)


@pytest.mark.parametrize(("kind", "path", "value"), [
    ("binding", ("request", "backend", "name"), "accepted-gnn"),
    ("binding", ("snapshot", "resolved", "backend"), "unknown"),
    ("binding", ("snapshot", "result", "run_id"), "another producer"),
    ("certificate", ("format",), "maths-ai-accepted-certificate-v1"),
    ("certificate", ("artifact", "statement", "expression"), "True"),
    ("certificate", ("artifact", "receipt", "environment"), "another environment"),
    ("certificate", ("run_id",), "another run"),
    ("certificate", ("source_artifact_hash",), "another source"),
    ("replay", ("source_artifact_hash",), "another source"),
    ("replay", ("certificate_hash",), "another certificate"),
    ("replay", ("backend",), "accepted-gnn"),
    ("replay", ("verification_cost", "axioms"), ["sorryAx"]),
])
def test_mcts_verification_requires_consistent_certificate_and_replay(kind, path, value, monkeypatch):
    raw = gzip.decompress((FIXTURE / "export.json.gz").read_bytes())
    bundle, service = exported_service(raw)
    proof = bundle["proof_id"]
    cert, = service.view.list_nodes(proof, "Certificate")
    replay, = service.view.list_nodes(proof, "LeanReplay")
    ref = {"certificate": cert.fields["artifact_hash"], "replay": replay.fields["receipt_artifact"],
           "binding": cert.fields["binding_artifact_hash"]}[kind]
    # Inject a semantic mismatch after hash verification to exercise the binding checks.
    original = refinement_evidence._artifact
    body = json.loads(original(service, ref))
    section = body
    for key in path[:-1]:
        section = section[key]
    section[path[-1]] = value
    monkeypatch.setattr(refinement_evidence, "_artifact",
                        lambda s, address: json.dumps(body).encode() if address == ref else original(s, address))
    with pytest.raises(ValueError):
        refinement_evidence.verified_claim(service, proof, proof + "/c-1")


@pytest.mark.parametrize("missing", ["PROVED_BY", "PRODUCED_CERTIFICATE", "REPLAYED_BY", "REPLAY_ENVIRONMENT"])
def test_mcts_certificate_needs_its_committed_parent_and_independent_replay_edges(monkeypatch, missing):
    raw = gzip.decompress((FIXTURE / "export.json.gz").read_bytes())
    bundle, service = exported_service(raw)
    edges = type(service.view).edges_from
    monkeypatch.setattr(type(service.view), "edges_from",
                        lambda view, node, role: [] if role == missing else edges(view, node, role))
    proof = bundle["proof_id"]
    with pytest.raises(ValueError):
        refinement_evidence.verified_claim(service, proof, proof + "/c-1")



def test_backend_hint_cannot_override_the_producing_run():
    raw = gzip.decompress((FIXTURE / "export.json.gz").read_bytes())
    bundle, service = exported_service(raw)
    proof = bundle["proof_id"]
    with pytest.raises(ValueError, match="expected backend differs from the bound producing run"):
        refinement_evidence.verified_claim(service, proof, proof + "/c-1", replay_backend="accepted-gnn")
