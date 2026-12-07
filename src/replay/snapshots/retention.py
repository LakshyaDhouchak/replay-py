"""Snapshot retention policy."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from replay.snapshots.reader import read_snapshot
from replay.snapshots.storage import SnapshotStore


def snapshots_older_than(
    store: SnapshotStore,
    *,
    retention_days: int,
    now: datetime | None = None,
) -> list[str]:
    """Find snapshots older than the configured retention period."""
    if (
        isinstance(retention_days, bool)
        or not isinstance(retention_days, int)
        or retention_days < 0
    ):
        raise ValueError("retention_days must be a non-negative integer")

    current_time = now or datetime.now(UTC)

    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    cutoff = current_time - timedelta(days=retention_days)
    expired: list[str] = []

    for snapshot_id in store.list_ids():
        path = store.path_for(snapshot_id)

        try:
            data = read_snapshot(
                path,
                max_bytes=store.config.max_snapshot_bytes,
                verify=True,
            )
        except Exception:
            # Invalid snapshots are not automatically deleted by retention.
            continue

        captured_at = data.get("captured_at")
        if not isinstance(captured_at, str):
            continue

        try:
            timestamp = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        except ValueError:
            continue

        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            continue

        if timestamp < cutoff:
            expired.append(snapshot_id)

    return expired
