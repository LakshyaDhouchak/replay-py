"""Tests for the safe reproduce preflight command."""

from argparse import Namespace

from replay.cli.commands.reproduce import execute
from replay.config.models import ReplayConfig, StorageConfig
from replay.snapshots.models import (
    Snapshot,
    SnapshotFailure,
    SnapshotRequest,
    SnapshotResponse,
)
from replay.snapshots.storage import SnapshotStore


def make_config(tmp_path):
    return ReplayConfig(
        storage=StorageConfig(directory=tmp_path),
    )


def make_snapshot(snapshot_id="snapshot-123"):
    return Snapshot(
        snapshot_id=snapshot_id,
        captured_at="2026-12-05T10:00:00Z",
        request=SnapshotRequest(
            method="GET",
            url="https://example.test/items",
        ),
        response=SnapshotResponse(
            status_code=500,
        ),
        failure=SnapshotFailure(
            type="RuntimeError",
            message="Example captured failure",
        ),
    )


def test_reproduce_valid_snapshot_is_read_only_preflight(
    tmp_path,
    capsys,
):
    config = make_config(tmp_path)
    store = SnapshotStore(config.storage)
    store.save(make_snapshot())

    snapshot_path = store.path_for("snapshot-123")
    original_bytes = snapshot_path.read_bytes()

    result = execute(
        Namespace(snapshot_id="snapshot-123"),
        config=config,
    )

    output = capsys.readouterr().out

    assert result == 0
    assert "integrity and schema validation passed" in output
    assert "GET https://example.test/items" in output
    assert "RuntimeError" in output
    assert "No application code was executed" in output
    assert snapshot_path.read_bytes() == original_bytes


def test_reproduce_missing_snapshot_returns_error(
    tmp_path,
    capsys,
):
    config = make_config(tmp_path)

    result = execute(
        Namespace(snapshot_id="missing-snapshot"),
        config=config,
    )

    captured = capsys.readouterr()
    output = captured.out + captured.err

    assert result == 1
    assert "Snapshot not found" in output


def test_reproduce_corrupt_snapshot_returns_error(
    tmp_path,
    capsys,
):
    config = make_config(tmp_path)
    store = SnapshotStore(config.storage)
    store.save(make_snapshot())

    snapshot_path = store.path_for("snapshot-123")
    snapshot_path.write_text("{invalid json", encoding="utf-8")

    result = execute(
        Namespace(snapshot_id="snapshot-123"),
        config=config,
    )

    captured = capsys.readouterr()
    output = captured.out + captured.err

    assert result == 1
    assert "preflight failed" in output


def test_reproduce_rejects_snapshot_identity_mismatch(
    tmp_path,
    capsys,
):
    config = make_config(tmp_path)
    store = SnapshotStore(config.storage)

    store.save(make_snapshot(snapshot_id="different-id"))

    # Copy a valid snapshot to a second filename to simulate an identity
    # mismatch between its requested ID and its internal snapshot ID.
    source = store.path_for("different-id")
    destination = store.path_for("requested-id")
    destination.write_bytes(source.read_bytes())

    result = execute(
        Namespace(snapshot_id="requested-id"),
        config=config,
    )

    captured = capsys.readouterr()
    output = captured.out + captured.err

    assert result == 1
    assert "identity mismatch" in output
