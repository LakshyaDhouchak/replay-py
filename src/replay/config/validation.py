"""Configuration validation."""

from __future__ import annotations

import math
import re
from dataclasses import fields
from pathlib import Path
from typing import Any

from replay.config.models import ReplayConfig
from replay.exceptions import ConfigurationError

_MAX_APP_FIELD = 128
_GIT_REVISION = re.compile(r"[0-9a-fA-F]{7,64}")


def _require_positive_int(value: Any, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigurationError(f"{name} must be a positive integer")


def _require_non_negative_int(value: Any, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConfigurationError(f"{name} must be a non-negative integer")


def _require_positive_number(value: Any, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigurationError(f"{name} must be a number")

    if not math.isfinite(float(value)) or value <= 0:
        raise ConfigurationError(f"{name} must be finite and greater than zero")


def _require_bool(value: Any, name: str) -> None:
    if not isinstance(value, bool):
        raise ConfigurationError(f"{name} must be a boolean")


def _require_string_tuple(value: Any, name: str) -> None:
    if not isinstance(value, tuple) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise ConfigurationError(f"{name} must be a tuple of non-empty strings")


def validate_config(config: ReplayConfig) -> ReplayConfig:
    """Validate a ReplayConfig and return it unchanged if valid."""
    if not isinstance(config, ReplayConfig):
        raise ConfigurationError("config must be a ReplayConfig instance")

    capture = config.capture
    _require_bool(capture.enabled, "capture.enabled")
    _require_bool(
        capture.capture_request_body,
        "capture.capture_request_body",
    )
    _require_bool(
        capture.capture_response_body,
        "capture.capture_response_body",
    )
    _require_positive_int(
        capture.max_request_body_bytes,
        "capture.max_request_body_bytes",
    )
    _require_positive_int(
        capture.max_response_body_bytes,
        "capture.max_response_body_bytes",
    )
    _require_positive_int(capture.max_headers, "capture.max_headers")
    _require_positive_number(
        capture.capture_timeout_seconds,
        "capture.capture_timeout_seconds",
    )

    privacy = config.privacy
    _require_string_tuple(privacy.redact_headers, "privacy.redact_headers")
    _require_string_tuple(
        privacy.redact_query_parameters,
        "privacy.redact_query_parameters",
    )
    _require_string_tuple(
        privacy.redact_body_fields,
        "privacy.redact_body_fields",
    )
    if not isinstance(privacy.redact_replacement, str):
        raise ConfigurationError("privacy.redact_replacement must be a string")
    _require_bool(privacy.redact_all_cookies, "privacy.redact_all_cookies")

    storage = config.storage
    if not isinstance(storage.directory, Path):
        raise ConfigurationError("storage.directory must be a pathlib.Path")
    _require_positive_int(
        storage.max_snapshot_bytes,
        "storage.max_snapshot_bytes",
    )
    _require_non_negative_int(storage.retention_days, "storage.retention_days")
    _require_bool(storage.create_directory, "storage.create_directory")

    execution = config.execution
    _require_positive_number(
        execution.timeout_seconds,
        "execution.timeout_seconds",
    )
    _require_bool(execution.allow_network, "execution.allow_network")
    _require_bool(
        execution.allow_subprocesses,
        "execution.allow_subprocesses",
    )
    _require_positive_int(
        execution.max_output_bytes,
        "execution.max_output_bytes",
    )

    app = config.app
    for name in ("environment", "version", "git_revision"):
        value = getattr(app, name)
        if (
            not isinstance(value, str)
            or len(value) > _MAX_APP_FIELD
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
        ):
            raise ConfigurationError(
                f"app.{name} must be a string of at most {_MAX_APP_FIELD} "
                "characters without control characters"
            )

    if app.git_revision and not _GIT_REVISION.fullmatch(app.git_revision):
        raise ConfigurationError("app.git_revision must be 7 to 64 hexadecimal characters")

    return config


def allowed_fields(model_type: type[Any]) -> set[str]:
    """Return the declared dataclass field names."""
    return {item.name for item in fields(model_type)}
