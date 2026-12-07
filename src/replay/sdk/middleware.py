"""``ReplayMiddleware``: the one-line ASGI integration."""

from __future__ import annotations

from typing import Any

from replay.config.models import ReplayConfig
from replay.integrations.asgi import Recorder, instrument_asgi


class ReplayMiddleware:
    """ASGI middleware that captures eligible failures into local snapshots.

    Works with any ASGI framework::

        app.add_middleware(ReplayMiddleware)          # Starlette / FastAPI
        app = ReplayMiddleware(app)                   # plain ASGI

    Uses the settings from ``replay.configure(...)`` unless ``config`` is
    given. Captured data is redacted before it is written. While
    ``replay run`` is executing tests (``REPLAY_RUN=1``) it passes requests
    straight through.
    """

    def __init__(
        self,
        app: Any,
        recorder: Recorder | None = None,
        *,
        config: ReplayConfig | None = None,
    ) -> None:
        self.app = app
        self._wrapped = instrument_asgi(app, recorder, config=config)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        await self._wrapped(scope, receive, send)
