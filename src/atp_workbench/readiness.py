"""Check the live receiver dependencies without submitting a theorem."""
from pathlib import Path
from tempfile import TemporaryDirectory

from omegaclaw.workbench_live import check_live, live_profile, restore_live


def main():
    profile = live_profile()
    with TemporaryDirectory() as directory:
        service = restore_live(Path(directory), profile)
        try:
            check_live(service, profile)
        finally:
            service.close()
    binding = profile["binding"]
    print(f"Live ATP ready: {binding['deployment_id']} / {binding['profile']}, "
          f"environment {binding['environment_hash']}")


if __name__ == "__main__":
    main()
