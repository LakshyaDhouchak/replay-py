"""Snapshot structure and resource validation."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from replay.exceptions import SnapshotValidationError
from replay.snapshots.schema import (
    ALLOWED_TOP_LEVEL_FIELDS,
    MAX_COLLECTION_ITEMS,
    MAX_NESTING_DEPTH,
    MAX_STRING_LENGTH,
    REQUIRED_FAILURE_FIELDS,
    REQUIRED_REQUEST_FIELDS,
    REQUIRED_RESPONSE_FIELDS,
    REQUIRED_TOP_LEVEL_FIELDS,
    SNAPSHOT_FORMAT,
    SNAPSHOT_VERSION,
)


def _validate_json_value(
    value: Any,
    *,
    path: str,
    depth: int = 0,
) -> None:
    if depth > MAX_NESTING_DEPTH:
        raise SnapshotValidationError(f"{path} exceeds maximum nesting depth")

    if value is None or isinstance(value, (bool, int)):
        return

    if isinstance(value, float):
        if not math.isfinite(value):
            raise SnapshotValidationError(f"{path} contains a non-finite number")
        return

    if isinstance(value, str):
        if len(value) > MAX_STRING_LENGTH:
            raise SnapshotValidationError(f"{path} contains an oversized string")
        return

    if isinstance(value, Mapping):
        if len(value) > MAX_COLLECTION_ITEMS:
            raise SnapshotValidationError(f"{path} contains too many mapping items")

        for key, item in value.items():
            if not isinstance(key, str):
                raise SnapshotValidationError(f"{path} contains a non-string key")

            if len(key) > MAX_STRING_LENGTH:
                raise SnapshotValidationError(f"{path} contains an oversized key")

            _validate_json_value(
                item,
                path=f"{path}.{key}",
                depth=depth + 1,
            )
        return

    if isinstance(value, Sequence) and not isinstance(
        value,
        (str, bytes, bytearray),
    ):
        if len(value) > MAX_COLLECTION_ITEMS:
            raise SnapshotValidationError(f"{path} contains too many sequence items")

        for index, item in enumerate(value):
            _validate_json_value(
                item,
                path=f"{path}[{index}]",
                depth=depth + 1,
            )
        return

    raise SnapshotValidationError(f"{path} contains unsupported value type: {type(value).__name__}")


def _require_mapping(
    value: Any,
    *,
    name: str,
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise SnapshotValidationError(f"{name} must be an object")

    if not all(isinstance(key, str) for key in value):
        raise SnapshotValidationError(f"{name} must have string keys")

    return value


def _require_fields(
    value: Mapping[str, Any],
    required: frozenset[str],
    *,
    name: str,
) -> None:
    missing = required - set(value)
    if missing:
        names = ", ".join(sorted(missing))
        raise SnapshotValidationError(f"{name} is missing required field(s): {names}")


def validate_snapshot_dict(
    data: Any,
    *,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    """Validate a decoded snapshot dictionary.

    This function checks data only. It does not execute snapshot contents.
    """
    root = _require_mapping(data, name="snapshot")

    unknown = set(root) - ALLOWED_TOP_LEVEL_FIELDS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise SnapshotValidationError(f"snapshot contains unknown top-level field(s): {names}")

    _require_fields(
        root,
        REQUIRED_TOP_LEVEL_FIELDS,
        name="snapshot",
    )

    if root["format"] != SNAPSHOT_FORMAT:
        raise SnapshotValidationError("unsupported snapshot format")

    version = root["schema_version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != SNAPSHOT_VERSION:
        raise SnapshotValidationError(f"unsupported snapshot schema version: {version!r}")

    for field_name in ("snapshot_id", "captured_at"):
        field_value = root[field_name]
        if not isinstance(field_value, str) or not field_value.strip():
            raise SnapshotValidationError(f"snapshot.{field_name} must be a non-empty string")

    request = _require_mapping(root["request"], name="snapshot.request")
    _require_fields(
        request,
        REQUIRED_REQUEST_FIELDS,
        name="snapshot.request",
    )

    response = _require_mapping(root["response"], name="snapshot.response")
    _require_fields(
        response,
        REQUIRED_RESPONSE_FIELDS,
        name="snapshot.response",
    )

    failure = _require_mapping(root["failure"], name="snapshot.failure")
    _require_fields(
        failure,
        REQUIRED_FAILURE_FIELDS,
        name="snapshot.failure",
    )

    if not isinstance(request["method"], str) or not request["method"]:
        raise SnapshotValidationError("snapshot.request.method must be a non-empty string")

    if not isinstance(request["url"], str) or not request["url"]:
        raise SnapshotValidationError("snapshot.request.url must be a non-empty string")

    status_code = response["status_code"]
    if (
        isinstance(status_code, bool)
        or not isinstance(status_code, int)
        or not 100 <= status_code <= 599
    ):
        raise SnapshotValidationError("snapshot.response.status_code must be an HTTP status code")

    for name, section in (
        ("request.headers", request["headers"]),
        ("request.query", request["query"]),
        ("response.headers", response["headers"]),
    ):
        if not isinstance(section, list):
            raise SnapshotValidationError(f"snapshot.{name} must be a list")

        for index, pair in enumerate(section):
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(isinstance(item, str) for item in pair)
            ):
                raise SnapshotValidationError(f"snapshot.{name}[{index}] must be a two-string list")

    if not isinstance(failure["type"], str) or not failure["type"]:
        raise SnapshotValidationError("snapshot.failure.type must be a non-empty string")

    if not isinstance(failure["message"], str):
        raise SnapshotValidationError("snapshot.failure.message must be a string")

    _require_mapping(
        root["metadata"],
        name="snapshot.metadata",
    )

    _validate_json_value(root, path="snapshot")

    if max_bytes is not None:
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
            raise SnapshotValidationError("max_bytes must be an integer")

        if max_bytes <= 0:
            raise SnapshotValidationError("max_bytes must be positive")

        # This is a conservative estimate of decoded data size.
        # The reader will separately enforce the actual file byte limit.
        if len(repr(root).encode("utf-8")) > max_bytes:
            raise SnapshotValidationError("snapshot exceeds configured size limit")

    return dict(root)
