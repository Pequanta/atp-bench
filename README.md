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

## Link the archived benchmark

```sh
atp link-evidence 1 /path/to/primitive-triple-mcts-20261130
```

This saves an explicit reference and file hashes in the selected conversation. The reader checks the complete submitted theorem against the managed export, checks the parent declaration and environment, and presents the external search and separate Lean check after the current run. Keep the archive available at the linked path. Changed, missing and mismatched evidence is reported when inspected.

## Live execution

In an installation provisioned for production, use `atp --mode live` for the prompt or `atp --mode live submit "For every proposition P, P implies P."` for scripts. Set `ATP_WORKBENCH_MODE=live` in the installation environment to make it the default. The launcher uses the same production engine dependencies, PostgreSQL artifact store, MORK runtime, intake configuration and formal provider as the engine deployment. Operators configure these once in the terminal and worker environment. [Engine deployment](../deploy/README.md)

The workbench resolves the provider's schemas, deployment, profile, environment, model and search/replay ceilings before confirming a live profile. MCTS also checks the running worker checkpoint. The service checks readiness before it admits the managed request. Each task retains its profile and deadline. The receiver pins the binding during execution. A verified result requires exact parent alignment, independent replay and gate admission in the saved environment.

## Persistence and qualification

The service runs in the background after submission. Use `ATP_WORKBENCH_HOME` or `--home DIRECTORY` to select a private workspace (0700). The default is under `$XDG_DATA_HOME/atp-workbench` or `~/.local/share/atp-workbench`. `atp shutdown` stops the worker and `atp serve` runs it in the foreground. The scripted receiver lives under `engine/`. Each live binding has its own coordinator and journal under `live/`, with retained report exports under `exports/`.

Run `python -m pytest atp-workbench/tests` from the engine checkout. Set `ATP_BENCHMARK_RUNS` to the absolute directory containing the December and November runs to exercise historical evidence. On a provisioned MCTS installation, `ATP_QUALIFY_LIVE=1 python -m pytest atp-workbench/tests/test_live.py -k qualification` submits two new tasks through the terminal. It checks parent replay and gate admission for identity implication and bounded exhaustion for the proposition False.

[Docker build](deploy/docker/README.md) · [Standalone release target](deploy/standalone/README.md) · [Interface specification](docs/interface-spec.md)
