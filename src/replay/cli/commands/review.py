"""List candidates, or show one in full for review."""

from __future__ import annotations

from argparse import Namespace

from replay.cli.output.console import error, info
from replay.cli.output.formatting import (
    format_candidate_detail,
    format_candidate_list,
)
from replay.config.models import ReplayConfig
from replay.exceptions import ReplayError
from replay.generators.store import CandidateStore
from replay.review.lifecycle import (
    list_candidates,
    load_candidate,
    verify_integrity,
)
from replay.review.models import OPEN_STATUSES, CandidateStatus
from replay.sdk.configure import get_config
from replay.utils.text import safe_text


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
) -> int:
    selected = config if config is not None else get_config()

    try:
        store = CandidateStore(selected.storage)
        identifier = getattr(args, "identifier", None)

        if identifier:
            candidate = load_candidate(store, identifier)
            try:
                verify_integrity(candidate)
                intact = True
            except ReplayError:
                intact = False

            info(format_candidate_detail(candidate, integrity_ok=intact))
            if candidate.status is CandidateStatus.GENERATED:
                info("")
                info(
                    "Incomplete. Confirm the expected behaviour first: "
                    f"replay generate {safe_text(candidate.snapshot_id)} "
                    "--expect-status <code>"
                )
                info(f'Or discard it: replay reject {candidate.test_name} --reason "..."')
            elif candidate.status is CandidateStatus.NEEDS_REVIEW and intact:
                info("")
                info(f"To approve: replay approve {candidate.test_name}")
                info(f'To reject:  replay reject {candidate.test_name} --reason "..."')
            return 0

        status_name = getattr(args, "status", None)
        listed = list_candidates(store)
        if getattr(args, "all", False):
            pass
        elif status_name:
            wanted = CandidateStatus(status_name)
            listed = [c for c in listed if c.status is wanted]
        else:
            # Default: what still needs the developer's attention.
            listed = [c for c in listed if c.status in OPEN_STATUSES]

        info(format_candidate_list(listed))
        return 0

    except (ReplayError, OSError, ValueError) as exc:
        error(f"Could not review candidates: {exc}")
        return 1
