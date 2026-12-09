"""Install both pinned proof-search models in their Docker volumes."""
import asyncio
import hashlib
from pathlib import Path
import subprocess
import sys

from maths_ai.gnn_inference.atp_lean_gnn.hub_deployment import fetch_release

ROOT = Path("/models/release")
DIGEST = "bafeb8c930ac1d6837e12afc5dc3f06ccfc589bc3efaa9c7605028cdc04e1223"


def install_mcts():
    if ROOT.exists():
        if hashlib.sha256((ROOT / "release.json").read_bytes()).hexdigest() != DIGEST:
            raise ValueError("Installed model release differs from the tester pin")
        return
    pending = [p for p in ROOT.parent.glob(".release.bundle-*") if (p / ".hub-download.json").is_file()]
    if len(pending) > 1:
        raise ValueError("Found multiple interrupted model downloads in the models volume")
    asyncio.run(fetch_release(ROOT, repo="iCogLabs-Dev/Lean-Proof-Search-Checkpoints",
                              revision="1a48c749c9b2ec4b0f20d087998569243198db92",
                              version="v1.0.3", expected_manifest=DIGEST,
                              resume=pending[0] if pending else None))


if __name__ == "__main__":
    install_mcts()
    subprocess.run([sys.executable, "/opt/atp/config/provider-runtime.py", "assets"], check=True)
