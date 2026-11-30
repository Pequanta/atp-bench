"""Read the exact terminal submission and proof export from the 18-step identity run."""
from contextlib import closing
import gzip
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from atp_workbench.cli import main
from atp_workbench.render import current_details, digest
from atp_workbench.sessions import Sessions
from omegaclaw.deployed_refinement import exported_service
from omegaclaw import refinement_evidence


FIXTURE = Path(__file__).parent / "fixtures/mcts-identity"


def test_reopen_gate_admitted_mcts_parent_through_terminal(tmp_path, capsys, monkeypatch):
    saved = json.loads((FIXTURE / "submission.json").read_bytes())
    raw = gzip.decompress((FIXTURE / "export.json.gz").read_bytes())
    report, request = saved["report"], saved["request"]
    assert digest(raw) == report["export"]["export_artifact"]
    (tmp_path / "exports").mkdir()
    (tmp_path / "exports" / digest(raw)[7:]).write_bytes(raw)
    with closing(Sessions(tmp_path)) as store:
        with patch("atp_workbench.sessions.time.time", return_value=request["expires_at"] - request["timeout_seconds"]):
            row = store.submit(request["spec"]["theorem"], request_id=saved["request_id"], profile=saved["profile"])
        assert json.loads(row["request"]) == request
        store.record(1, report, "retained")
        store.acknowledged(1)
        details, error = current_details(tmp_path, store.get(1), report)
        assert error is None
        assert details["target"]["stopped_stage"] is None
        assert details["verified"]["kernel_root_type"] and details["verified"]["kernel_proof"]
    args = ["--home", str(tmp_path)]
    for command in ("status", "wait"):
        assert main([*args, command, "1"]) == 0
        assert "Mathematical outcome: Lean-verified." in capsys.readouterr().out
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
    assert json.loads(capsys.readouterr().out) == report
    assert not (tmp_path / "engine").exists()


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
