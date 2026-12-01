import json
import os
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3

import pytest

from atp_workbench.archives import link_archive
from atp_workbench.render import evidence, outcome, readable_evidence, summary
from atp_workbench.sessions import Sessions


def test_settlement_unknown_unbound_verification_and_missing_link(tmp_path):
    with closing(Sessions(tmp_path)) as store:
        row = store.submit("True")
        store.record(row["number"], {"execution_settled": None, "formal_verified": True}, "receipt")
        link_archive(store, row["number"], tmp_path)
        row = store.get()
        assert "Execution: Settlement unknown." in summary(row, tmp_path)
        view = readable_evidence(store, row)
        assert "Lean-verified" not in view
        assert "External evidence unconfirmed" in view and "proof-export.json" in view
        assert json.loads(evidence(row)) == {"execution_settled": None, "formal_verified": True}


def test_distinct_search_and_witness_outcomes():
    profile = {"mode": "live"}
    exhausted = {"attempt": {"outcome": "budget-exhausted", "budget": {"consumed_steps": 8, "admitted_max_steps": 8},
                             "obstruction": "step-budget"}}
    assert "8 of 8" in outcome(profile, exhausted)
    assert "Awaiting accepted independent Lean replay" in outcome(profile, {"target": {"stopped_stage": "replay"}})


@pytest.fixture
def runs():
    root = os.environ.get("ATP_BENCHMARK_RUNS")
    if not root:
        pytest.skip("set ATP_BENCHMARK_RUNS to the retained benchmark directory")
    return Path(root)


