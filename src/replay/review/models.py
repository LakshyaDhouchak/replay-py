"""Review data models."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class CandidateStatus(StrEnum):
    """Lifecycle of a regression test candidate.

    ``GENERATED``    created, but the developer has not confirmed the
                     expected behaviour, so it is incomplete and cannot
                     be reviewed for approval.
    ``NEEDS_REVIEW`` complete (expected behaviour confirmed) and waiting
                     for a human decision.
    ``APPROVED``     a human approved it; it is part of the test suite.
    ``REJECTED``     a human rejected it. Final.
    ``EXECUTED``     the approved test ran and passed.
    ``FAILED``       the approved test ran and failed.
    """

    GENERATED = "generated"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


# States in which a candidate still waits for the developer.
OPEN_STATUSES = (CandidateStatus.GENERATED, CandidateStatus.NEEDS_REVIEW)

# States in which a candidate is part of the approved suite.
APPROVED_STATUSES = (
    CandidateStatus.APPROVED,
    CandidateStatus.EXECUTED,
    CandidateStatus.FAILED,
)

# Written by Replay before the lifecycle existed (metadata version 1).
_LEGACY_PENDING = "pending_review"


def effective_status(metadata: Mapping[str, Any]) -> CandidateStatus:
    """Status of stored metadata, translating the pre-lifecycle value.

    A version 1 candidate that was ``pending_review`` never had its expected
    behaviour confirmed, so it becomes ``GENERATED`` (incomplete). It must
    be regenerated with ``--expect-status`` before it can be approved.
    """
    raw = metadata["status"]
    if raw == _LEGACY_PENDING:
        return (
            CandidateStatus.NEEDS_REVIEW
            if metadata.get("expected_behavior")
            else CandidateStatus.GENERATED
        )
    return CandidateStatus(raw)


@dataclass(frozen=True, slots=True)
class StoredCandidate:
    """A candidate as loaded from storage (source and metadata)."""

    test_name: str
    candidate_id: str
    snapshot_id: str
    status: CandidateStatus
    source: str
    source_sha256: str
    request_fingerprint: str
    confidence_level: str
    confidence_score: int
    assumptions: tuple[dict[str, Any], ...]
    evidence: tuple[dict[str, Any], ...]
    metadata: dict[str, Any]
    expected_behavior: dict[str, Any] | None = None
    boundary_cases: tuple[dict[str, Any], ...] = ()
    history: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def complete(self) -> bool:
        """Whether the developer confirmed what the test should expect."""
        return self.expected_behavior is not None

    @property
    def expected_status(self) -> int | None:
        if self.expected_behavior is None:
            return None
        value = self.expected_behavior.get("status_code")
        return value if isinstance(value, int) else None


@dataclass(frozen=True, slots=True)
class ReviewResult:
    """Outcome of an approval or rejection."""

    test_name: str
    candidate_id: str
    status: CandidateStatus
    reviewer: str
    reason: str | None = None
    approved_path: Path | None = None
    already_applied: bool = False
