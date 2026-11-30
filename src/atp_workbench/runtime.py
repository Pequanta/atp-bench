"""Launch one independent background service per local workspace."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time

from .protocol import notify


def workspace(path=None):
    default = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "atp-workbench"
    home = Path(path or os.environ.get("ATP_WORKBENCH_HOME") or default).expanduser().resolve()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = home.stat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("Choose a private workspace directory owned by your user (permissions 0700).")
    return home


def claim_service(home):
    fd = os.open(home / "service.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def ensure_service(home):
    lock = claim_service(home)
    if lock is None:
        return
    try:
        with (home / "service.log").open("ab") as log:
            # The child inherits the already-held lock across exec. A second
            # terminal can never start a competing receiver for this workspace.
            subprocess.Popen(
                [sys.executable, "-m", "atp_workbench.service", str(home), str(lock)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True, pass_fds=(lock,),
            )
    finally:
        os.close(lock)


def stop_service(home, timeout=10):
    end = time.monotonic() + timeout
    requested = False
    while time.monotonic() < end:
        lock = claim_service(home)
        if lock is not None:
            os.close(lock)
            return
        if not requested:
            requested = notify(home, b"Q")
        time.sleep(0.05)
    raise OSError("The service is still stopping. Saved work remains in the workspace.")
