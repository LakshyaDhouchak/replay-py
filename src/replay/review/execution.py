"""Move approved candidates to EXECUTED or FAILED after a test run."""

from __future__ import annotations

import re
from dataclasses import dataclass

from replay.exceptions import ReviewError
from replay.generators.store import CandidateStore
from replay.review.audit import AuditLog
from replay.review.lifecycle import load_candidate, record_execution
from replay.review.models import APPROVED_STATUSES, CandidateStatus
from replay.runner.results import RunResult, RunStatus

_TEST_NAME = re.compile(r"^test_replay_[a-z0-9_]{1,120}$")


@dataclass(frozen=True, slots=True)
class StateChange:
    test_name: str
    before: CandidateStatus
    after: CandidateStatus


@dataclass(frozen=True, slots=True)
class ExecutionSummary:
    """What a run did to candidate states."""

    changes: tuple[StateChange, ...] = ()
    unchanged: int = 0  # ran again in the same state
    untracked: int = 0  # no local candidate record (e.g. a CI checkout)


def _verdicts(result: RunResult) -> dict[str, tuple[bool, float]]:
    """Pass/fail and duration per test, for tests that really ran.

    A skipped test did not execute, so it says nothing either way.
    """
    selected = {path.rsplit("/", 1)[-1].removesuffix(".py") for path in result.selected_files}
    verdicts: dict[str, tuple[bool, float]] = {}
    for outcome in result.tests:
        if outcome.outcome == "skipped":
            continue
        _, _, name = outcome.nodeid.rpartition("::")
        if name not in selected or not _TEST_NAME.fullmatch(name):
            continue
        passed, duration = verdicts.get(name, (True, 0.0))
        verdicts[name] = (
            passed and outcome.outcome == "passed",
            duration + outcome.duration_seconds,
        )
    return verdicts


def record_run(
    store: CandidateStore,
    audit: AuditLog,
    result: RunResult,
) -> ExecutionSummary:
    """Record each approved test's outcome from a completed run.

    Nothing is recorded unless pytest completed and reported results
    (``PASSED`` or ``FAILED``): a blocked, timed-out or crashed run says
    nothing trustworthy about any test. The audit log gets an entry only
    when a state actually changes, so frequent CI runs do not bloat it.
    """
    if result.status not in (RunStatus.PASSED, RunStatus.FAILED):
        return ExecutionSummary()

    changes: list[StateChange] = []
    unchanged = 0
    untracked = 0

    for name, (passed, duration) in sorted(_verdicts(result).items()):
        try:
            candidate = load_candidate(store, name)
        except ReviewError:
            untracked += 1
            continue

        if candidate.status not in APPROVED_STATUSES:
            untracked += 1
            continue

        target = CandidateStatus.EXECUTED if passed else CandidateStatus.FAILED
        if candidate.status is not target:
            audit.append(
                f"candidate_{target.value}",
                candidate_id=candidate.candidate_id,
                test_name=candidate.test_name,
                snapshot_id=candidate.snapshot_id,
                source_sha256=candidate.source_sha256,
                previous_status=candidate.status.value,
            )

        record_execution(store, candidate, passed=passed, duration_seconds=duration)

        if candidate.status is target:
            unchanged += 1
        else:
            changes.append(StateChange(name, candidate.status, target))

    return ExecutionSummary(tuple(changes), unchanged, untracked)
