"""Explicit snapshot cleanup operations."""

from __future__ import annotations

from dataclasses import dataclass

from replay.snapshots.retention import snapshots_older_than
from replay.snapshots.storage import SnapshotStore
from replay.utils.time import utc_now


@dataclass(frozen=True, slots=True)
class CleanupResult:
    """Summary of a cleanup operation."""

    candidates: tuple[str, ...]
    deleted: tuple[str, ...]
    dry_run: bool


def cleanup_expired_snapshots(
    store: SnapshotStore,
    *,
    retention_days: int,
    dry_run: bool = True,
) -> CleanupResult:
    """Find expired snapshots and optionally delete them."""
    candidates = snapshots_older_than(
        store,
        retention_days=retention_days,
        now=utc_now(),
    )

    deleted: list[str] = []

    if not dry_run:
        for snapshot_id in candidates:
            if store.delete(snapshot_id):
                deleted.append(snapshot_id)

    return CleanupResult(
        candidates=tuple(candidates),
        deleted=tuple(deleted),
        dry_run=dry_run,
    )
