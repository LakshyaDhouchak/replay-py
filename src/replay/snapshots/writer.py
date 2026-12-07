"""Safe snapshot serialization and writing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from replay.constants import MAX_SNAPSHOT_FILE_BYTES
from replay.exceptions import SnapshotLimitError, SnapshotValidationError
from replay.snapshots.integrity import add_integrity
from replay.snapshots.models import Snapshot
from replay.snapshots.validator import validate_snapshot_dict
from replay.utils.filesystem import atomic_write_bytes


def serialize_snapshot(
    snapshot: Snapshot | dict[str, Any],
    *,
    include_integrity: bool = True,
    max_bytes: int = MAX_SNAPSHOT_FILE_BYTES,
) -> bytes:
    """Validate and serialize a snapshot to UTF-8 JSON bytes."""
    if isinstance(snapshot, Snapshot):
        data = snapshot.to_dict()
    elif isinstance(snapshot, dict):
        data = dict(snapshot)
    else:
        raise SnapshotValidationError("snapshot must be a Snapshot or dictionary")

    validate_snapshot_dict(data, max_bytes=max_bytes)

    if include_integrity:
        data = add_integrity(data)

    try:
        encoded = json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise SnapshotValidationError("snapshot contains data that cannot be serialized") from exc

    if len(encoded) > max_bytes:
        raise SnapshotLimitError(
            f"snapshot file is larger than configured limit ({max_bytes} bytes)"
        )

    return encoded


def write_snapshot(
    path: str | Path,
    snapshot: Snapshot | dict[str, Any],
    *,
    max_bytes: int = MAX_SNAPSHOT_FILE_BYTES,
) -> Path:
    """Write a validated snapshot using atomic file replacement."""
    destination = Path(path)

    if destination.exists() and destination.is_symlink():
        raise SnapshotValidationError("refusing to write snapshot through a symbolic link")

    encoded = serialize_snapshot(snapshot, max_bytes=max_bytes)

    return atomic_write_bytes(
        destination,
        encoded,
        mode=0o600,
    )
