"""Tests for Replay's framework integration wrappers."""

from __future__ import annotations

import asyncio
from typing import Any

from replay.integrations import (
    instrument_asgi,
    instrument_fastapi,
    instrument_starlette,
)
from replay.sdk.context import current_request_id


def _run_request(app: Any) -> tuple[list[dict[str, Any]], str | None]:
    """Run one minimal ASGI HTTP request against an app."""
    sent: list[dict[str, Any]] = []
    request_id: str | None = None
    request_messages = [
        {
            "type": "http.request",
            "body": b"",
            "more_body": False,
        }
    ]

    async def receive() -> dict[str, Any]:
        if request_messages:
            return request_messages.pop(0)
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    async def endpoint(
        scope: dict[str, Any],
        receive_fn: Any,
        send_fn: Any,
    ) -> None:
        nonlocal request_id
        request_id = current_request_id()
        await receive_fn()
        await send_fn(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [],
            }
        )
        await send_fn(
            {
                "type": "http.response.body",
                "body": b"ok",
                "more_body": False,
            }
        )

    async def invoke() -> None:
        await app(
            {"type": "http", "method": "GET", "path": "/", "headers": []},
            receive,
            send,
        )

    asyncio.run(invoke())
    return sent, request_id


def test_instrument_asgi_establishes_request_context() -> None:
    records: list[dict[str, Any]] = []
    captured_request_ids: list[str | None] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:
        captured_request_ids.append(current_request_id())
        await receive()
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b"ok",
            }
        )

    wrapped = instrument_asgi(app, records.append)
    sent, _ = _run_request(wrapped)

    assert captured_request_ids
    assert captured_request_ids[0]
    assert any(message["type"] == "http.response.start" for message in sent)


def test_fastapi_wrapper_is_asgi_compatible() -> None:
    async def app(scope: Any, receive: Any, send: Any) -> None:
        await receive()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    wrapped = instrument_fastapi(app, lambda record: None)
    sent, _ = _run_request(wrapped)

    assert any(message["type"] == "http.response.body" for message in sent)


def test_starlette_wrapper_is_asgi_compatible() -> None:
    async def app(scope: Any, receive: Any, send: Any) -> None:
        await receive()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    wrapped = instrument_starlette(app, lambda record: None)
    sent, _ = _run_request(wrapped)

    assert any(message["type"] == "http.response.body" for message in sent)
