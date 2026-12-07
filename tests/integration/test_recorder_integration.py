"""Tests for automatic snapshot persistence through ASGI instrumentation."""

from __future__ import annotations

import asyncio

from replay.config.models import ReplayConfig, StorageConfig
from replay.integrations.asgi import instrument_asgi
from replay.snapshots.storage import SnapshotStore


def test_asgi_instrumentation_persists_failure(tmp_path) -> None:
    config = ReplayConfig(storage=StorageConfig(directory=tmp_path / ".replay"))

    async def app(scope, receive, send):
        await receive()
        await send(
            {
                "type": "http.response.start",
                "status": 500,
                "headers": [],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b"failure",
            }
        )

    wrapped = instrument_asgi(app, config=config)

    messages = [{"type": "http.request", "body": b"", "more_body": False}]

    async def receive():
        if messages:
            return messages.pop(0)
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    async def invoke():
        await wrapped(
            {
                "type": "http",
                "method": "GET",
                "scheme": "http",
                "path": "/failure",
                "raw_path": b"/failure",
                "query_string": b"",
                "headers": [],
            },
            receive,
            send,
        )

    asyncio.run(invoke())

    store = SnapshotStore(config.storage)
    snapshot_ids = store.list_ids()

    assert len(snapshot_ids) == 1

    snapshot = store.load(snapshot_ids[0])
    assert snapshot["response"]["status_code"] == 500
    assert snapshot["failure"]["type"] == "HTTPFailure"
