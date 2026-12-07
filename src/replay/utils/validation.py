"""Common validation helpers."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import TypeGuard

from replay.types import JSONValue


def require_non_empty_string(value: object, *, name: str) -> str:
    """Validate and return a non-empty string."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")

    return value


def require_positive_int(value: object, *, name: str) -> int:
    """Validate a positive integer, excluding booleans."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")

    return value


def require_finite_number(value: object, *, name: str) -> float:
    """Validate a finite numeric value, excluding booleans."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")

    result = float(value)

    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")

    return result


def require_path(value: str | Path, *, name: str = "path") -> Path:
    """Return a Path after validating the supplied path value."""
    if not isinstance(value, (str, Path)):
        raise ValueError(f"{name} must be a string or Path")

    text = str(value)

    if not text.strip():
        raise ValueError(f"{name} must not be empty")

    return Path(value)


def is_json_value(value: object) -> TypeGuard[JSONValue]:
    """Return whether a value can be represented as Replay JSON data."""
    if value is None or isinstance(value, (str, bool, int)):
        return True

    if isinstance(value, float):
        return math.isfinite(value)

    if isinstance(value, list):
        return all(is_json_value(item) for item in value)

    if isinstance(value, dict):
        return all(isinstance(key, str) and is_json_value(item) for key, item in value.items())

    return False


def is_string_mapping(value: object) -> TypeGuard[Mapping[str, object]]:
    """Return whether a value is a mapping with string keys."""
    return isinstance(value, Mapping) and all(isinstance(key, str) for key in value)
