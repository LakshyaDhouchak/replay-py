"""Delete expired snapshots."""

from __future__ import annotations

import getpass
from argparse import Namespace

from replay.cli.output.console import error, info, success, warning
from replay.cli.output.prompts import PromptUnavailableError, confirm
from replay.config.models import ReplayConfig
from replay.exceptions import ReplayError
from replay.review.audit import AuditLog
from replay.sdk.configure import get_config
from replay.snapshots.cleanup import cleanup_expired_snapshots
from replay.snapshots.storage import SnapshotStore
from replay.utils.text import safe_text

_SHOWN = 20
_AUDITED_IDS = 100


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
) -> int:
    """Dry run by default; --delete removes expired snapshots."""
    selected = config if config is not None else get_config()

    if getattr(args, "dry_run", False) and getattr(args, "delete", False):
        error("--dry-run and --delete contradict each other. Nothing was deleted.")
        return 2

    days = getattr(args, "older_than_days", None)
    if days is None:
        days = selected.storage.retention_days
    if days < 0:
        error("--older-than-days cannot be negative.")
        return 2

    try:
        store = SnapshotStore(selected.storage)
        preview = cleanup_expired_snapshots(store, retention_days=days, dry_run=True)
    except (ReplayError, OSError, ValueError) as exc:
        error(f"Could not scan snapshots: {exc}")
        return 1

    expired = list(preview.candidates)
    if not expired:
        info(f"Nothing to clean: no snapshots are older than {days} day(s).")
        return 0

    info(f"{len(expired)} snapshot(s) older than {days} day(s):")
    for snapshot_id in expired[:_SHOWN]:
        info(f"  {safe_text(snapshot_id)}")
    if len(expired) > _SHOWN:
        info(f"  ... and {len(expired) - _SHOWN} more")

    if not getattr(args, "delete", False):
        info("Dry run: nothing was deleted. Add --delete to remove them.")
        return 0

    try:
        if not confirm(
            f"Permanently delete {len(expired)} snapshot(s)?",
            assume_yes=bool(getattr(args, "yes", False)),
        ):
            info("Nothing was deleted.")
            return 1
    except PromptUnavailableError:
        error(
            "Deleting needs confirmation, but this session is not "
            "interactive. Re-run with --delete --yes."
        )
        return 2

    deleted: list[str] = []
    failures = 0
    for snapshot_id in expired:
        try:
            if store.delete(snapshot_id):
                deleted.append(snapshot_id)
        except (ReplayError, OSError) as exc:
            failures += 1
            error(f"Could not delete {safe_text(snapshot_id)}: {exc}")

    if deleted:
        try:
            AuditLog(selected.storage).append(
                "snapshots_deleted",
                count=len(deleted),
                older_than_days=days,
                snapshot_ids=deleted[:_AUDITED_IDS],
                user=_user(),
            )
        except (ReplayError, OSError) as exc:
            warning(f"Snapshots were deleted, but the audit entry failed: {exc}")

    success(f"Deleted {len(deleted)} snapshot(s).")
    return 1 if failures else 0


def _user() -> str:
    try:
        return getpass.getuser() or "unknown"
    except Exception:
        return "unknown"
