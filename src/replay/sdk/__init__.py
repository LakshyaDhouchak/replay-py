"""Replay SDK public package.

Exports are loaded lazily to avoid circular imports between SDK context,
capture middleware, and framework integrations.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "ReplayConfig": ("replay.sdk.api", "ReplayConfig"),
    "CaptureStats": ("replay.sdk.api", "CaptureStats"),
    "get_capture_stats": ("replay.sdk.api", "get_capture_stats"),
    "reset_capture_stats": ("replay.sdk.api", "reset_capture_stats"),
    "Recorder": ("replay.sdk.api", "Recorder"),
    "configure": ("replay.sdk.api", "configure"),
    "ReplayMiddleware": ("replay.sdk.middleware", "ReplayMiddleware"),
    "get_config": ("replay.sdk.api", "get_config"),
    "reset_config": ("replay.sdk.api", "reset_config"),
    "instrument_asgi": ("replay.sdk.api", "instrument_asgi"),
    "instrument_fastapi": ("replay.sdk.api", "instrument_fastapi"),
    "instrument_starlette": ("replay.sdk.api", "instrument_starlette"),
    "current_context": ("replay.sdk.api", "current_context"),
    "current_request_id": ("replay.sdk.api", "current_request_id"),
    "is_capture_enabled": ("replay.sdk.api", "is_capture_enabled"),
    "request_context": ("replay.sdk.api", "request_context"),
    "suppress_capture": ("replay.sdk.api", "suppress_capture"),
}


__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    """Load a public SDK symbol only when it is accessed."""
    try:
        module_name, attribute_name = _EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None

    module = import_module(module_name)
    value = getattr(module, attribute_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """Include lazy public exports in package introspection."""
    return sorted(set(globals()) | set(__all__))
