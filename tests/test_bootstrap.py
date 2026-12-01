"""Exercise release pin recovery with a small real Git origin."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


BENCH = Path(__file__).resolve().parents[1]


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def test_tester_fetches_pinned_tree_and_preserves_local_edits(tmp_path, monkeypatch):
    source, app = tmp_path / "source", tmp_path / "app"
    source.mkdir()
    git(source, "init", "-q", "-b", "main")
    git(source, "config", "user.name", "Test")
    git(source, "config", "user.email", "test@example.invalid")
    (source / "version").write_text("base")
    git(source, "add", "version")
    git(source, "commit", "-qm", "base")
    base = git(source, "rev-parse", "HEAD")
    (source / "version").write_text("tested")
    git(source, "commit", "-qam", "tested")
    pin = git(source, "rev-parse", "HEAD")
    packs = app / "release/pins"
    packs.mkdir(parents=True)
    bundle = packs / "engine.bundle"
    git(source, "bundle", "create", str(bundle), "main", "^" + base)
    shutil.copy2(BENCH / "bench", app / "bench")
    (app / "dependencies.json").write_text(json.dumps({"engine": {
        "url": str(source), "source_env": "TEST_ENGINE_SOURCE", "revision": pin,
        "base": base, "bundle_sha256": hashlib.sha256(bundle.read_bytes()).hexdigest()}}))
    state = tmp_path / "installed"
    monkeypatch.setenv("ATP_BENCH_INSTALL", str(state))
    monkeypatch.delenv("ATP_BENCH_PINS", raising=False)
    command = [sys.executable, str(app / "bench"), "fetch"]
    for _ in range(2):
        subprocess.run(command, check=True, capture_output=True)
    checkout = state / "sources" / ("engine-" + pin)
    assert git(checkout, "rev-parse", "HEAD") == pin
    (checkout / "version").write_text("local edit")
    failure = subprocess.run(command, text=True, capture_output=True)
    assert failure.returncode == 1 and "Changed dependency checkout" in failure.stderr
    assert (checkout / "version").read_text() == "local edit"
    monkeypatch.setenv("ATP_BENCH_INSTALL", str(tmp_path / "different-install"))
    bundle.write_bytes(bundle.read_bytes() + b"damaged")
    failure = subprocess.run(command, text=True, capture_output=True)
    assert failure.returncode == 1 and "bundle digest mismatch" in failure.stderr


@pytest.mark.parametrize("name", ["persistent-atp", "formal-atp"])
def test_distributed_bundle_contains_locked_revision(name):
    pin = json.loads((BENCH / "dependencies.json").read_text())[name]
    bundle = BENCH / "release/pins" / (name + ".bundle")
    assert hashlib.sha256(bundle.read_bytes()).hexdigest() == pin["bundle_sha256"]
    heads = git(BENCH, "bundle", "list-heads", str(bundle))
    assert heads.split()[0] == pin["revision"]
