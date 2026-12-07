"""Lifecycle transition table, legacy migration and review refusals."""

from __future__ import annotations

import json

import pytest
from _candidate_helpers import Workspace

from replay.exceptions import GenerationError, ReviewError
from replay.generators.expectation import ExpectedBehavior
from replay.review.lifecycle import (
    ensure_transition,
    list_candidates,
    load_candidate,
    record_decision,
    record_execution,
)
from replay.review.models import (
    APPROVED_STATUSES,
    OPEN_STATUSES,
    CandidateStatus,
    effective_status,
)
from replay.review.rejection import reject_candidate

S = CandidateStatus

ALLOWED = {
    (S.GENERATED, S.NEEDS_REVIEW),
    (S.GENERATED, S.REJECTED),
    (S.NEEDS_REVIEW, S.APPROVED),
    (S.NEEDS_REVIEW, S.REJECTED),
    (S.APPROVED, S.EXECUTED),
    (S.APPROVED, S.FAILED),
    (S.EXECUTED, S.EXECUTED),
    (S.EXECUTED, S.FAILED),
    (S.FAILED, S.EXECUTED),
    (S.FAILED, S.FAILED),
}


@pytest.mark.parametrize(
    ("current", "target"),
    [(c, t) for c in S for t in S],
    ids=lambda s: s.value if isinstance(s, S) else str(s),
)
def test_full_transition_table(current, target):
    if (current, target) in ALLOWED:
        ensure_transition(current, target)
    else:
        with pytest.raises(ReviewError, match="cannot change a candidate"):
            ensure_transition(current, target)


def test_rejected_is_final():
    for target in S:
        with pytest.raises(ReviewError):
            ensure_transition(S.REJECTED, target)


def test_generated_cannot_be_approved_or_executed_directly():
    for target in (S.APPROVED, S.EXECUTED, S.FAILED):
        with pytest.raises(ReviewError):
            ensure_transition(S.GENERATED, target)


def test_status_groups():
    assert set(OPEN_STATUSES) == {S.GENERATED, S.NEEDS_REVIEW}
    assert set(APPROVED_STATUSES) == {S.APPROVED, S.EXECUTED, S.FAILED}


# --- saved states --------------------------------------------------------


