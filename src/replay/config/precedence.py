"""Configuration source precedence helpers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def deep_merge(
    base: Mapping[str, Any],
    override: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge nested mappings; values in override take precedence."""
    result: dict[str, Any] = dict(base)

    for key, value in override.items():
        current = result.get(key)

        if isinstance(current, Mapping) and isinstance(value, Mapping):
            result[key] = deep_merge(current, value)
        else:
            result[key] = value

    return result


def apply_precedence(
    defaults: Mapping[str, Any],
    file_values: Mapping[str, Any] | None = None,
    environment_values: Mapping[str, Any] | None = None,
    explicit_values: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge configuration sources from lowest to highest priority."""
    result = dict(defaults)

    for source in (
        file_values,
        environment_values,
        explicit_values,
    ):
        if source is not None:
            result = deep_merge(result, source)

    return result
