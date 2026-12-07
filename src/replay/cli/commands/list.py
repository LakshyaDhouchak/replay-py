"""List locally captured Replay snapshots."""

from __future__ import annotations

from argparse import Namespace
from typing import Any

from replay.cli.output.console import error, info
from replay.cli.output.formatting import format_snapshot_list
from replay.config.models import ReplayConfig
from replay.exceptions import ReplayError
from replay.sdk.configure import get_config
from replay.snapshots.storage import SnapshotStore


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
) -> int:
    """List stored snapshots."""
    del args

    selected_config = config if config is not None else get_config()

    try:
        store = SnapshotStore(selected_config.storage)
        snapshot_ids = store.list_ids()
    except (ReplayError, OSError) as exc:
        error(f"Could not read the snapshot store: {exc}")
        return 1

    snapshots: list[dict[str, Any]] = []

    for snapshot_id in snapshot_ids:
        try:
            snapshot = store.load(snapshot_id)
        except (ReplayError, OSError, ValueError, TypeError) as exc:
            info(f"Skipping unreadable snapshot {snapshot_id}: {exc}")
            continue

        snapshots.append(snapshot)

    info(format_snapshot_list(snapshots))
    return 0
