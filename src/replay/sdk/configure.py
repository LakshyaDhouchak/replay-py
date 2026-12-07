"""Process-wide SDK configuration for Replay."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from os import PathLike
from pathlib import Path
from threading import RLock

from replay.config.models import (
    PrivacyConfig,
    ReplayConfig,
    StorageConfig,
)

_LOCK = RLock()
_CONFIG: ReplayConfig | None = None


def _extend(current: tuple[str, ...], names: tuple[str, ...]) -> tuple[str, ...]:
    seen = {item.lower() for item in current}
    extra = [name for name in names if name.lower() not in seen]
    return (*current, *dict.fromkeys(extra))


def configure(
    config: ReplayConfig | None = None,
    *,
    storage: StorageConfig | str | PathLike[str] | None = None,
    environment: str | None = None,
    redact: Iterable[str] | PrivacyConfig | None = None,
) -> ReplayConfig:
    """Set Replay's SDK configuration.

    Args:
        config: A full configuration to start from. If omitted, the
            defaults are used.
        storage: Where snapshots are kept: a directory path, or a
            ``StorageConfig`` for full control.
        environment: Label stored in each snapshot (``"production"``,
            ``"staging"``...).
        redact: Extra field names to redact *in addition to* the built-in
            ones. They apply to headers, query parameters and JSON body
            fields, case-insensitively. Built-in redaction cannot be turned
            off this way. A ``PrivacyConfig`` replaces the rules wholesale.

    Returns:
        The active configuration.

    This function does not install middleware or start capture. Applications
    must explicitly add Replay's ASGI middleware (``ReplayMiddleware``).
    """
    global _CONFIG

    selected = config if config is not None else ReplayConfig()

    if not isinstance(selected, ReplayConfig):
        raise TypeError("config must be a ReplayConfig instance")

    if storage is not None:
        if isinstance(storage, StorageConfig):
            selected = replace(selected, storage=storage)
        elif isinstance(storage, (str, PathLike)):
            if not str(storage).strip():
                raise ValueError("storage must not be empty")
            selected = replace(
                selected,
                storage=replace(selected.storage, directory=Path(storage)),
            )
        else:
            raise TypeError("storage must be a path or a StorageConfig")

    if environment is not None:
        if not isinstance(environment, str) or not environment.strip():
            raise ValueError("environment must be a non-empty string")
        selected = replace(selected, app=replace(selected.app, environment=environment.strip()))

    if redact is not None:
        if isinstance(redact, PrivacyConfig):
            selected = replace(selected, privacy=redact)
        else:
            if isinstance(redact, (str, bytes)):
                raise TypeError("redact must be an iterable of field names, not a string")
            names = tuple(redact)
            if not all(isinstance(n, str) and n.strip() for n in names):
                raise ValueError("redact names must be non-empty strings")
            cleaned = tuple(n.strip() for n in names)
            privacy = selected.privacy
            selected = replace(
                selected,
                privacy=replace(
                    privacy,
                    redact_headers=_extend(privacy.redact_headers, cleaned),
                    redact_query_parameters=_extend(privacy.redact_query_parameters, cleaned),
                    redact_body_fields=_extend(privacy.redact_body_fields, cleaned),
                ),
            )

    with _LOCK:
        _CONFIG = selected

    return selected


def get_config() -> ReplayConfig:
    """Return the active configuration, creating defaults if necessary."""
    global _CONFIG

    with _LOCK:
        if _CONFIG is None:
            _CONFIG = ReplayConfig()

        return _CONFIG


def reset_config() -> None:
    """Clear SDK configuration so the next access uses defaults."""
    global _CONFIG

    with _LOCK:
        _CONFIG = None


def is_configured() -> bool:
    """Whether configuration was set explicitly (or already defaulted)."""
    with _LOCK:
        return _CONFIG is not None


@contextmanager
def use_config(config: ReplayConfig) -> Iterator[ReplayConfig]:
    """Temporarily make ``config`` active, restoring the previous state."""
    global _CONFIG

    if not isinstance(config, ReplayConfig):
        raise TypeError("config must be a ReplayConfig instance")

    with _LOCK:
        previous = _CONFIG
        _CONFIG = config

    try:
        yield config
    finally:
        with _LOCK:
            _CONFIG = previous
