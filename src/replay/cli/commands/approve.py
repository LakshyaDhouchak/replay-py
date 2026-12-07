"""Approve a candidate and add it to the project's tests."""

from __future__ import annotations

import getpass
from argparse import Namespace
from pathlib import Path

from replay.cli.output.console import error, info, success
from replay.cli.output.formatting import format_candidate_detail
from replay.cli.output.prompts import PromptUnavailableError, confirm
from replay.config.models import ReplayConfig
from replay.constants import DEFAULT_APPROVED_TESTS_DIRECTORY
from replay.exceptions import ReplayError
from replay.generators.store import CandidateStore
from replay.review.approval import approve_candidate
from replay.review.audit import AuditLog
from replay.review.lifecycle import load_candidate, verify_integrity
from replay.review.models import CandidateStatus
from replay.sdk.configure import get_config
from replay.utils.text import safe_text


def default_reviewer() -> str:
    try:
        return getpass.getuser() or "unknown"
    except Exception:
        return "unknown"


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
) -> int:
    selected = config if config is not None else get_config()
    assume_yes = bool(getattr(args, "yes", False))
    accept_low = bool(getattr(args, "accept_low_confidence", False))
    reviewer = getattr(args, "reviewer", None) or default_reviewer()
    project_root = Path(getattr(args, "project_root", None) or Path.cwd())
    approved_dir = Path(getattr(args, "approved_dir", None) or DEFAULT_APPROVED_TESTS_DIRECTORY)

    try:
        store = CandidateStore(selected.storage)
        audit = AuditLog(selected.storage)
        candidate = load_candidate(store, args.identifier)

        if candidate.status is CandidateStatus.GENERATED:
            error(
                "This candidate is incomplete: nobody confirmed what the "
                "test should expect, so it cannot be approved."
            )
            info(
                "Regenerate it with the status the fixed application "
                f"should return: replay generate "
                f"{safe_text(candidate.snapshot_id)} --expect-status <code>"
            )
            return 1

        if candidate.status is not CandidateStatus.NEEDS_REVIEW:
            error(f"Candidate is already {candidate.status.value}; nothing to approve.")
            return 1

        verify_integrity(candidate)

        info(format_candidate_detail(candidate, include_source=not assume_yes))
        info("")

        if not confirm(
            "Approve this test and add it to your test suite?",
            assume_yes=assume_yes,
        ):
            info("Not approved. Nothing was changed.")
            return 1

        if candidate.confidence_level == "low" and not accept_low:
            if assume_yes:
                error(
                    "This candidate has low confidence. --yes is not "
                    "enough; add --accept-low-confidence to approve it."
                )
                return 1
            if not confirm("Confidence is LOW. Approve anyway?"):
                info("Not approved. Nothing was changed.")
                return 1
            accept_low = True

        result = approve_candidate(
            store,
            candidate.test_name,
            reviewer=reviewer,
            project_root=project_root,
            audit=audit,
            approved_directory=approved_dir,
            acknowledge_low_confidence=accept_low,
            allow_duplicate=bool(getattr(args, "allow_duplicate", False)),
        )

    except PromptUnavailableError:
        error(
            "Approval needs confirmation, but this session is not "
            "interactive. Review the candidate first, then re-run with --yes."
        )
        return 2
    except (ReplayError, OSError, ValueError) as exc:
        error(f"Could not approve: {exc}")
        if "duplicate" in str(exc):
            info("Use --allow-duplicate if you want it anyway.")
        return 1

    success(f"Approved {result.test_name}.")
    info(f"Added to your tests: {result.approved_path}")
    info(f"Recorded in the audit log as reviewer '{result.reviewer}'.")
    return 0
