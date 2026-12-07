"""Duplicate detection among approved candidates."""

from __future__ import annotations

from dataclasses import dataclass

from replay.generators.store import CandidateStore
from replay.review.lifecycle import list_candidates
from replay.review.models import APPROVED_STATUSES, StoredCandidate


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    other_test_name: str
    reason: str


def find_duplicates(
    store: CandidateStore,
    candidate: StoredCandidate,
) -> tuple[DuplicateMatch, ...]:
    """Approved candidates that already cover the same snapshot or request.

    Approved includes tests that have since run (executed or failed).
    """
    matches = []
    for other in list_candidates(store):
        if other.status not in APPROVED_STATUSES:
            continue
        if other.test_name == candidate.test_name:
            continue
        if other.snapshot_id == candidate.snapshot_id:
            matches.append(
                DuplicateMatch(
                    other.test_name,
                    "an approved test already exists for this snapshot",
                )
            )
        elif (
            candidate.request_fingerprint
            and other.request_fingerprint == candidate.request_fingerprint
        ):
            matches.append(
                DuplicateMatch(
                    other.test_name,
                    "an approved test already sends the same request",
                )
            )
    return tuple(matches)
