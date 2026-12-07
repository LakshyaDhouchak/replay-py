"""Replay: local-first production failure replay and regression testing."""

from __future__ import annotations

from importlib import import_module
from typing import Any

from replay.constants import __version__

_LAZY = {
    "configure": "replay.sdk.configure",
    "ReplayMiddleware": "replay.sdk.middleware",
}

__all__ = ["__version__", "configure", "ReplayMiddleware"]


def __getattr__(name: str) -> Any:
    """Load the public SDK entry points on first use (keeps import light)."""
    try:
        module = _LAZY[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value
