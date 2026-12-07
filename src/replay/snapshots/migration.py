"""Snapshot schema migration helpers."""

from __future__ import annotations

from typing import Any

from replay.exceptions import SnapshotValidationError
from replay.snapshots.schema import SNAPSHOT_FORMAT, SNAPSHOT_VERSION
from replay.snapshots.validator import validate_snapshot_dict


def migrate_snapshot(data: Any) -> dict[str, Any]:
    """Migrate a supported older snapshot to the current schema."""
    if not isinstance(data, dict):
        raise SnapshotValidationError("snapshot must be an object")

    version = data.get("schema_version")

    if version == SNAPSHOT_VERSION:
        return validate_snapshot_dict(data)

    if version != 0:
        raise SnapshotValidationError(f"no migration available for schema version: {version!r}")

    migrated = dict(data)

    if migrated.get("format") != SNAPSHOT_FORMAT:
        raise SnapshotValidationError("unsupported snapshot format")

    # Version 0 snapshots did not require metadata.
    migrated.setdefault("metadata", {})

    # Integrity must be recalculated after migration.
    migrated.pop("integrity", None)

    migrated["schema_version"] = SNAPSHOT_VERSION

    return validate_snapshot_dict(migrated)
