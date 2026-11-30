"""Boundary to the engine's local managed-task host."""
from pathlib import Path


def open_host(home: Path):
    try:
        from omegaclaw.workbench import ReferenceTaskHost
    except ImportError as exc:
        raise RuntimeError("The reference engine is unavailable in this installation.") from exc
    return ReferenceTaskHost(home / "engine")
