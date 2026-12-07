"""Structured body redaction."""

from __future__ import annotations

from typing import Any

from replay.config.models import PrivacyConfig
from replay.privacy.rules import is_sensitive_name


def redact_json_value(
    value: Any,
    config: PrivacyConfig,
) -> Any:
    """Recursively redact sensitive values in JSON-compatible data."""
    if isinstance(value, dict):
        result: dict[str, Any] = {}

        for key, item in value.items():
            if not isinstance(key, str):
                result[str(key)] = config.redact_replacement
                continue

            if is_sensitive_name(
                key,
                config.redact_body_fields,
            ):
                result[key] = config.redact_replacement
            else:
                result[key] = redact_json_value(item, config)

        return result

    if isinstance(value, list):
        return [redact_json_value(item, config) for item in value]

    return value
