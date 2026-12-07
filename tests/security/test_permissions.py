"""Permissions: Replay's private data is owner-only, whatever the umask."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

import asgi_helpers as h
from replay.cli.main import main
from replay.config.models import StorageConfig
from replay.exceptions import StorageError
from replay.reporting.json_report import write_json_report
from replay.reporting.models import ProjectSummary
from replay.review.audit import AuditLog
from replay.sdk.configure import configure, reset_config
from replay.snapshots.models import (
    Snapshot,
    SnapshotFailure,
    SnapshotRequest,
    SnapshotResponse,
)
from replay.snapshots.permissions import set_private_directory, set_private_file
from replay.snapshots.storage import SnapshotStore

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def loose_umask():
    previous = os.umask(0)  # the most permissive case
    yield
    os.umask(previous)


def snapshot():
    return Snapshot(
        snapshot_id="s1",
        captured_at="2026-12-05T10:00:00+00:00",
        request=SnapshotRequest(method="GET", url="https://x.test/a"),
        response=SnapshotResponse(status_code=500),
        failure=SnapshotFailure(type="E", message="m"),
    )


def test_snapshot_store_is_private_even_with_open_umask(tmp_path, loose_umask):
    store = SnapshotStore(StorageConfig(directory=tmp_path / "s"))
    path = store.save(snapshot())
    assert mode(store.directory) == 0o700
    assert mode(path) == 0o600


def test_every_replay_file_in_a_real_workflow_is_private(tmp_path, loose_umask, monkeypatch):
    for name in ("CI", "GITHUB_ACTIONS"):
        monkeypatch.delenv(name, raising=False)
    config = h.make_config(tmp_path)
    configure(config)
    try:
        project = tmp_path / "proj"
        h.write_project(project)
        snapshot_id = h.capture_failure(project, config)
        assert main(["generate", snapshot_id, "--expect-status", "422"]) == 0
        name = next(p.stem for p in (config.storage.directory / "generated").glob("*.json"))
        assert (
            main(
                [
                    "approve",
                    name,
                    "--yes",
                    "--accept-low-confidence",
                    "--project-root",
                    str(project),
                ]
            )
            == 0
        )

        root = config.storage.directory
        for path in [root, root / "generated", root / "logs"]:
            assert mode(path) == 0o700, path
        for path in root.rglob("*"):
            if path.is_file():
                assert mode(path) == 0o600, f"{path} is {oct(mode(path))}"
    finally:
        reset_config()


def test_approved_tests_and_manifest_are_readable_by_the_team(tmp_path, loose_umask):
    """Approved tests are project source, so they are not private."""
    from replay.review.manifest import MANIFEST_FILENAME, add_manifest_entry
    from replay.review.safe_writer import write_approved_test

    path, _ = write_approved_test(
        project_root=tmp_path,
        approved_directory=Path("tests/replay"),
        filename="test_replay_a.py",
        source="def test_a(): pass\n",
    )
    add_manifest_entry(
        tmp_path,
        Path("tests/replay"),
        filename="test_replay_a.py",
        sha256="0" * 64,
        candidate_id="c",
        snapshot_id="s",
    )
    assert mode(path) & 0o044
    assert mode(tmp_path / "tests" / "replay" / MANIFEST_FILENAME) & 0o044


def test_audit_log_is_private_and_appends_stay_private(tmp_path, loose_umask):
    log = AuditLog(StorageConfig(directory=tmp_path / "s"))
    log.append("a")
    log.append("b")
    assert mode(log.path) == 0o600
    assert mode(log.path.parent) == 0o700


def test_json_reports_are_private_by_default(tmp_path, loose_umask):
    path = write_json_report(tmp_path / "r.json", ProjectSummary("t", 0))
    assert mode(path) == 0o600


def test_set_private_helpers_tighten_and_verify(tmp_path):
    directory = tmp_path / "d"
    directory.mkdir(mode=0o777)
    os.chmod(directory, 0o777)
    set_private_directory(directory)
    assert mode(directory) == 0o700

    file = tmp_path / "f"
    file.write_text("x")
    os.chmod(file, 0o666)
    set_private_file(file)
    assert mode(file) == 0o600

    with pytest.raises(StorageError):
        set_private_file(tmp_path / "missing")
