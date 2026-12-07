"""Public Replay SDK API."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from replay.capture.stats import (
    CaptureStats,
    get_capture_stats,
    reset_capture_stats,
)
from replay.config.models import ReplayConfig
from replay.integrations.asgi import instrument_asgi
from replay.integrations.fastapi import instrument_fastapi
from replay.integrations.starlette import instrument_starlette
from replay.sdk.configure import configure, get_config, reset_config
from replay.sdk.context import (
    current_context,
    current_request_id,
    is_capture_enabled,
    request_context,
    suppress_capture,
)

Recorder = Callable[[dict[str, Any]], Any]

__all__ = [
    "CaptureStats",
    "ReplayConfig",
    "get_capture_stats",
    "reset_capture_stats",
    "Recorder",
    "configure",
    "get_config",
    "reset_config",
    "instrument_asgi",
    "instrument_fastapi",
    "instrument_starlette",
    "current_context",
    "current_request_id",
    "is_capture_enabled",
    "request_context",
    "suppress_capture",
]
