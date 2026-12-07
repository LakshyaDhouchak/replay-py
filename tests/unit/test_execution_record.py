"""record_run: approved tests move to EXECUTED/FAILED from run results."""

from __future__ import annotations

import pytest
from _candidate_helpers import Workspace, snapshot

from replay.review.execution import record_run
from replay.review.lifecycle import load_candidate
from replay.review.models import CandidateStatus
from replay.runner.results import RunResult, RunStatus, TestOutcome

S = CandidateStatus


def result(approved, outcomes, *, status=RunStatus.PASSED, selected=None):
    """A synthetic run over the given candidates.

    ``outcomes`` maps test name -> outcome string, or a list of strings
    (one per parametrised case).
    """
    tests = []
    for name, outcome in outcomes.items():
        for item in [outcome] if isinstance(outcome, str) else outcome:
            tests.append(
                TestOutcome(
                    nodeid=f"tests/replay/{name}.py::{name}",
                    outcome=item,
                    duration_seconds=0.25,
                )
            )
    files = (
        selected if selected is not None else [f"tests/replay/{c.test_name}.py" for c in approved]
    )
    return RunResult(status=status, tests=tuple(tests), selected_files=tuple(files))


@pytest.fixture
def ws(tmp_path):
    return Workspace(tmp_path)


def approved(ws, snap_id="snap-1", path="/orders"):
    c = ws.add(snapshot(snap_id, path))
    ws.approve(c)
    return c


def state(ws, c):
    return load_candidate(ws.store, c.test_name).status


def test_passing_run_marks_approved_as_executed(ws):
    c = approved(ws)
    summary = record_run(ws.store, ws.audit, result([c], {c.test_name: "passed"}))
    assert state(ws, c) is S.EXECUTED
    assert [(x.test_name, x.before, x.after) for x in summary.changes] == [
        (c.test_name, S.APPROVED, S.EXECUTED)
    ]
    events = [e["event"] for e in ws.audit.entries()]
    assert events == ["candidate_approved", "candidate_executed"]


def test_failing_run_marks_candidate_failed(ws):
    c = approved(ws)
    summary = record_run(
        ws.store, ws.audit, result([c], {c.test_name: "failed"}, status=RunStatus.FAILED)
    )
    assert state(ws, c) is S.FAILED
    assert summary.changes[0].after is S.FAILED
    assert ws.audit.entries()[-1]["event"] == "candidate_failed"
    assert ws.audit.entries()[-1]["previous_status"] == "approved"


def test_error_outcome_counts_as_failure(ws):
    c = approved(ws)
    record_run(ws.store, ws.audit, result([c], {c.test_name: "error"}, status=RunStatus.FAILED))
    assert state(ws, c) is S.FAILED


def test_fail_then_fix_cycle(ws):
    c = approved(ws)
    record_run(ws.store, ws.audit, result([c], {c.test_name: "failed"}, status=RunStatus.FAILED))
    record_run(ws.store, ws.audit, result([c], {c.test_name: "passed"}))
    record_run(ws.store, ws.audit, result([c], {c.test_name: "failed"}, status=RunStatus.FAILED))
    assert state(ws, c) is S.FAILED
    history = [h["state"] for h in load_candidate(ws.store, c.test_name).history]
    assert history[-3:] == ["failed", "executed", "failed"]


def test_same_state_is_unchanged_and_not_logged_again(ws):
    c = approved(ws)
    first = record_run(ws.store, ws.audit, result([c], {c.test_name: "passed"}))
    entries = len(ws.audit.entries())
    second = record_run(ws.store, ws.audit, result([c], {c.test_name: "passed"}))
    assert first.changes and not first.unchanged
    assert second.changes == () and second.unchanged == 1
    assert len(ws.audit.entries()) == entries
    last_run = load_candidate(ws.store, c.test_name).metadata["last_run"]
    assert last_run["passed"] is True
    assert last_run["duration_seconds"] == 0.25


def test_skipped_tests_say_nothing(ws):
    c = approved(ws)
    summary = record_run(ws.store, ws.audit, result([c], {c.test_name: "skipped"}))
    assert state(ws, c) is S.APPROVED
    assert summary.changes == () and summary.unchanged == 0


@pytest.mark.parametrize(
    "status",
    [RunStatus.BLOCKED, RunStatus.TIMED_OUT, RunStatus.ERROR, RunStatus.NO_TESTS],
)
def test_untrustworthy_runs_record_nothing(ws, status):
    c = approved(ws)
    summary = record_run(ws.store, ws.audit, result([c], {c.test_name: "passed"}, status=status))
    assert state(ws, c) is S.APPROVED
    assert summary.changes == () and summary.unchanged == 0
    assert [e["event"] for e in ws.audit.entries()] == ["candidate_approved"]


def test_parametrised_cases_pass_only_if_all_pass(ws):
    c = approved(ws)
    record_run(
        ws.store,
        ws.audit,
        result([c], {c.test_name: ["passed", "failed"]}, status=RunStatus.FAILED),
    )
    assert state(ws, c) is S.FAILED


def test_tests_outside_the_selected_files_are_ignored(ws):
    c = approved(ws)
    record_run(ws.store, ws.audit, result([c], {c.test_name: "passed"}, selected=[]))
    assert state(ws, c) is S.APPROVED


def test_untracked_and_unapproved_tests_are_counted_not_changed(ws):
    tracked = approved(ws)
    pending = ws.add(snapshot("snap-2", "/two"))  # needs_review, never approved
    outcomes = {
        tracked.test_name: "passed",
        pending.test_name: "passed",
        "test_replay_from_another_checkout": "passed",
        "test_something_else": "passed",
    }
    files = [f"tests/replay/{n}.py" for n in outcomes]
    summary = record_run(ws.store, ws.audit, result([], outcomes, selected=files))
    assert state(ws, tracked) is S.EXECUTED
    assert state(ws, pending) is S.NEEDS_REVIEW
    assert summary.untracked == 2  # unapproved + unknown; bad name filtered
    assert len(summary.changes) == 1


def test_several_candidates_get_independent_verdicts(ws):
    a = approved(ws, "snap-a", "/a")
    b = approved(ws, "snap-b", "/b")
    summary = record_run(
        ws.store,
        ws.audit,
        result([a, b], {a.test_name: "passed", b.test_name: "failed"}, status=RunStatus.FAILED),
    )
    assert state(ws, a) is S.EXECUTED
    assert state(ws, b) is S.FAILED
    assert len(summary.changes) == 2


def test_rejected_candidates_are_never_executed(ws):
    from replay.review.rejection import reject_candidate

    c = ws.add()
    reject_candidate(ws.store, c.test_name, reviewer="b", reason="no", audit=ws.audit)
    summary = record_run(ws.store, ws.audit, result([c], {c.test_name: "passed"}))
    assert state(ws, c) is S.REJECTED
    assert summary.untracked == 1
