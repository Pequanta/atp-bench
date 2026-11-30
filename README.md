# ATP Workbench

ATP Workbench accepts theorems in a terminal and retains the request, deadline and receiver report across sessions. The default scripted reference engine runs locally without credentials. Live mode uses a provisioned production receiver runtime and formal provider.

## Submit and inspect

From this branch, run the source launcher with the engine's Python 3.11+ environment. An installed build exposes the same commands as `atp`. The POSIX service uses SQLite, a file lock and a private named pipe.

```sh
python atp-workbench/atp
```

Paste the statement, then enter `:preview` on its own line. A blank line is part of the theorem. The preview shows the entire draft and its execution profile.

```text
> Prove the following claim.
… For every proposition P,
… P implies P.
… :preview
Draft preview
Prove the following claim.
For every proposition P,
P implies P.
Scripted reference · one cycle · zero research calls · four-minute deadline · native search and Lean replay unavailable.
Submit, Edit or Cancel? Submit
Saved as theorem #1. Scripted reference · one cycle · zero research calls · four-minute deadline · native search and Lean replay unavailable.
```

**Edit** lets you enter a replacement draft. **Cancel**, `:cancel` during entry, and end of input discard the draft. Type `draft` before a statement whose first line is a terminal command. Double a leading colon to enter a literal draft command. The full statement can contain up to 8,192 UTF-8 bytes. Confirmation starts the deadline. Scripts can pass the entire text, including embedded newlines, as one argument to `atp submit`.

Use `list` and `open 1` to select a task. `status` shows execution, mathematical outcome and review. `show submitted statement` and `show run evidence` inspect the selected task. A pending review is visible in the terminal. The receiver currently provides no version-bound answer-and-resume action for this workflow.

`atp evidence 1` prints the receiver's original final report as JSON. `atp wait 1` returns 0 when it receives a final report, including an unresolved result, 2 when its observation timeout expires, and 1 on a terminal failure without a report. Status, history and evidence inspection read saved state. Use `wait` or `serve` to resume a stopped worker with outstanding work.

## Link a managed-run archive

From the workbench project directory, supply the archive directory and its manifest. The example manifests pin the retained November 30 artifacts byte for byte.

```sh
atp link-evidence 1 /path/to/primitive-triple-mcts-20261130 --manifest examples/archives/primitive-triple-mcts-20261130.json
atp link-evidence 2 /path/to/fe-managed-mcts-20261130 --manifest examples/archives/fe-managed-mcts-20261130.json
```

The manifest format is `atp-workbench-archive-v1`. Its `artifacts` object assigns files a role, an archive-relative path, and a `sha256:<64 lowercase hex digits>` content address. Every archive supplies `proof_export` and `task_report`. It can include a `receiver_log`. The reader compares the proof ID, submitted statement, and every recorded journal revision, event hash and export address. The primitive-triple receiver crashed before recording the journal head. Its evidence view identifies the independently recovered export.

A separate Lean control supplies `control_source`, `compilation`, and `replay`. Set `control_declaration` if the control theorem has a different name from the parent. A successful receipt for the named source establishes what compiled locally. Attributing that result to the parent also requires a matching managed environment and a `parent_check` kernel receipt. Both example manifests include one.

Archive maintainers can generate the receipt with the engine and workbench packages available to Python and the archived Lean and Mathlib versions installed. Run this once on the trusted archive.

```sh
python -m atp_workbench.control_check /path/to/archive /path/to/manifest.json \
  --lean /path/to/toolchain/bin/lean --packages /path/to/project/.lake/packages \
  > /path/to/archive/parent-check.json
```

Add `parent_check` to the manifest with the relative path and SHA-256 of that file. The example manifests embed the receipt under `record` and hash its compact, sorted-key UTF-8 JSON. The check elaborates the exported parent proposition in its original source context, compiles the control in a separate module, and asks the Lean kernel to accept the named control theorem as a proof of that parent type. The generator supports the statement-only theorem form emitted by intake. Reading or linking an archive requires no Lean installation and runs no proof operations.

You can put the manifest in the archive under `workbench-archive.json` and omit the flag. Directory-only links to the original primitive-triple layout and previously saved links remain readable. Linking with a manifest saves its role assignments and hashes in the conversation. Inspection reads that snapshot and reports missing or changed files. Explicitly linking the archive again with a manifest updates the saved assignments. All records open offline.

## Live execution

In an installation provisioned for production, use `atp --mode live` for the prompt or `atp --mode live submit "For every proposition P, P implies P."` for scripts. Set `ATP_WORKBENCH_MODE=live` in the installation environment to make it the default. The launcher uses the same production engine dependencies, PostgreSQL artifact store, MORK runtime, intake configuration and formal provider as the engine deployment. Operators configure these once in the terminal and worker environment. [Engine deployment](../deploy/README.md)

The workbench resolves the provider's schemas, deployment, profile, environment, model and search/replay ceilings before confirming a live profile. MCTS also checks the running worker checkpoint. The service checks readiness before it admits the managed request. Each task retains its profile and deadline. The receiver pins the binding during execution. A verified result requires exact parent alignment, independent replay and gate admission in the saved environment.

## Persistence and qualification

The service runs in the background after submission. Use `ATP_WORKBENCH_HOME` or `--home DIRECTORY` to select a private workspace (0700). The default is under `$XDG_DATA_HOME/atp-workbench` or `~/.local/share/atp-workbench`. `atp shutdown` stops the worker and `atp serve` runs it in the foreground. The scripted receiver lives under `engine/`. Each live binding has its own coordinator and journal under `live/`, with retained report exports under `exports/`.

Run `python -m pytest atp-workbench/tests` from the engine checkout. Set `ATP_BENCHMARK_RUNS` to the absolute directory containing the December and November runs to exercise historical evidence. On a provisioned MCTS installation, `ATP_QUALIFY_LIVE=1 python -m pytest atp-workbench/tests/test_live.py -k qualification` submits two new tasks through the terminal. It checks parent replay and gate admission for identity implication and bounded exhaustion for the proposition False.

[Docker build](deploy/docker/README.md) · [Standalone release target](deploy/standalone/README.md) · [Interface specification](docs/interface-spec.md)
