"""Bounded and validated snapshot reading."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from replay.constants import MAX_SNAPSHOT_FILE_BYTES
from replay.exceptions import (
    SnapshotIntegrityError,
    SnapshotLimitError,
    SnapshotValidationError,
)
from replay.snapshots.integrity import verify_integrity
from replay.snapshots.validator import validate_snapshot_dict


def _reject_duplicate_keys(
    pairs: list[tuple[str, Any]],
) -> dict[str, Any]:
    """Reject duplicate JSON object keys."""
    result: dict[str, Any] = {}

    for key, value in pairs:
        if key in result:
            raise SnapshotValidationError(f"snapshot JSON contains duplicate key: {key!r}")
        result[key] = value

    return result


def read_snapshot(
    path: str | Path,
    *,
    max_bytes: int = MAX_SNAPSHOT_FILE_BYTES,
    verify: bool = True,
) -> dict[str, Any]:
    """Read, validate, and optionally verify a snapshot file."""
    source = Path(path)

    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise SnapshotLimitError("max_bytes must be an integer")

    if max_bytes <= 0:
        raise SnapshotLimitError("max_bytes must be positive")

    if source.is_symlink():
        raise SnapshotValidationError("refusing to read snapshot through a symbolic link")

    try:
        with source.open("rb") as file:
            raw = file.read(max_bytes + 1)
    except OSError as exc:
        raise SnapshotValidationError(f"unable to read snapshot: {source}") from exc

    if len(raw) > max_bytes:
        raise SnapshotLimitError(f"snapshot file exceeds configured limit ({max_bytes} bytes)")

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SnapshotValidationError("snapshot file is not valid UTF-8") from exc

    try:
        data = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=lambda value: (_ for _ in ()).throw(
                SnapshotValidationError(f"snapshot contains invalid numeric constant: {value}")
            ),
        )
    except SnapshotValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise SnapshotValidationError("snapshot file contains invalid JSON") from exc

    validated = validate_snapshot_dict(data, max_bytes=max_bytes)

    if verify:
        try:
            verify_integrity(validated)
        except SnapshotIntegrityError:
            raise

    return validated
