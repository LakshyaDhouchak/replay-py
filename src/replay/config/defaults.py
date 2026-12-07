"""Built-in configuration defaults."""

from __future__ import annotations

from replay.config.models import ReplayConfig


def default_config() -> ReplayConfig:
    """Return a fresh configuration containing safe defaults."""
    return ReplayConfig()
