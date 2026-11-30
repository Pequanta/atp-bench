"""Boundary to the engine's local managed-task host."""
import json
from pathlib import Path


def open_host(home: Path, profile=None):
    if profile and profile["mode"] == "live":
        from omegaclaw.workbench import LiveTaskHost
        return LiveTaskHost(home, profile)
    try:
        from omegaclaw.workbench import ReferenceTaskHost
    except ImportError as exc:
        raise RuntimeError("The reference engine is unavailable in this installation.") from exc
    return ReferenceTaskHost(home / "engine")


def resolve_profile(mode):
    from omegaclaw.workbench import ReferenceTaskHost
    if mode == "live":
        from omegaclaw.workbench_live import live_profile
        return live_profile()
    if mode != "reference":
        raise ValueError("Unknown engine mode.")
    return ReferenceTaskHost.profile()


def saved_profile(row):
    # All releases before this column used the local scripted host exclusively.
    return json.loads(row["profile"]) if row["profile"] else resolve_profile("reference")
