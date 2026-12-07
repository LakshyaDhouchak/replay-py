"""Configuration loading from TOML and environment variables."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from replay.config.defaults import default_config
from replay.config.models import (
    AppConfig,
    CaptureConfig,
    PrivacyConfig,
    ReplayConfig,
    ReplayExecutionConfig,
    StorageConfig,
)
from replay.config.precedence import apply_precedence
from replay.config.validation import validate_config
from replay.exceptions import ConfigurationError


def _config_to_dict(config: ReplayConfig) -> dict[str, Any]:
    """Convert the dataclass configuration to nested dictionaries."""
    return {
        "capture": {
            "enabled": config.capture.enabled,
            "capture_request_body": config.capture.capture_request_body,
            "capture_response_body": config.capture.capture_response_body,
            "max_request_body_bytes": config.capture.max_request_body_bytes,
            "max_response_body_bytes": config.capture.max_response_body_bytes,
            "max_headers": config.capture.max_headers,
            "capture_timeout_seconds": config.capture.capture_timeout_seconds,
        },
        "privacy": {
            "redact_headers": list(config.privacy.redact_headers),
            "redact_query_parameters": list(config.privacy.redact_query_parameters),
            "redact_body_fields": list(config.privacy.redact_body_fields),
            "redact_replacement": config.privacy.redact_replacement,
            "redact_all_cookies": config.privacy.redact_all_cookies,
        },
        "storage": {
            "directory": str(config.storage.directory),
            "max_snapshot_bytes": config.storage.max_snapshot_bytes,
            "retention_days": config.storage.retention_days,
            "create_directory": config.storage.create_directory,
        },
        "execution": {
            "timeout_seconds": config.execution.timeout_seconds,
            "allow_network": config.execution.allow_network,
            "allow_subprocesses": config.execution.allow_subprocesses,
            "max_output_bytes": config.execution.max_output_bytes,
        },
        "app": {
            "environment": config.app.environment,
            "version": config.app.version,
            "git_revision": config.app.git_revision,
        },
    }


def _environment_values(
    environ: Mapping[str, str],
) -> dict[str, Any]:
    """Read supported REPLAY_* environment variables."""
    result: dict[str, Any] = {}

    mapping: dict[str, tuple[str, type[Any]]] = {
        "REPLAY_CAPTURE_ENABLED": ("capture.enabled", bool),
        "REPLAY_CAPTURE_REQUEST_BODY": ("capture.capture_request_body", bool),
        "REPLAY_CAPTURE_RESPONSE_BODY": ("capture.capture_response_body", bool),
        "REPLAY_CAPTURE_MAX_REQUEST_BODY_BYTES": (
            "capture.max_request_body_bytes",
            int,
        ),
        "REPLAY_CAPTURE_MAX_RESPONSE_BODY_BYTES": (
            "capture.max_response_body_bytes",
            int,
        ),
        "REPLAY_CAPTURE_MAX_HEADERS": ("capture.max_headers", int),
        "REPLAY_CAPTURE_TIMEOUT_SECONDS": (
            "capture.capture_timeout_seconds",
            float,
        ),
        "REPLAY_STORAGE_DIRECTORY": ("storage.directory", str),
        "REPLAY_STORAGE_MAX_SNAPSHOT_BYTES": (
            "storage.max_snapshot_bytes",
            int,
        ),
        "REPLAY_STORAGE_RETENTION_DAYS": ("storage.retention_days", int),
        "REPLAY_EXECUTION_TIMEOUT_SECONDS": (
            "execution.timeout_seconds",
            float,
        ),
        "REPLAY_EXECUTION_ALLOW_NETWORK": ("execution.allow_network", bool),
        "REPLAY_EXECUTION_ALLOW_SUBPROCESSES": (
            "execution.allow_subprocesses",
            bool,
        ),
        "REPLAY_EXECUTION_MAX_OUTPUT_BYTES": (
            "execution.max_output_bytes",
            int,
        ),
        "REPLAY_APP_ENVIRONMENT": ("app.environment", str),
        "REPLAY_APP_VERSION": ("app.version", str),
        "REPLAY_APP_GIT_REVISION": ("app.git_revision", str),
    }

    for variable, (dotted_key, value_type) in mapping.items():
        raw = environ.get(variable)
        if raw is None:
            continue

        try:
            if value_type is bool:
                normalized = raw.strip().lower()
                if normalized not in {"true", "false", "1", "0", "yes", "no"}:
                    raise ValueError("expected a boolean")
                value: Any = normalized in {"true", "1", "yes"}
            else:
                value = value_type(raw)
        except (ValueError, TypeError) as exc:
            raise ConfigurationError(f"Invalid value for environment variable {variable}") from exc

        section, key = dotted_key.split(".", maxsplit=1)
        result.setdefault(section, {})[key] = value

    return result


def _reject_unknown_keys(
    values: Mapping[str, Any],
    allowed: Mapping[str, set[str]],
) -> None:
    """Reject unknown configuration sections and keys."""
    for section, section_values in values.items():
        if section not in allowed:
            raise ConfigurationError(f"Unknown configuration section: {section}")

        if not isinstance(section_values, Mapping):
            raise ConfigurationError(f"Configuration section '{section}' must be a table")

        unknown = set(section_values) - allowed[section]
        if unknown:
            names = ", ".join(sorted(unknown))
            raise ConfigurationError(f"Unknown configuration key(s) in '{section}': {names}")


def _build_config(values: Mapping[str, Any]) -> ReplayConfig:
    """Build typed configuration models from merged values."""
    try:
        capture = CaptureConfig(**values["capture"])
        privacy_values = dict(values["privacy"])

        for key in (
            "redact_headers",
            "redact_query_parameters",
            "redact_body_fields",
        ):
            privacy_values[key] = tuple(privacy_values[key])

        privacy = PrivacyConfig(**privacy_values)

        storage_values = dict(values["storage"])
        storage_values["directory"] = Path(storage_values["directory"])
        storage = StorageConfig(**storage_values)

        execution = ReplayExecutionConfig(**values["execution"])
        app = AppConfig(**values["app"])

        return validate_config(
            ReplayConfig(
                capture=capture,
                privacy=privacy,
                storage=storage,
                execution=execution,
                app=app,
            )
        )
    except (TypeError, ValueError) as exc:
        if isinstance(exc, ConfigurationError):
            raise
        raise ConfigurationError(f"Invalid Replay configuration: {exc}") from exc


def load_config(
    path: str | Path | None = None,
    *,
    overrides: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
) -> ReplayConfig:
    """Load and validate Replay configuration.

    Precedence:
        defaults < TOML file < environment < explicit overrides
    """
    defaults = _config_to_dict(default_config())

    file_values: dict[str, Any] = {}
    if path is not None:
        config_path = Path(path)

        try:
            with config_path.open("rb") as file:
                parsed = tomllib.load(file)
        except FileNotFoundError as exc:
            raise ConfigurationError(f"Configuration file not found: {config_path}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise ConfigurationError(f"Invalid TOML configuration: {config_path}") from exc

        if not isinstance(parsed, dict):
            raise ConfigurationError("Configuration root must be a TOML table")

        file_values = parsed

    env_values = _environment_values(os.environ if environ is None else environ)

    allowed = {
        "capture": {
            "enabled",
            "capture_request_body",
            "capture_response_body",
            "max_request_body_bytes",
            "max_response_body_bytes",
            "max_headers",
            "capture_timeout_seconds",
        },
        "privacy": {
            "redact_headers",
            "redact_query_parameters",
            "redact_body_fields",
            "redact_replacement",
            "redact_all_cookies",
        },
        "storage": {
            "directory",
            "max_snapshot_bytes",
            "retention_days",
            "create_directory",
        },
        "execution": {
            "timeout_seconds",
            "allow_network",
            "allow_subprocesses",
            "max_output_bytes",
        },
        "app": {
            "environment",
            "version",
            "git_revision",
        },
    }

    _reject_unknown_keys(file_values, allowed)
    _reject_unknown_keys(env_values, allowed)

    if overrides is not None:
        _reject_unknown_keys(overrides, allowed)

    merged = apply_precedence(
        defaults,
        file_values,
        env_values,
        overrides,
    )

    return _build_config(merged)
