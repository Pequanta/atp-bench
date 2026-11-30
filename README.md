# ATP Workbench

A local terminal application for Persistent ATP. Submit a theorem, exit, and reconnect to the same managed task and its evidence. This first implementation runs the engine's **scripted reference profile**. It exercises the coordinator, receiver, journal and evidence export. Its results are unverified.

## Run from this development checkout

From the engine checkout with this branch selected, use its configured Python environment:

```sh
python atp-workbench/atp
```

In another checkout use the configured engine environment's Python 3.11+ interpreter and the `atp-workbench/atp` source launcher. The launcher resolves the application and engine source paths for the foreground and background processes.

For an installed build, the workbench wheel provides the `atp` command. The worker needs the engine version containing `omegaclaw.workbench` in the same Python environment. Running the terminal from a source checkout on another host uses that host's configured engine interpreter. The first implementation supports POSIX hosts with file locks and named pipes.

```text
> Prove that every proposition implies itself.
Saved as theorem #1. One reference cycle, four-minute deadline.
> exit
```

Relaunch to see the latest theorem. Type `what happened?`, `list`, `open 1` or `show evidence` to inspect your work. For scripts, use `atp submit "…"`, `atp wait 1`, or `atp evidence 1`. The wait timeout limits observation time. Exit code 2 means the terminal detached while awaiting a report. A completed wait prints the mathematical outcome separately. An expired or unresolved task without a report returns exit code 1.

## Persistence

The service starts on demand and stays active when the terminal exits. By default its workspace is under `$XDG_DATA_HOME/atp-workbench` or `~/.local/share/atp-workbench`. Set `ATP_WORKBENCH_HOME` or pass `--home DIRECTORY` to use another private directory. Concurrent terminals share one background service. After a service restart it recovers the original requests, deadlines and reports. Run `atp shutdown` to request a graceful stop or `atp serve` to supervise it in the foreground.

The app stores the literal submission and delivery receipt in SQLite. The engine keeps its own journal, artifacts and coordinator checkpoints under `engine/`. The terminal persists the coordinator report before acknowledging delivery. Its local engine host uses the same managed task workflow as Omega through the SDK's in-process receiver adapter.

[Docker reference build](deploy/docker/README.md) · [Standalone release target](deploy/standalone/README.md) · [Full interface specification](docs/interface-spec.md)
