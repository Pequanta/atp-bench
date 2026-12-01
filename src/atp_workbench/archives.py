"""Inspect explicitly selected managed-run archives and separately supplied Lean checks."""
import json
from pathlib import Path
import re

from .archive_manifest import ArchiveFiles, CONTROL_ROLES, DEFAULT_NAME, LEGACY_PATHS, load_manifest

from .render import digest


def link_archive(store, number, path, manifest=None):
    directory = Path(path).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError("Choose an existing managed-run archive directory.")
    selected = Path(manifest).expanduser() if manifest is not None else directory / DEFAULT_NAME
    use_manifest = manifest is not None or selected.exists()
    if use_manifest:
        inventory = load_manifest(selected)
    else:
        inventory = {}
        for name in LEGACY_PATHS.values():
            file = directory / name
            inventory[name] = digest(file.read_bytes()) if file.is_file() else None
    store.link(number, directory, inventory, replace=use_manifest)


def axiom_check_matches(output, name):
    if not isinstance(output, str) or "sorryAx" in output:
        return False
    pattern = rf"'{re.escape(name)}' (?:does not depend on any axioms|depends on axioms: \[[^\[\]\r\n]+\])"
    return any(re.fullmatch(pattern, line.strip()) for line in output.splitlines())


def check_report_head(envelope, bundle, export_hash, files):
    revision, event_hash = bundle["head"]
    expected = {"revision": revision, "project_revision": revision, "event_hash": event_hash,
                "journal_hash": event_hash, "export_artifact": export_hash, "proof_id": bundle["proof_id"]}

    def check_fields(*sections):
        matched = set()
        for section in sections:
            if section is None:
                continue
            if not isinstance(section, dict):
                raise ValueError("malformed report head")
            for field, value in expected.items():
                observed = section.get(field)
                if observed is None:
                    continue
                if type(observed) is not type(value) or observed != value:
                    raise ValueError(f"report {field} differs from the linked export (reported {observed}, export {value})")
                if field != "proof_id":
                    matched.add(field)
        return matched

    final = envelope["final"]
    final_fields = check_fields(final, final.get("audit"), final.get("export"), final.get("evidence_references"))
    exported = envelope.get("export") or {}
    check_fields(envelope, envelope.get("status"), exported, exported.get("result"), envelope.get("evidence_references"))
    for section in (final, envelope):
        pointer = (section.get("evidence_references") or {}).get("export")
        if pointer is None:
            continue
        if isinstance(pointer, str) and pointer.startswith("sha256:"):
            if pointer != export_hash:
                raise ValueError("report export address differs from the linked export")
        else:
            report_path = files.directory / files.roles["task_report"]["path"]
            export_path = files.directory / files.roles["proof_export"]["path"]
            if not isinstance(pointer, str) or (report_path.parent / pointer).resolve() != export_path.resolve():
                raise ValueError("report export path differs from the linked export")
        if section is final:
            final_fields.add("export")
    if not final_fields:
        return (f"Independently recovered export at revision {revision}. "
                "The final report supplied no journal head or export address.")
    return f"Export at revision {revision}. Matched final report fields: " + ", ".join(sorted(final_fields)) + "."


def inspect_archive(directory, inventory, statement):
    from commit_gate.canon import content_hash
    from omegaclaw.coverage_probe import stages
    from omegaclaw.deployed_refinement import exported_service
    from omegaclaw.workbench_evidence import parent_attempt

    files = ArchiveFiles(directory, inventory)
    raw = files.read("proof_export")
    envelope = json.loads(files.read("task_report"))
    report = envelope["final"]
    bundle, service = exported_service(raw)
    proof = bundle["proof_id"]
    claim = service.view.node(proof + "/c-1").fields
    if (report["proof_id"] != proof or statement != claim["claim_text"]
            or (not report.get("literal_target_incomplete") and statement != report["literal_target"])):
        raise ValueError("managed archive target differs from the submitted theorem")
    export_hash = digest(raw)
    provenance = check_report_head(envelope, bundle, export_hash, files)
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
             f"Provider binding: {attempt['binding']} · proof export {export_hash}", provenance]
    if attempt["outcome"] in {"budget-exhausted", "stagnated"}:
        lines.append("The managed search returned unresolved.")
    if "receiver_log" in files.roles:
        try:
            log = files.read("receiver_log")
            if b"non-unwinding panic. aborting." in log and report.get("research_used") == 0 and not report.get("research"):
                lines.append("Archive records a receiver crash before research dispatch.")
        except (OSError, ValueError) as exc:
            lines.append(f"Receiver diagnostic unavailable: {exc}")
    if not any(files.roles.get(role, {}).get("sha256") for role in CONTROL_ROLES):
        return lines + ["Separate Lean control: no check supplied."]
    lines.append("Separate Lean control · separately supplied proof · author unknown")
    try:
        if not aligned:
            raise ValueError("target lacks accepted exact alignment")
        code = files.read("control_source")
        parent_name = declaration["lean_name"]
        name = inventory.get("control_declaration", parent_name)
        source_hash = digest(code)
        records = {}
        for role in ("compilation", "replay"):
            name_check = files.roles[role]["path"]
            record = json.loads(files.read(role))
            if (type(record["exit_code"]) is not int or record["exit_code"] != 0
                    or record["source_sha256"] != source_hash[7:] or
                    not axiom_check_matches(record["output"], name)):
                raise ValueError(f"{name_check} lacks a successful check for this source and declaration")
            if not all(isinstance(record.get(key), str) and record[key].strip() for key in ("lean", "mathlib")):
                raise ValueError(f"{name_check} lacks its Lean environment")
            records[role] = (record["lean"], record["mathlib"])
        if records["compilation"] != records["replay"]:
            raise ValueError("compilation and replay environment mismatch")
        lean, mathlib = records["replay"]
        environment_ref = service.view.node(target["run_id"]).fields.get("environment_evidence_artifact")
        if environment_ref:
            environment = json.loads(service.artifacts.get(environment_ref))
            version = environment["inputs"]["lean-toolchain"]["text"].strip().split(":v")[-1]
            if (environment["environment_hash"] != env or f"version {version}," not in lean
                    or environment["serving_release"]["mathlib_expected_pin"] != mathlib):
                raise ValueError("provider and control environment mismatch")
        lines.extend([f"Control declaration: {name}", f"Control source: {source_hash} · {lean} · Mathlib {mathlib}",
                      *(f"{role.capitalize()} record: {files.roles[role]['path']} · {files.roles[role]['sha256']}"
                        for role in ("compilation", "replay"))])
        lines.append(f"The compilation and replay records report success for {name}.")
        if not environment_ref:
            lines.append("The managed run lacks an environment check record for comparison.")
        elif "parent_check" not in files.roles:
            lines.append("Parent type binding unconfirmed. No kernel check at the original parent type was supplied.")
        else:
            from .control_check import check_inputs, verify_record
            record = json.loads(files.read("parent_check"))
            _, expected = check_inputs(service.artifacts.get(source), declaration, code, name, env, lean, mathlib,
                                       checker_source=record["checker_source"])
            verify_record(record, expected)
            lines.append(f"Compiled and replayed against {parent_name}.")
            lines.append(f"Original parent type checked by Lean kernel · {files.roles['parent_check']['sha256']}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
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
