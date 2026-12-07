"""ASGI middleware that establishes Replay request context."""

from __future__ import annotations

from typing import Any

from replay.sdk.context import request_context


class ReplayContextMiddleware:
    """Establish a request ID and capture context for each HTTP request."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Any,
        send: Any,
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        with request_context():
            await self.app(scope, receive, send)
