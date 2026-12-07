"""Display one locally stored Replay snapshot."""

from __future__ import annotations

from argparse import Namespace

from replay.cli.output.console import error, info
from replay.cli.output.formatting import format_snapshot_detail
from replay.config.models import ReplayConfig
from replay.exceptions import ReplayError
from replay.sdk.configure import get_config
from replay.snapshots.storage import SnapshotStore


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
) -> int:
    """Display a snapshot by its ID."""
    snapshot_id = str(args.snapshot_id).strip()

    if not snapshot_id:
        error("A snapshot ID is required.")
        return 2

    selected_config = config if config is not None else get_config()

    try:
        store = SnapshotStore(selected_config.storage)
        snapshot = store.load(snapshot_id)
    except FileNotFoundError:
        error(f"Snapshot not found: {snapshot_id}")
        return 1
    except (ReplayError, OSError, ValueError, TypeError) as exc:
        error(f"Could not read snapshot {snapshot_id}: {exc}")
        return 1

    info(format_snapshot_detail(snapshot))
    return 0
