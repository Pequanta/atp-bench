"""Produce or inspect a separate Lean kernel check for an archived control."""
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from .render import digest


# The kernel checks a constant application directly. Elaboration of the control
# cannot resolve names in the parent or insert a coercion between propositions.
CHECKER = b"""import Lean
open Lean

def main (args : List String) : IO Unit := do
  let [sysroot, arg] := args | throw <| IO.userError "expected a sysroot and control name"
  let name := arg.toName
  let target := `atpWorkbenchOriginalTarget
  initSearchPath sysroot
  let env <- importModules #[{ module := `WorkbenchParent }, { module := `WorkbenchControl }] {}
  unless env.getModuleIdxFor? target == env.getModuleIdx? `WorkbenchParent &&
      env.getModuleIdxFor? name == env.getModuleIdx? `WorkbenchControl do
    throw <| IO.userError "unexpected declaration origin"
  let some (.thmInfo info) := env.find? name | throw <| IO.userError "control is not a theorem"
  let levels := info.levelParams.map Level.param
  let decl := Declaration.thmDecl {
    name := `atpWorkbenchBoundControl
    levelParams := info.levelParams
    type := mkConst target
    value := mkConst name levels }
  match env.addDecl {} decl with
  | .error _ => throw <| IO.userError "Lean kernel rejected the control at the original parent type"
  | .ok _ => IO.println "Lean kernel accepted the control at the original parent type"
"""
SUCCESS = "Lean kernel accepted the control at the original parent type"


def parent_module(source, name, lean_type):
    # The intake exporter emits a single, terminal, statement-only theorem.
    # Keep its imports, local definitions, notation and open namespaces intact.
    ending = f"theorem {name} : {lean_type} := by\n  exact persistent_atp_pending_proof\n".encode()
    if not source.endswith(ending):
        raise ValueError("unsupported statement-only parent source")
    prefix = source[:-len(ending)]
    if prefix and not prefix.endswith(b"\n"):
        raise ValueError("unsupported parent declaration boundary")
    return prefix + f"def atpWorkbenchOriginalTarget : Prop := {lean_type}\n".encode()


def check_inputs(parent, declaration, control, control_name, environment, lean, mathlib):
    module = parent_module(parent, declaration["lean_name"], declaration["lean_type"])
    return module, {
        "format": "atp-workbench-kernel-control-v1",
        "parent_source": digest(parent), "parent_declaration": declaration["lean_name"],
        "control_source": digest(control), "control_declaration": control_name,
        "parent_module_source": digest(module), "checker_source": digest(CHECKER),
        "environment_hash": environment, "lean": lean, "mathlib": mathlib,
    }


def verify_record(record, expected):
    if not isinstance(record, dict) or any(record.get(k) != v for k, v in expected.items()):
        raise ValueError("kernel check differs from the parent, control, checker or environment")
    for module in ("WorkbenchParent", "WorkbenchControl"):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", record.get("compiled_modules", {}).get(module, "")):
            raise ValueError("kernel check lacks its compiled module addresses")
    if type(record.get("exit_code")) is not int or record["exit_code"] != 0 or record.get("output") != SUCCESS:
        raise ValueError("kernel check did not accept the control at the original parent type")


def run_kernel_check(lean_binary, libraries, module, control, name):
    """Explicit offline qualification only. Archive inspection never calls Lean."""
    with TemporaryDirectory() as workspace:
        root = Path(workspace)
        env = {**os.environ, "LEAN_PATH": os.pathsep.join(map(str, [root, *libraries]))}

        def invoke(*args):
            proc = subprocess.run([lean_binary, *args], cwd=root, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, timeout=180)
            if proc.returncode:
                raise ValueError(proc.stdout.strip() or f"Lean exited {proc.returncode}")
            return proc.stdout.strip()

        modules = {}
        for stem, code in (("WorkbenchParent", module), ("WorkbenchControl", control)):
            (root / (stem + ".lean")).write_bytes(code)
            invoke("-o", stem + ".olean", stem + ".lean")
            modules[stem] = digest((root / (stem + ".olean")).read_bytes())
        (root / "Check.lean").write_bytes(CHECKER)
        output = invoke("--run", "Check.lean", invoke("--print-prefix"), name)
        if output != SUCCESS:
            raise ValueError(f"unexpected kernel output: {output}")
        return {"compiled_modules": modules, "exit_code": 0, "output": output}


def main():
    import argparse
    from omegaclaw.coverage_probe import stages
    from omegaclaw.deployed_refinement import exported_service
    from .archive_manifest import ArchiveFiles, load_manifest

    parser = argparse.ArgumentParser(description="Generate a parent-type check for a trusted Lean archive.")
    parser.add_argument("archive", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--lean", type=Path, required=True)
    parser.add_argument("--packages", type=Path, required=True, help="pinned Lake packages directory")
    args = parser.parse_args()
    manifest = load_manifest(args.manifest)
    files = ArchiveFiles(args.archive.resolve(), manifest)
    raw = files.read("proof_export")
    _, service = exported_service(raw)
    target = stages(raw)["target"]
    declaration = service.view.node(target["declaration_ids"][0]).fields
    run = service.view.node(target["run_id"]).fields
    control = files.read("control_source")
    name = manifest.get("control_declaration", declaration["lean_name"])
    lean = args.lean.resolve()
    version = subprocess.check_output([lean, "--version"], text=True).strip()
    packages = args.packages.resolve()
    pin = subprocess.check_output(["git", "-C", packages / "mathlib", "rev-parse", "HEAD"], text=True).strip()
    for role in ("compilation", "replay"):
        old = json.loads(files.read(role))
        if (version, pin) != (old["lean"], old["mathlib"]):
            raise ValueError("installed Lean or Mathlib differs from the archived environment")
    module, expected = check_inputs(service.artifacts.get(declaration["lean_source_artifact"]), declaration,
                                    control, name, run["environment_hash"], version, pin)
    record = {**expected, **run_kernel_check(lean, sorted(packages.glob("*/.lake/build/lib")), module, control, name)}
    verify_record(record, expected)
    print(json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
