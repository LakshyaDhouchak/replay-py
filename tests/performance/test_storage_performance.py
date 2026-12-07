"""Storage and listing stay fast with many snapshots."""

from __future__ import annotations

import time

import asgi_helpers as h
from replay.snapshots.storage import SnapshotStore


def _capture_many(tmp_path, count):
    config = h.make_config(tmp_path)
    project = tmp_path / "project"
    h.write_project(project)
    app = h.instrument_starlette(h.load_app(project), config=config)
    for i in range(count):
        status, _, _ = h.call_app(
            app,
            "POST",
            "/orders",
            query=f"n={i}".encode(),
            headers=[("content-type", "application/json")],
            body=b'{"item": "book", "quantity": 0, "total": 10}',
        )
        assert status == 500
    return config


def test_saving_and_listing_many_snapshots(tmp_path):
    start = time.perf_counter()
    config = _capture_many(tmp_path, 60)
    capture_seconds = time.perf_counter() - start

    store = SnapshotStore(config.storage)
    start = time.perf_counter()
    ids = store.list_ids()
    list_seconds = time.perf_counter() - start

    assert len(ids) == 60
    assert capture_seconds < 30, f"{capture_seconds:.1f}s to capture 60 failures"
    assert list_seconds < 1, f"{list_seconds:.2f}s to list 60 snapshots"


def test_loading_and_verifying_many_snapshots(tmp_path):
    config = _capture_many(tmp_path, 40)
    store = SnapshotStore(config.storage)

    start = time.perf_counter()
    for snapshot_id in store.list_ids():
        store.load(snapshot_id)
    elapsed = time.perf_counter() - start

    assert elapsed < 5, f"{elapsed:.2f}s to load and verify 40 snapshots"
