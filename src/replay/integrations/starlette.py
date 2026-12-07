"""Starlette integration for Replay."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from replay.config.models import ReplayConfig
from replay.integrations.asgi import instrument_asgi

Recorder = Callable[[dict[str, Any]], Any]


def instrument_starlette(
    app: Any,
    recorder: Recorder | None = None,
    *,
    config: ReplayConfig | None = None,
) -> Any:
    """Instrument a Starlette application."""
    return instrument_asgi(app, recorder, config=config)
