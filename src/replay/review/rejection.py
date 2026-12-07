"""Reject a candidate."""

from __future__ import annotations

from replay.generators.store import CandidateStore
from replay.review.audit import AuditLog
from replay.review.lifecycle import (
    clean_text,
    ensure_transition,
    load_candidate,
    record_decision,
)
from replay.review.models import CandidateStatus, ReviewResult


def reject_candidate(
    store: CandidateStore,
    identifier: str,
    *,
    reviewer: str,
    reason: str,
    audit: AuditLog,
) -> ReviewResult:
    """Reject a pending candidate. A reason is required."""
    reviewer = clean_text(reviewer, name="reviewer", max_length=100)
    reason = clean_text(reason, name="reason", max_length=500)

    candidate = load_candidate(store, identifier)
    ensure_transition(candidate.status, CandidateStatus.REJECTED)

    audit.append(
        "candidate_rejected",
        candidate_id=candidate.candidate_id,
        test_name=candidate.test_name,
        snapshot_id=candidate.snapshot_id,
        reviewer=reviewer,
        reason=reason,
        source_sha256=candidate.source_sha256,
    )
    record_decision(
        store,
        candidate,
        CandidateStatus.REJECTED,
        reviewer=reviewer,
        reason=reason,
    )

    return ReviewResult(
        test_name=candidate.test_name,
        candidate_id=candidate.candidate_id,
        status=CandidateStatus.REJECTED,
        reviewer=reviewer,
        reason=reason,
    )
