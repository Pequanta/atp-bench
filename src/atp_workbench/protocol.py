"""Wake the workspace worker over a private POSIX FIFO after committing an intent."""
import os
from pathlib import Path
import stat


def open_wakeup(home: Path):
    path = home / "wake.fifo"
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.mkfifo(path, 0o600)
    except FileExistsError:
        pass
    if not stat.S_ISFIFO(path.lstat().st_mode):
        raise ValueError("The workspace wakeup path must be a named pipe.")
    return os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)


def notify(home: Path, message=b"!"):
    # Startup and periodic scans recover missed notifications.
    try:
        fd = os.open(home / "wake.fifo", os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        if stat.S_ISFIFO(os.fstat(fd).st_mode):
            try:
                os.write(fd, message)
                return True
            except (BlockingIOError, BrokenPipeError):
                return False
        return False
    finally:
        os.close(fd)