def test_saved_benchmark_has_three_independent_records(tmp_path, runs):
    original = runs / "workbench-primitive-triple-20261201/workspace"
    with closing(sqlite3.connect(original.joinpath("workbench.sqlite3").as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(tmp_path / "workbench.sqlite3")) as dst:
            src.backup(dst)
    shutil.copytree(original / "engine/receiver/artifacts", tmp_path / "engine/receiver/artifacts")
    archive = runs / "primitive-triple-mcts-20261130"
    with closing(Sessions(tmp_path)) as store:
        row = store.get(1)
        machine = evidence(row)
        assert "External managed task" not in readable_evidence(store, row)
        link_archive(store, 1, archive)
        view = readable_evidence(store, row)
        assert view.index("Current workbench") < view.index("External managed task") < view.index("Separate Lean control")
        for phrase in ("Settled after one scripted", "Provisional.", "pending review", "no review action",
                       "Exact alignment accepted", "144 of 144", "receiver crash before research dispatch",
                       "Parent type binding unconfirmed", "Independently recovered export at revision 7", "author unknown"):
            assert phrase in view
        assert "Compiled and replayed against" not in view
        assert evidence(store.get(1)) == machine
        second = store.submit(row["statement"] + " Different conclusion.")
        link_archive(store, second["number"], archive)
        assert "target differs" in readable_evidence(store, second)


def test_verified_parent_requires_current_bound_replay(runs):
    from omegaclaw.deployed_refinement import exported_service
    from omegaclaw.workbench_evidence import inspect_export
    path = runs / "dockerization-live-verified"
    raw = (path / "proof-export.json").read_bytes()
    final = json.loads((path / "report.json").read_bytes())["final"]
    bundle, service = exported_service(raw)
    proof = bundle["proof_id"]
    claim = service.view.node(proof + "/c-1")
    spec = json.loads(service.artifacts.get(claim.fields["theorem_spec_artifact"]))
    env = service.view.list_nodes(proof, "FormalRun")[0].fields["environment_hash"]
    profile = {"mode": "live", "native_search": True, "independent_replay": True, "binding": {"environment_hash": env}}
    checked = inspect_export(raw, final, spec, profile)
    assert "Lean-verified" in outcome(profile, checked)
    assert checked["verified"]["receipt_artifact"]
    with pytest.raises(ValueError, match="provider binding"):
        inspect_export(raw, final, spec, {**profile, "binding": {"environment_hash": "wrong"}})
    with pytest.raises(ValueError, match="theorem"):
        inspect_export(raw, final, {**spec, "theorem": "True"}, profile)


def test_archive_reports_control_environment_mismatch_and_missing_artifact(tmp_path, runs):
    archive = runs / "primitive-triple-mcts-20261130"
    linked = tmp_path / "archive"
    linked.mkdir()
    for name in ("inline", "offline"):
        (linked / name).symlink_to(archive / name, target_is_directory=True)
    shutil.copytree(archive / "control", linked / "control")
    receipt = linked / "control/fresh-replay.json"
    data = json.loads(receipt.read_bytes())
    data["mathlib"] = "different-revision"
    receipt.write_text(json.dumps(data))
    statement = json.loads((archive / "inline/theorem-spec-input.json").read_bytes())["theorem"]
    with closing(Sessions(tmp_path)) as store:
        row = store.submit(statement)
        link_archive(store, row["number"], linked)
        view = readable_evidence(store, row)
        assert "environment mismatch" in view and "Compiled and replayed" not in view
        assert "managed search returned unresolved" in view
        receipt.unlink()
        assert "No such file" in readable_evidence(store, row)


def test_alternatives_exhausted_with_budget_remaining():
    checked = {"attempt": {"outcome": "stagnated", "obstruction": "alternatives-exhausted",
                           "budget": {"consumed_steps": 33, "admitted_max_steps": 100}},
               "target": {"stopped_stage": "native-search", "certificate_ids": []}}
    assert outcome({"mode": "live"}, checked) == (
        "Search exhausted its proposed alternatives after 33 of 100 steps. No proof witness was produced.")
    checked["attempt"]["obstruction"] = "stagnation"
    assert "Search stagnated after 33 of 100 steps" in outcome({"mode": "live"}, checked)
    assert "alternatives" not in outcome({"mode": "live"}, checked)


@pytest.mark.parametrize("output", ["'wb_identity' does not depend on any axioms",
                                    "'wb_identity' depends on axioms: [propext, Quot.sound]"])
def test_lean_axiom_audit_requires_the_complete_named_result(output):
    from atp_workbench.archives import axiom_check_matches
    assert axiom_check_matches(output + "\n", "wb_identity")
    assert not axiom_check_matches(output, "identity")
    assert not axiom_check_matches(output.replace("wb_identity", "wb_identity_other"), "wb_identity")
    assert not axiom_check_matches("warning: " + output, "wb_identity")
    assert not axiom_check_matches(output + " (unconfirmed)", "wb_identity")
    assert not axiom_check_matches("'wb_identity' depends on axioms: [sorryAx]", "wb_identity")


MANIFESTS = Path(__file__).resolve().parents[1] / "examples/archives"


@pytest.mark.parametrize(("archive_name", "control"), [
    ("primitive-triple-mcts-20261130", "claim_pythagorean_triple_coprime_parity"),
    ("fe-managed-mcts-20261130", "real_functional_equation_identity"),
])
def test_manifest_archives_through_terminal(tmp_path, runs, archive_name, control, capsys):
    from atp_workbench.cli import main
    directory = runs / archive_name
    manifest = MANIFESTS / (archive_name + ".json")
    roles = json.loads(manifest.read_bytes())["artifacts"]
    final = json.loads((directory / roles["task_report"]["path"]).read_bytes())["final"]
    with closing(Sessions(tmp_path)) as store:
        store.submit(final["literal_target"])
    assert main(["--home", str(tmp_path), "link-evidence", "1", str(directory), "--manifest", str(manifest)]) == 0
    view = capsys.readouterr().out
    assert f"External managed task {final['task_id']} · proof {final['proof_id']}" in view
    assert "Exact alignment accepted." in view and "144 of 144" in view
    assert "managed search returned unresolved" in view
    assert "Compiled and replayed against" in view and "Control declaration: " + control + "\n" in view
    for role in ("compilation", "replay"):
        assert roles[role]["sha256"] in view and roles[role]["path"] in view
    assert roles["parent_check"]["sha256"] in view
    if archive_name.startswith("primitive-triple"):
        assert "Independently recovered export at revision 7" in view
    else:
        assert "Export at revision 9. Matched final report fields" in view
    assert "diagnostic unavailable" not in view
    assert not (tmp_path / "engine").exists()
    with closing(Sessions(tmp_path)) as store:
        row = store.get(1)
        assert row["phase"] == "queued" and row["report"] is None
        assert readable_evidence(store, row) in view


def test_manifest_roles_pin_contents_across_reopen(tmp_path):
    from atp_workbench.render import digest
    directory = tmp_path / "input"
    directory.mkdir()
    manifest_path = directory / "workbench-archive.json"
    roles = {"proof_export": {"path": "nonstandard.export", "sha256": digest(b"expected")},
             "task_report": {"path": "final.json", "sha256": digest(b"report")}}
    manifest = {"format": "atp-workbench-archive-v1", "artifacts": roles}
    manifest_path.write_text(json.dumps(manifest))
    (directory / "nonstandard.export").write_bytes(b"different")
    with closing(Sessions(tmp_path)) as store:
        row = store.submit("True")
        link_archive(store, row["number"], directory)
    roles["proof_export"]["sha256"] = digest(b"different")
    manifest_path.write_text(json.dumps(manifest))
    with closing(Sessions(tmp_path)) as store:
        assert "Content hash mismatch for proof_export" in readable_evidence(store, store.get(1))
        roles["proof_export"]["path"] = "../file"
        manifest_path.write_text(json.dumps(manifest))
        with pytest.raises(ValueError, match="inside the archive"):
            link_archive(store, 1, directory)


def test_axiom_free_control_is_bound_in_both_receipts(tmp_path, runs):
    from atp_workbench.render import digest

    archive = tmp_path / "external"
    archive.mkdir()
    manifest = {"format": "atp-workbench-archive-v1", "control_declaration": "wb_identity", "artifacts": {}}

    def artifact(role, filename, raw):
        (archive / filename).write_bytes(raw)
        manifest["artifacts"][role] = {"path": filename, "sha256": digest(raw)}

    retained = runs / "dockerization-live-verified"
    artifact("task_report", "report.json", (retained / "report.json").read_bytes())
    artifact("proof_export", "export.json", (retained / "proof-export.json").read_bytes())
    statement = json.loads((archive / "report.json").read_bytes())["final"]["literal_target"]
    source = "theorem wb_identity : ∀ (P : Prop), P → P := fun _ h => h\n#print axioms wb_identity\n".encode()
    artifact("control_source", "Identity.lean", source)
    receipt = {"lean": "Lean (version 4.10.0-rc1, x86_64-unknown-linux-gnu, commit 3b58e0649156, Release)",
               "mathlib": "29dcec074de168ac2bf835a77ef68bbe069194c5", "source_sha256": digest(source)[7:],
               "exit_code": 0, "output": "'wb_identity' does not depend on any axioms\n"}
    for role in ("compilation", "replay"):
        artifact(role, role + ".json", json.dumps(receipt).encode())
    manifest_path = archive / "workbench-archive.json"
    with closing(Sessions(tmp_path)) as store:
        row = store.submit(statement)
        manifest_path.write_text(json.dumps(manifest))
        link_archive(store, row["number"], archive)
        view = readable_evidence(store, row)
        assert "compilation and replay records report success for wb_identity" in view
        assert "lacks an environment check record" in view
        receipt["output"] = "'other' does not depend on any axioms\n"
        artifact("replay", "replay.json", json.dumps(receipt).encode())
        manifest_path.write_text(json.dumps(manifest))
        link_archive(store, row["number"], archive, manifest_path)
        view = readable_evidence(store, row)
        assert "replay.json lacks a successful check for this source and declaration" in view
        assert "records report success" not in view


@pytest.mark.parametrize(("location", "field", "wrong"), [
    (("final",), "revision", 8), (("final", "audit"), "event_hash", "sha256:" + "f" * 64),
    (("final", "export"), "export_artifact", "sha256:" + "f" * 64),
    (("export",), "project_revision", 8), (("export", "result"), "revision", 8),
    (("final", "evidence_references"), "export_artifact", "sha256:" + "f" * 64),
    (("evidence_references",), "export", "another-export.json"),
])
def test_archive_rejects_conflicting_report_pointers(tmp_path, runs, location, field, wrong):
    from atp_workbench.archives import inspect_archive
    from atp_workbench.render import digest

    archive = "fe-managed-mcts-20261130"
    manifest = json.loads((MANIFESTS / (archive + ".json")).read_bytes())
    roles = manifest["artifacts"]
    for role in ("proof_export", "task_report"):
        path = Path(roles[role]["path"])
        (tmp_path / path).parent.mkdir(exist_ok=True)
        shutil.copyfile(runs / archive / path, tmp_path / path)
    path = tmp_path / roles["task_report"]["path"]
    envelope = json.loads(path.read_bytes())
    section = envelope
    for part in location:
        section = section[part]
    section[field] = wrong
    path.write_text(json.dumps(envelope))
    roles["task_report"]["sha256"] = digest(path.read_bytes())
    with pytest.raises(ValueError, match="differs from the linked export"):
        inspect_archive(tmp_path, manifest, envelope["final"]["literal_target"])


def test_archive_rejects_kernel_receipt_for_another_control(runs):
    from atp_workbench.archive_manifest import record_bytes
    from atp_workbench.archives import inspect_archive
    from atp_workbench.render import digest

    archive = "fe-managed-mcts-20261130"
    manifest = json.loads((MANIFESTS / (archive + ".json")).read_bytes())
    directory = runs / archive
    roles = manifest["artifacts"]
    statement = json.loads((directory / roles["task_report"]["path"]).read_bytes())["final"]["literal_target"]
    record = roles["parent_check"]["record"]
    record["control_source"] = "sha256:" + "1" * 64
    roles["parent_check"]["sha256"] = digest(record_bytes(record))
    view = "\n".join(inspect_archive(directory, manifest, statement))
    assert "kernel check differs from the parent, control, checker or environment" in view
    assert "Compiled and replayed against" not in view
    assert "managed search returned unresolved" in view


@pytest.fixture
def pinned_lean():
    installed = Path.home() / ".elan/toolchains/leanprover--lean4---v4.10.0-rc1/bin/lean"
    lean = Path(os.environ.get("ATP_TEST_LEAN", installed))
    if not lean.is_file():
        pytest.skip("set ATP_TEST_LEAN to exercise the pinned Lean kernel")
    return lean


def test_kernel_checks_the_original_carrier_type(pinned_lean):
    from atp_workbench.control_check import check_inputs, run_kernel_check, verify_record

    target = "∀ x : Carrier, x = x"
    declaration = {"lean_name": "parent", "lean_type": target}
    parent = ("namespace First\nabbrev Carrier := Nat\nend First\nopen First\n"
              f"theorem parent : {target} := by\n  exact persistent_atp_pending_proof\n").encode()

    def source(carrier):
        return (f"namespace Second\nabbrev Carrier := {carrier}\nend Second\nopen Second\n"
                f"theorem carrierRefl : {target} := fun _ => rfl\n").encode()

    control = source("Nat")
    module, expected = check_inputs(parent, declaration, control, "carrierRefl", "env", "lean", "mathlib")
    record = {**expected, **run_kernel_check(pinned_lean, [], module, control, "carrierRefl")}
    verify_record(record, expected)
    different_control = source("Int")
    _, different = check_inputs(parent, declaration, different_control, "carrierRefl", "env", "lean", "mathlib")
    with pytest.raises(ValueError, match="kernel check differs"):
        verify_record(record, different)
    with pytest.raises(ValueError, match="original parent type"):
        run_kernel_check(pinned_lean, [], module, different_control, "carrierRefl")


def test_partial_report_head_checks_each_available_field(tmp_path):
    from atp_workbench.archives import check_report_head
    from atp_workbench.archive_manifest import ArchiveFiles

    address = "sha256:" + "3" * 64
    files = ArchiveFiles(tmp_path, {})
    bundle = {"proof_id": "p", "head": [9, "sha256:" + "a" * 64]}
    report = {"final": {"proof_id": "p", "revision": None, "event_hash": None}}
    assert "Independently recovered export at revision 9" in check_report_head(report, bundle, address, files)
    report["final"]["evidence_references"] = {"export": address}
    assert "Matched final report fields: export." in check_report_head(report, bundle, address, files)
    report["final"]["revision"] = 8
    with pytest.raises(ValueError, match="report revision differs"):
        check_report_head(report, bundle, address, files)


@pytest.mark.parametrize(("parent_type", "control_header", "proof", "compatible"), [
    ("∀ (α : Type u) (x : α), x = x",
     "archiveRefl.{w} : ∀ (α : Type w) (x : α), x = x", "fun _ _ => rfl", True),
    ("∀ (α : Type _) (x : α), x = x",
     "archiveRefl : ∀ (α : Type _) (x : α), x = x", "fun _ _ => rfl", True),
    ("∀ (x : α), x = x",
     "archiveRefl : ∀ {T : Sort u} (x : T), x = x", "fun _ => rfl", True),
    ("∀ (α : Type u) (β : Type v) (x : α) (y : β), x = x ∧ y = y",
     "archiveRefl.{b,a} : ∀ (α : Type a) (β : Type b) (x : α) (y : β), x = x ∧ y = y",
     "fun _ _ _ _ => ⟨rfl, rfl⟩", True),
    ("∀ (α : Type u) (x : α), x = x",
     "archiveRefl : ∀ (α : Type) (x : α), x = x", "fun _ _ => rfl", False),
    ("∀ (α : Type _) (x : α), x = x",
     "archiveRefl : ∀ (α : Type) (x : α), x = x", "fun _ _ => rfl", False),
])
def test_kernel_checks_the_full_universe_polymorphic_parent(pinned_lean, parent_type, control_header, proof, compatible):
    from types import SimpleNamespace
    from omegaclaw.intake_runtime import IntakeConfig, IntakeWorkflow
    from atp_workbench.control_check import check_inputs, run_kernel_check, verify_record

    intake = IntakeWorkflow(None, IntakeConfig("DeepSeek", "leanprover/lean4:v4.10.0-rc1"))
    parent = intake._source(SimpleNamespace(lean_name="parent", lean_type=parent_type, universe_level=None))
    assert parent.startswith(b"import Init\n\ntheorem parent : ")
    control = f"theorem {control_header} := {proof}\n".encode()
    module, expected = check_inputs(parent, {"lean_name": "parent", "lean_type": parent_type},
                                    control, "archiveRefl", "env", "lean", "mathlib")
    if compatible:
        record = {**expected, **run_kernel_check(pinned_lean, [], module, control, "archiveRefl")}
        verify_record(record, expected)
        with pytest.raises(ValueError, match="checker"):
            verify_record({**record, "checker_source": "sha256:" + "1" * 64}, expected)
    else:
        with pytest.raises(ValueError, match="original parent type"):
            run_kernel_check(pinned_lean, [], module, control, "archiveRefl")


def test_archive_checks_the_parent_module_compiled_by_the_recorded_checker(runs):
    from atp_workbench.archive_manifest import record_bytes
    from atp_workbench.archives import inspect_archive
    from atp_workbench.control_check import CHECKER_HASH
    from atp_workbench.render import digest

    archive = "fe-managed-mcts-20261130"
    directory = runs / archive
    manifest = json.loads((MANIFESTS / (archive + ".json")).read_bytes())
    roles = manifest["artifacts"]
    statement = json.loads((directory / roles["task_report"]["path"]).read_bytes())["final"]["literal_target"]
    role = roles["parent_check"]
    record = role["record"]
    assert "Compiled and replayed against" in "\n".join(inspect_archive(directory, manifest, statement))
    record["checker_source"] = CHECKER_HASH
    role["sha256"] = digest(record_bytes(record))
    view = "\n".join(inspect_archive(directory, manifest, statement))
    assert "kernel check differs" in view and "Compiled and replayed against" not in view
