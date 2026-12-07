"""Project overview: snapshots, candidates, approvals, audit health."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from replay.config.models import ReplayConfig
from replay.generators.store import CandidateStore
from replay.reporting.models import ProjectSummary
from replay.review.audit import AuditLog
from replay.review.lifecycle import list_candidates
from replay.review.models import CandidateStatus
from replay.runner.approved_tests import discover_approved_tests
from replay.snapshots.storage import SnapshotStore

_RECENT = 5
_EVENT_FIELDS = ("time", "event", "test_name", "reviewer", "reason")


def build_project_summary(
    config: ReplayConfig,
    project_root: Path,
    approved_directory: Path,
) -> ProjectSummary:
    snapshots = len(SnapshotStore(config.storage).list_ids())

    candidate_store = CandidateStore(config.storage)
    readable = list_candidates(candidate_store)
    counts = {status.value: 0 for status in CandidateStatus}
    for candidate in readable:
        counts[candidate.status.value] += 1
    unreadable = len(candidate_store.list_test_names()) - len(readable)

    approved = discover_approved_tests(project_root, approved_directory)

    audit = AuditLog(config.storage)
    problem = audit.verify()
    entries = [] if problem else audit.entries()
    recent = tuple({k: e[k] for k in _EVENT_FIELDS if k in e} for e in entries[-_RECENT:])

    return ProjectSummary(
        generated_at=datetime.now(UTC).isoformat(),
        snapshots=snapshots,
        candidates=counts,
        unreadable_candidates=max(0, unreadable),
        approved_tests=len(approved.verified),
        approved_issues=approved.issues,
        audit_entries=len(entries),
        audit_intact=problem is None,
        audit_problem=problem,
        recent_events=recent,
    )
