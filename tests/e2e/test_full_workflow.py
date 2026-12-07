"""Every CLI command, in the order a real user would meet them."""

from __future__ import annotations

import json
import os
import time

import pytest

import asgi_helpers as h
from replay.cli.main import main
from replay.config import load_config
from replay.sdk.configure import reset_config


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    h.write_project(root)
    (root / ".git").mkdir()  # init only edits .gitignore in a git project
    monkeypatch.chdir(root)
    yield root
    reset_config()


def test_full_workflow(project, capsys):
    # init: config + private storage + gitignore
    assert main(["init"]) == 0
    assert (project / "replay.toml").is_file()
    assert ".replay" in (project / ".gitignore").read_text()
    assert (project / ".replay").is_dir()

    # capture a real failure using the settings init wrote
    config = load_config(project / "replay.toml", environ={})
    snapshot_id = h.capture_failure(project, config)

    capsys.readouterr()
    assert main(["list"]) == 0
    assert snapshot_id in capsys.readouterr().out

    assert main(["show", snapshot_id]) == 0
    shown = capsys.readouterr().out
    assert "/orders" in shown
    for secret in h.ALL_SECRETS:
        assert secret not in shown

    assert main(["generate", snapshot_id, "--expect-status", "422"]) == 0
    name = next(p.stem for p in (project / ".replay" / "generated").glob("*.json"))

    assert main(["review"]) == 0
    assert name in capsys.readouterr().out

    # rejecting-by-default: a non-interactive approve without --yes must not approve
    assert main(["approve", name]) != 0
    assert not (project / "tests" / "replay" / f"{name}.py").exists()

    assert main(["approve", name, "--yes", "--accept-low-confidence", "--reviewer", "alice"]) == 0
    approved = project / "tests" / "replay" / f"{name}.py"
    assert approved.is_file()
    manifest = json.loads((project / "tests" / "replay" / "replay_manifest.json").read_text())
    assert name in json.dumps(manifest)

    # report: text, then JSON written to a file, audit chain healthy
    capsys.readouterr()
    assert main(["report"]) == 0
    capsys.readouterr()
    out_file = project / "report.json"
    assert main(["report", "--format", "json", "--output", str(out_file)]) == 0
    data = json.loads(out_file.read_text())
    assert isinstance(data, dict) and data
    for secret in h.ALL_SECRETS:
        assert secret not in out_file.read_text()

    # run is red against the bug, tampering is blocked
    assert main(["run"]) == 1
    approved.write_text(approved.read_text() + "\n# tampered\n")
    assert main(["run"]) == 3
    # report only fails on a broken audit log, which tampering a test file does not break
    assert main(["report"]) == 0

    # clean: dry run keeps snapshots; --delete removes expired ones
    old = time.time() - 90 * 86400
    snapshot_file = project / ".replay" / "snapshots" / f"{snapshot_id}.json"
    os.utime(snapshot_file, (old, old))
    assert main(["clean"]) == 0
    assert snapshot_file.exists(), "dry run must not delete"
    assert main(["clean", "--delete", "--yes"]) == 0
