"""Reject a candidate."""

from __future__ import annotations

from argparse import Namespace

from replay.cli.commands.approve import default_reviewer
from replay.cli.output.console import error, info, success
from replay.config.models import ReplayConfig
from replay.exceptions import ReplayError
from replay.generators.store import CandidateStore
from replay.review.audit import AuditLog
from replay.review.rejection import reject_candidate
from replay.sdk.configure import get_config


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
) -> int:
    selected = config if config is not None else get_config()
    reviewer = getattr(args, "reviewer", None) or default_reviewer()

    try:
        result = reject_candidate(
            CandidateStore(selected.storage),
            args.identifier,
            reviewer=reviewer,
            reason=args.reason,
            audit=AuditLog(selected.storage),
        )
    except (ReplayError, OSError, ValueError) as exc:
        error(f"Could not reject: {exc}")
        return 1

    success(f"Rejected {result.test_name}.")
    info("Nothing was added to your test suite.")
    return 0
