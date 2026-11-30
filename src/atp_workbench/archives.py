"""Inspect explicitly selected managed-run archives and separately supplied Lean checks."""
import json
from pathlib import Path

from .render import digest

EXPORT = "offline/proof-export.json"
REPORT = "inline/report.json"
LOG = "inline/receiver-diagnostic.log"
SOURCE = "control/PrimitiveTriple.lean"
CHECKS = ("control/compilation.json", "control/fresh-replay.json")


def link_archive(store, number, path):
    directory = Path(path).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError("Choose an existing managed-run archive directory.")
    inventory = {}
    for name in (EXPORT, REPORT, LOG, SOURCE, *CHECKS):
        file = directory / name
        inventory[name] = digest(file.read_bytes()) if file.is_file() else None
    store.link(number, directory, inventory)


def inspect_archive(directory, inventory, statement):
    from commit_gate.canon import content_hash
    from omegaclaw.coverage_probe import stages
    from omegaclaw.deployed_refinement import exported_service
    from omegaclaw.workbench_evidence import parent_attempt

    def read(name):
        raw = (directory / name).read_bytes()
        if digest(raw) != inventory.get(name):
            raise ValueError(f"linked artifact changed or was missing at link time: {name}")
        return raw

    raw = read(EXPORT)
    report = json.loads(read(REPORT))["final"]
    bundle, service = exported_service(raw)
    proof = bundle["proof_id"]
    claim = service.view.node(proof + "/c-1").fields
    if (report["proof_id"] != proof or statement != claim["claim_text"]
            or (not report.get("literal_target_incomplete") and statement != report["literal_target"])):
        raise ValueError("managed archive target differs from the submitted theorem")
    target = stages(raw)["target"]
    attempt = parent_attempt(service, target)
    if not attempt:
        raise ValueError("archive lacks a parent search binding")
    declaration = service.view.node(target["declaration_ids"][0]).fields
    source, env = attempt["source"], attempt["environment"]
    if (source != declaration["lean_source_artifact"] or env != attempt["provider"]["environment_hash"]
            or declaration["claim_id"] != target["claim_id"]):
        raise ValueError("archive declaration, source or environment mismatch")
    linked_alignments = {e.src_id for e in service.view.edges_to(target["claim_id"], "ALIGNS_CLAIM")}
    spec = json.loads(service.artifacts.get(claim["theorem_spec_artifact"]))
    aligned = False
    for link in service.view.edges_to(target["declaration_ids"][0], "ALIGNS_DECLARATION"):
        if link.src_id not in linked_alignments:
            continue
        alignment = service.view.node(link.src_id).fields
        review = json.loads(service.artifacts.get(alignment["report_artifact"]))
        criteria = review["review"]["criteria"]
        if (alignment["lifecycle"] == "reviewed" and alignment["verdict"] == "aligned"
                and alignment["statement_hash"] == claim["literal_target_hash"]
                and alignment["source_hash"] == review["source_hash"] == source
                and review["environment_hash"] == env and review["spec_hash"] == content_hash(spec)
                and review["review"]["verdict"] == "aligned" and criteria["relation"] == "exact"
                and criteria["selected_definitions_match"] is True and criteria["implication_to_target_explicit"] is True):
            aligned = True
            break
    budget = attempt["budget"]
    lines = [f"External managed task {report['task_id']} · proof {proof}",
             f"Parent target: {declaration['lean_name']} · literal statement {digest(statement.encode())}",
             "Exact alignment accepted." if aligned else "Exact alignment unconfirmed.",
             f"Search: {attempt['provider']['deployment_id']} / {attempt['provider']['profile']} · "
             f"{budget.get('consumed_steps', 'unknown')} of {budget.get('admitted_max_steps', 'unknown')} steps · "
             f"{attempt['outcome']} ({attempt['obstruction']}).",
             f"Search actor: {attempt['author'] or 'unknown'} · source {source} · environment {env}",
             f"Provider binding: {attempt['binding']} · proof export {digest(raw)}"]
    if attempt["outcome"] == "budget-exhausted":
        lines.append("The managed search returned unresolved.")
    try:
        log = read(LOG)
        if b"non-unwinding panic. aborting." in log and report.get("research_used") == 0 and not report.get("research"):
            lines.append("Archive records a receiver crash before research dispatch.")
    except (OSError, ValueError) as exc:
        lines.append(f"Receiver diagnostic unavailable: {exc}")
    if inventory.get(SOURCE) is None and not any(inventory.get(k) for k in CHECKS):
        return lines + ["Separate Lean control: no check supplied."]
    lines.append("Separate Lean control · separately supplied proof · author unknown")
    try:
        if not aligned:
            raise ValueError("target lacks accepted exact alignment")
        environment_ref = service.view.node(target["run_id"]).fields["environment_evidence_artifact"]
        environment = json.loads(service.artifacts.get(environment_ref))
        if environment["environment_hash"] != env:
            raise ValueError("provider environment mismatch")
        code = read(SOURCE)
        name = declaration["lean_name"]
        # This archive format records one full, single-line declaration and Lean's
        # axiom audit by name. Check the complete declaration before crediting the control.
        signature = "theorem " + name + " : " + declaration["lean_type"] + " := "
        # The original control format has no elaborated-type field in its receipts.
        # Accept its simple auditable source form only. Complex Lean syntax needs
        # a check record that binds the elaborated declaration type explicitly.
        parent_source = service.artifacts.get(source).decode()
        if not any(line.startswith(signature) for line in parent_source.splitlines()):
            raise ValueError("aligned source differs from the recorded declaration type")
        code_text = code.decode()
        if any(token in code_text for token in ('/-', '"', '`')):
            raise ValueError("control source needs an elaborated declaration binding")
        commands = [line.split("--", 1)[0].strip() for line in code_text.splitlines()]
        declarations = [line for line in commands if line.startswith("theorem " + name + " ")]
        if len(declarations) != 1 or not declarations[0].startswith(signature):
            raise ValueError("control proposition differs from the aligned parent")
        version = environment["inputs"]["lean-toolchain"]["text"].strip().split(":v")[-1]
        mathlib = environment["serving_release"]["mathlib_expected_pin"]
        for name_check in CHECKS:
            record = json.loads(read(name_check))
            if (type(record["exit_code"]) is not int or record["exit_code"] != 0
                    or record["source_sha256"] != digest(code)[7:] or
                    f"'{name}' depends on axioms:" not in record["output"] or "sorryAx" in record["output"]):
                raise ValueError(f"{name_check} lacks a successful check for this source and declaration")
            if record["mathlib"] != mathlib or f"version {version}," not in record["lean"]:
                raise ValueError(f"{name_check} environment mismatch")
        lines.extend([f"Compiled and replayed against {declaration['lean_name']}.",
                      f"Control source: {digest(code)} · Lean {version} · Mathlib {mathlib}",
                      *(f"{name_check}: {inventory[name_check]}" for name_check in CHECKS)])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        lines.append(f"Control check unconfirmed: {exc}")
    return lines


def linked_records(store, row):
    lines = []
    for link in store.links(row["number"]):
        lines.extend(["", f"Linked archive · {link['directory']}"])
        try:
            lines.extend(inspect_archive(Path(link["directory"]), json.loads(link["inventory"]), row["statement"]))
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
            lines.append(f"External evidence unconfirmed: {exc}")
    return lines
