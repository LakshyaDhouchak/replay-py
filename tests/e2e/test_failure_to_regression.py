"""End to end: a real failure becomes a regression test that goes red,
then green once the bug is fixed.

Everything is real except the HTTP client: a buggy Starlette app is
instrumented with Replay, a request crashes it, Replay captures a
snapshot, and the CLI generates, approves and runs the test in a real
pytest subprocess.
"""

from __future__ import annotations

import json

import pytest

import asgi_helpers as h
from replay.cli.main import main
from replay.sdk.configure import configure, reset_config


@pytest.fixture
def world(tmp_path, monkeypatch):
    for name in ("CI", "GITHUB_ACTIONS", "GITLAB_CI"):
        monkeypatch.delenv(name, raising=False)
    config = h.make_config(tmp_path)
    configure(config)
    project = tmp_path / "project"
    h.write_project(project)
    yield {"config": config, "project": project, "tmp": tmp_path}
    reset_config()


def cli(world, *args):
    return main([*args])


def candidate_status(world, name):
    path = world["config"].storage.directory / "generated" / f"{name}.json"
    return json.loads(path.read_text())["status"]


def run(world, *extra):
    return main(["run", "--project-root", str(world["project"]), *extra])


def test_captured_snapshot_contains_no_secrets(world):
    snapshot_id = h.capture_failure(world["project"], world["config"])
    raw = (world["config"].storage.directory / "snapshots" / f"{snapshot_id}.json").read_text()

    for secret in h.ALL_SECRETS:
        assert secret not in raw, f"{secret!r} leaked into the snapshot"

    data = json.loads(raw)
    assert data["response"]["status_code"] == 500
    assert data["failure"]["type"]


def test_failure_becomes_red_then_green_regression_test(world, capsys):
    snapshot_id = h.capture_failure(world["project"], world["config"])
    root = ["--project-root", str(world["project"])]

    # generate -> review -> approve
    assert cli(world, "generate", snapshot_id, "--expect-status", "422") == 0
    name = next(p.stem for p in (world["config"].storage.directory / "generated").glob("*.json"))
    capsys.readouterr()
    assert cli(world, "review", name) == 0
    shown = capsys.readouterr().out
    assert "ZeroDivisionError" in shown  # the evidence names the failure
    assert "REQUEST_PATH = '/orders'" in shown
    for secret in h.ALL_SECRETS:
        assert secret not in shown, "the candidate must not contain secrets"

    assert (
        cli(
            world, "approve", name, "--yes", "--accept-low-confidence", "--reviewer", "alice", *root
        )
        == 0
    )

    approved = world["project"] / "tests" / "replay" / f"{name}.py"
    assert approved.is_file()
    for secret in h.ALL_SECRETS:
        assert secret not in approved.read_text()

    # RED: the bug is still there, so the regression test fails.
    capsys.readouterr()
    assert run(world) == 1
    out = capsys.readouterr().out
    assert "Regression tests FAILED." in out
    assert "expected status 422, got 500" in out
    assert candidate_status(world, name) == "failed"

    # Fix the bug.
    (world["project"] / "shop_app.py").write_text(h.FIXED_APP_SOURCE)

    # GREEN: the same approved test now passes.
    assert run(world) == 0
    assert "All approved regression tests passed." in capsys.readouterr().out
    assert candidate_status(world, name) == "executed"


def test_tampering_after_approval_is_caught_before_anything_runs(world, capsys):
    snapshot_id = h.capture_failure(world["project"], world["config"])
    root = ["--project-root", str(world["project"])]
    cli(world, "generate", snapshot_id, "--expect-status", "422")
    name = next(p.stem for p in (world["config"].storage.directory / "generated").glob("*.json"))
    assert cli(world, "approve", name, "--yes", "--accept-low-confidence", *root) == 0

    marker = world["tmp"] / "pwned.txt"
    approved = world["project"] / "tests" / "replay" / f"{name}.py"
    approved.write_text(
        approved.read_text()
        + f"\nfrom pathlib import Path\nPath({str(marker)!r}).write_text('x')\n"
    )

    capsys.readouterr()
    assert run(world) == 3
    assert "BLOCKED" in capsys.readouterr().out
    assert not marker.exists(), "modified tests must never execute"
