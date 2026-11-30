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


def declaration_matches(code, name, lean_type):
    # These archives retain source and named axiom checks. Compare the complete
    # signature, permitting line wrapping and explicit parentheses on typed binders.
    if any(token in code for token in ('/-', '"', '`')):
        return False
    code = "\n".join(line.split("--", 1)[0] for line in code.splitlines())
    header = rf"^theorem[ \t]+{re.escape(name)}[ \t]*:[ \t]*(.*(?:\n[ \t]+.*)*)"
    matches = re.findall(header, code, flags=re.MULTILINE)
    if len(matches) != 1:
        return False
    if matches[0].startswith(lean_type + " :="):
        return True
    if re.search(r"\b(?:by|do|match|let|where|have|calc)\b", lean_type):
        return False  # These expressions can depend on Lean layout.

    def signature(text):
        text = " ".join(text.split())
        # Only remove grouping for an entire simple binder immediately followed
        # by a comma. Preserve parentheses in the type and the proposition body.
        binder = r"([∀∃]) \(([\w' ]+ : [\w.']+(?: → [\w.']+)*)\),"
        return re.sub(binder, r"\1 \2,", text)

    return signature(matches[0]).startswith(signature(lean_type) + " :=")


def inspect_archive(directory, inventory, statement):
    from commit_gate.canon import content_hash
    from omegaclaw.coverage_probe import stages
    from omegaclaw.deployed_refinement import exported_service
    from omegaclaw.workbench_evidence import parent_attempt

    files = ArchiveFiles(directory, inventory)
    raw = files.read("proof_export")
    report = json.loads(files.read("task_report"))["final"]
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
        if not declaration_matches(service.artifacts.get(source).decode(), parent_name, declaration["lean_type"]):
            raise ValueError("aligned source differs from the recorded declaration type")
        if not declaration_matches(code.decode(), name, declaration["lean_type"]):
            raise ValueError("control proposition differs from the aligned parent")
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
            lines.append(f"Compiled and replayed against {parent_name}.")
        else:
            lines.append(f"The compilation and replay records report success for {name}. "
                         "The managed run lacks an environment check record for comparison.")
        lines.extend([f"Control declaration: {name}", f"Control source: {source_hash} · {lean} · Mathlib {mathlib}",
                      *(f"{role.capitalize()} record: {files.roles[role]['path']} · {files.roles[role]['sha256']}"
                        for role in ("compilation", "replay"))])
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