def test_complete_candidate_is_saved_as_needs_review(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    stored = load_candidate(ws.store, c.test_name)
    assert stored.status is S.NEEDS_REVIEW
    assert stored.complete
    assert stored.expected_status == 422
    assert [h["state"] for h in stored.history] == [
        "generated",
        "needs_review",
    ]


def test_incomplete_candidate_is_saved_as_generated(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add(expected=None)
    stored = load_candidate(ws.store, c.test_name)
    assert stored.status is S.GENERATED
    assert not stored.complete
    assert stored.expected_status is None
    assert [h["state"] for h in stored.history] == ["generated"]
    assert "INCOMPLETE" in stored.source
    assert "status_code < 500" not in stored.source


def test_completing_an_incomplete_candidate_needs_no_force(tmp_path):
    ws = Workspace(tmp_path)
    ws.add(expected=None)
    complete = ws.add()
    stored = load_candidate(ws.store, complete.test_name)
    assert stored.status is S.NEEDS_REVIEW
    assert stored.history[0]["note"].startswith("replaces cand_")


def test_changing_an_unreviewed_complete_candidate_needs_force(tmp_path):
    ws = Workspace(tmp_path)
    ws.add()
    with pytest.raises(GenerationError, match="--force"):
        ws.add(expected=ExpectedBehavior(404))


def test_reviewed_candidates_are_never_overwritten(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    ws.approve(c)
    with pytest.raises(GenerationError, match="already been reviewed"):
        ws.add(expected=ExpectedBehavior(404))


# --- decisions and executions -------------------------------------------


def test_full_happy_path_through_every_state(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add(expected=None)
    assert load_candidate(ws.store, c.test_name).status is S.GENERATED
    c = ws.add()
    assert load_candidate(ws.store, c.test_name).status is S.NEEDS_REVIEW
    ws.approve(c)
    stored = load_candidate(ws.store, c.test_name)
    assert stored.status is S.APPROVED
    assert record_execution(ws.store, stored, passed=False) is S.FAILED
    stored = load_candidate(ws.store, c.test_name)
    assert record_execution(ws.store, stored, passed=True) is S.EXECUTED
    final = load_candidate(ws.store, c.test_name)
    assert [h["state"] for h in final.history] == [
        "generated",
        "needs_review",
        "approved",
        "failed",
        "executed",
    ]


def test_record_execution_requires_an_approved_candidate(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    stored = load_candidate(ws.store, c.test_name)
    with pytest.raises(ReviewError):
        record_execution(ws.store, stored, passed=True)


def test_repeated_same_outcome_keeps_history_but_updates_last_run(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    ws.approve(c)
    for _ in range(3):
        stored = load_candidate(ws.store, c.test_name)
        record_execution(ws.store, stored, passed=True, duration_seconds=0.5)
    final = load_candidate(ws.store, c.test_name)
    assert [h["state"] for h in final.history].count("executed") == 1
    assert final.metadata["last_run"]["passed"] is True
    assert final.metadata["last_run"]["duration_seconds"] == 0.5


def test_record_decision_refuses_illegal_transition(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add(expected=None)
    stored = load_candidate(ws.store, c.test_name)
    with pytest.raises(ReviewError):
        record_decision(ws.store, stored, S.APPROVED, reviewer="a", reason=None)


def test_generated_candidate_can_be_rejected_but_not_approved(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add(expected=None)
    with pytest.raises(ReviewError, match="incomplete"):
        ws.approve(c)
    reject_candidate(
        ws.store,
        c.test_name,
        reviewer="bob",
        reason="not a bug",
        audit=ws.audit,
    )
    assert load_candidate(ws.store, c.test_name).status is S.REJECTED


def test_list_candidates_filters_by_status(tmp_path):
    ws = Workspace(tmp_path)
    ws.add(expected=None)
    from _candidate_helpers import snapshot

    ws.add(snapshot("snap-2", "/two"))
    statuses = {c.status for c in list_candidates(ws.store)}
    assert statuses == {S.GENERATED, S.NEEDS_REVIEW}
    assert len(list_candidates(ws.store, S.GENERATED)) == 1
    assert len(list_candidates(ws.store, S.APPROVED)) == 0


# --- legacy (metadata version 1) migration -------------------------------


def _make_legacy(ws, candidate, *, keep_expectation=False):
    """Rewrite stored metadata the way version 1 wrote it."""
    path = ws.store.directory / f"{candidate.test_name}.json"
    data = json.loads(path.read_text())
    data["version"] = 1
    data["status"] = "pending_review"
    for key in ("complete", "history", "boundary_cases"):
        data.pop(key, None)
    if not keep_expectation:
        data.pop("expected_behavior", None)
    path.write_text(json.dumps(data))


def test_effective_status_translates_pending_review():
    assert effective_status({"status": "pending_review"}) is S.GENERATED
    assert (
        effective_status({"status": "pending_review", "expected_behavior": {"status_code": 422}})
        is S.NEEDS_REVIEW
    )
    assert effective_status({"status": "pending_review", "expected_behavior": None}) is S.GENERATED


@pytest.mark.parametrize("status", [s.value for s in S])
def test_effective_status_passes_current_values_through(status):
    assert effective_status({"status": status}) is S(status)


def test_effective_status_rejects_unknown_values():
    with pytest.raises(ValueError):
        effective_status({"status": "bogus"})
    with pytest.raises(KeyError):
        effective_status({})


def test_legacy_pending_candidate_loads_as_incomplete(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    _make_legacy(ws, c)
    stored = load_candidate(ws.store, c.test_name)
    assert stored.status is S.GENERATED
    assert not stored.complete
    assert stored.history == ()
    assert stored.boundary_cases == ()


def test_legacy_candidate_cannot_be_approved_until_regenerated(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    _make_legacy(ws, c)
    with pytest.raises(ReviewError, match="--expect-status"):
        ws.approve(c)
    assert not (ws.project / "tests" / "replay").exists()


def test_regenerating_a_legacy_candidate_completes_it(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    _make_legacy(ws, c)
    again = ws.add(expected=ExpectedBehavior(422, ("detail",)))
    stored = load_candidate(ws.store, again.test_name)
    assert stored.status is S.NEEDS_REVIEW
    assert stored.metadata["version"] == 2
    ws.approve(again)
    assert load_candidate(ws.store, again.test_name).status is S.APPROVED


def test_legacy_candidate_with_expectation_needs_review(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    _make_legacy(ws, c, keep_expectation=True)
    assert load_candidate(ws.store, c.test_name).status is S.NEEDS_REVIEW


def test_legacy_candidate_can_still_be_rejected(tmp_path):
    ws = Workspace(tmp_path)
    c = ws.add()
    _make_legacy(ws, c)
    reject_candidate(ws.store, c.test_name, reviewer="bob", reason="old", audit=ws.audit)
    assert load_candidate(ws.store, c.test_name).status is S.REJECTED
