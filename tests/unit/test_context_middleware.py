"""Tests for Replay ASGI context middleware."""

from __future__ import annotations

import asyncio
from typing import Any

from replay.capture.context_middleware import ReplayContextMiddleware
from replay.sdk.context import current_request_id


def test_context_middleware_sets_request_id() -> None:
    async def run_test() -> None:
        observed: dict[str, Any] = {}

        async def app(
            scope: dict[str, Any],
            receive: Any,
            send: Any,
        ) -> None:
            observed["request_id"] = current_request_id()

        middleware = ReplayContextMiddleware(app)

        async def receive() -> dict[str, Any]:
            return {
                "type": "http.request",
                "body": b"",
                "more_body": False,
            }

        async def send(message: dict[str, Any]) -> None:
            pass

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
        }

        await middleware(scope, receive, send)

        assert observed["request_id"]
        assert isinstance(observed["request_id"], str)

    asyncio.run(run_test())


def test_context_middleware_passes_non_http_scope() -> None:
    async def run_test() -> None:
        observed: dict[str, Any] = {}

        async def app(
            scope: dict[str, Any],
            receive: Any,
            send: Any,
        ) -> None:
            observed["scope_type"] = scope["type"]
            observed["request_id"] = current_request_id()

        middleware = ReplayContextMiddleware(app)

        async def receive() -> dict[str, Any]:
            return {"type": "lifespan"}

        async def send(message: dict[str, Any]) -> None:
            pass

        scope = {"type": "lifespan"}

        await middleware(scope, receive, send)

        assert observed["scope_type"] == "lifespan"
        assert observed["request_id"] is None

    asyncio.run(run_test())
