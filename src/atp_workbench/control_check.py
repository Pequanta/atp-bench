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
open Lean Meta

-- The signature ends in (h : P) -> True. Keep any parameters that Lean
-- generalized outside that binder, then take its already elaborated domain P.
def originalType? : Expr -> Option Expr
  | .forallE n dom body bi =>
    if body.isConstOf ``True then some dom
    else (originalType? body).map fun t => .forallE n dom t bi
  | _ => none

def controlAtTarget (control : Name) (target : Expr) : MetaM Expr := do
  let proof <- mkConstWithFreshMVarLevels control
  unless <- withTransparency .all <| isDefEq (<- inferType proof) target do
    throwError "The control type does not match the original parent type"
  instantiateMVars proof

def main (args : List String) : IO Unit := do
  let [sysroot, arg] := args | throw <| IO.userError "expected a sysroot and control name"
  let name := arg.toName
  let target := `atpWorkbenchOriginalTarget
  initSearchPath sysroot
  let env <- importModules #[{ module := `WorkbenchParent }, { module := `WorkbenchControl }] {}
  unless env.getModuleIdxFor? target == env.getModuleIdx? `WorkbenchParent &&
      env.getModuleIdxFor? name == env.getModuleIdx? `WorkbenchControl do
    throw <| IO.userError "unexpected declaration origin"
  let some (.thmInfo _) := env.find? name | throw <| IO.userError "control is not a theorem"
  let some (.thmInfo parent) := env.find? target | throw <| IO.userError "missing parent signature"
  -- Universes of the parent are rigid. Infer only the control instance.
  let some parentType := originalType? parent.type | throw <| IO.userError "invalid parent signature"
  let (proof, _, _) <- (controlAtTarget name parentType).toIO
    { fileName := "Check.lean", fileMap := FileMap.ofString "" } { env := env }
  let decl := Declaration.thmDecl {
    name := `atpWorkbenchBoundControl
    levelParams := parent.levelParams
    type := parentType
    value := proof }
  match env.addDecl {} decl with
  | .error _ => throw <| IO.userError "Lean kernel rejected the control at the original parent type"
  | .ok _ => IO.println "Lean kernel accepted the control at the original parent type"
"""
CHECKER_HASH = digest(CHECKER)
# Both earlier checkers compiled the parent as a Prop-valued definition.
# A saved receipt binds that module's bytes as well as the checker version.
DEFINITION_CHECKERS = {
    "sha256:e6982211baccbcc526aef3739fd2362fd7ff6d226579bd67ee38007669693a28",
    "sha256:a0ed1ff69fd728a73891a1774e34c6fa84b6ddf57dbaa442c9f5aa8dc1b1777f",
}
SUCCESS = "Lean kernel accepted the control at the original parent type"


def parent_module(source, name, lean_type, *, checker_source=CHECKER_HASH):
    # The intake exporter emits a single, terminal, statement-only theorem.
    # Keep its imports, local definitions, notation and open namespaces intact.
    ending = f"theorem {name} : {lean_type} := by\n  exact persistent_atp_pending_proof\n".encode()
    if not source.endswith(ending):
        raise ValueError("unsupported statement-only parent source")
    prefix = source[:-len(ending)]
    if prefix and not prefix.endswith(b"\n"):
        raise ValueError("unsupported parent declaration boundary")
    if checker_source == CHECKER_HASH:
        # A hypothesis keeps P in a theorem signature, including implicit term
        # and universe parameters. The body supplies only a proof of True.
        return prefix + f"theorem atpWorkbenchOriginalTarget (_ : {lean_type}) : _root_.True := _root_.True.intro\n".encode()
    if checker_source in DEFINITION_CHECKERS:
        return prefix + f"def atpWorkbenchOriginalTarget : Prop := {lean_type}\n".encode()
    raise ValueError("unrecognized parent type checker")


def check_inputs(parent, declaration, control, control_name, environment, lean, mathlib, *, checker_source=CHECKER_HASH):
    module = parent_module(parent, declaration["lean_name"], declaration["lean_type"], checker_source=checker_source)
    return module, {
        "format": "atp-workbench-kernel-control-v1",
        "parent_source": digest(parent), "parent_declaration": declaration["lean_name"],
        "control_source": digest(control), "control_declaration": control_name,
        "parent_module_source": digest(module), "checker_source": checker_source,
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
