"""Tests for middleware-record to snapshot persistence."""

from __future__ import annotations

from replay.capture.recorder import SnapshotRecorder
from replay.config.models import StorageConfig
from replay.snapshots.storage import SnapshotStore


def test_recorder_persists_http_failure(tmp_path) -> None:
    store = SnapshotStore(StorageConfig(directory=tmp_path / ".replay"))
    recorder = SnapshotRecorder(store)

    record = {
        "capture_version": 1,
        "request_id": "request-test-001",
        "request": {
            "method": "POST",
            "url": "https://example.test/orders?source=api",
            "headers": {
                "content-type": "application/json",
            },
            "body": {"item": "book"},
            "body_started": True,
        },
        "response": {
            "status_code": 500,
            "headers": {
                "content-type": "application/json",
            },
            "body": {"error": "internal error"},
            "started": True,
        },
        "exception": None,
    }

    snapshot = recorder(record)

    assert snapshot.snapshot_id
    assert snapshot.failure.type == "HTTPFailure"
    assert snapshot.response.status_code == 500

    loaded = store.load(snapshot.snapshot_id)

    assert loaded["snapshot_id"] == snapshot.snapshot_id
    assert loaded["request"]["method"] == "POST"
    assert loaded["request"]["url"] == "https://example.test/orders"
    assert loaded["request"]["query"] == [["source", "api"]]
    assert loaded["response"]["status_code"] == 500
    assert loaded["metadata"]["request_id"] == "request-test-001"


def test_recorder_handles_exception_before_response(tmp_path) -> None:
    store = SnapshotStore(StorageConfig(directory=tmp_path / ".replay"))
    recorder = SnapshotRecorder(store)

    record = {
        "capture_version": 1,
        "request_id": "request-test-002",
        "request": {
            "method": "GET",
            "url": "https://example.test/items",
            "headers": {},
            "body": None,
        },
        "response": {
            "status_code": None,
            "headers": {},
            "body": None,
        },
        "exception": {
            "type": "RuntimeError",
            "message": "database unavailable",
        },
    }

    snapshot = recorder(record)
    loaded = store.load(snapshot.snapshot_id)

    assert snapshot.response.status_code == 500
    assert snapshot.failure.type == "RuntimeError"
    assert snapshot.failure.message == "database unavailable"
    assert loaded["failure"]["type"] == "RuntimeError"


def test_recorder_rejects_invalid_record(tmp_path) -> None:
    store = SnapshotStore(StorageConfig(directory=tmp_path / ".replay"))
    recorder = SnapshotRecorder(store)

    try:
        recorder({"request": None, "response": None})
    except ValueError as exc:
        assert "request" in str(exc)
    else:
        raise AssertionError("Invalid capture record was accepted")
