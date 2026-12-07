"""Candidate loading and state transitions."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from replay.exceptions import ReviewError
from replay.generators.store import CandidateStore
from replay.review.models import (
    CandidateStatus,
    StoredCandidate,
    effective_status,
)

# GENERATED -> NEEDS_REVIEW happens when the expected behaviour is
# confirmed (the store does that when it saves a complete candidate).
# EXECUTED and FAILED can follow each other: a fixed bug turns FAILED
# back into EXECUTED, and a regression turns EXECUTED into FAILED.
_ALLOWED: dict[CandidateStatus, set[CandidateStatus]] = {
    CandidateStatus.GENERATED: {
        CandidateStatus.NEEDS_REVIEW,
        CandidateStatus.REJECTED,
    },
    CandidateStatus.NEEDS_REVIEW: {
        CandidateStatus.APPROVED,
        CandidateStatus.REJECTED,
    },
    CandidateStatus.APPROVED: {
        CandidateStatus.EXECUTED,
        CandidateStatus.FAILED,
    },
    CandidateStatus.EXECUTED: {
        CandidateStatus.EXECUTED,
        CandidateStatus.FAILED,
    },
    CandidateStatus.FAILED: {
        CandidateStatus.EXECUTED,
        CandidateStatus.FAILED,
    },
    CandidateStatus.REJECTED: set(),
}

_MAX_HISTORY = 100

_TEST_NAME = re.compile(r"^test_replay_[a-z0-9_]{1,120}$")
_CANDIDATE_ID = re.compile(r"^cand_[0-9a-f]{16}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def clean_text(value: str, *, name: str, max_length: int) -> str:
    """Single-line, control-free text for logs and metadata."""
    if not isinstance(value, str):
        raise ReviewError(f"{name} must be text")
    cleaned = _CONTROL.sub(" ", value).strip()
    if not cleaned:
        raise ReviewError(f"{name} cannot be empty")
    if len(cleaned) > max_length:
        raise ReviewError(f"{name} is longer than {max_length} characters")
    return cleaned


def ensure_transition(
    current: CandidateStatus,
    target: CandidateStatus,
) -> None:
    if target not in _ALLOWED[current]:
        raise ReviewError(f"cannot change a candidate from {current.value} to {target.value}")


def _to_candidate(
    store: CandidateStore,
    test_name: str,
    metadata: dict[str, Any],
) -> StoredCandidate:
    try:
        status = effective_status(metadata)
        confidence = metadata["confidence"]
        expected = metadata.get("expected_behavior")
        if expected is not None and not isinstance(expected, dict):
            raise ValueError("expected_behavior must be an object")
        return StoredCandidate(
            test_name=test_name,
            candidate_id=str(metadata["candidate_id"]),
            snapshot_id=str(metadata["snapshot_id"]),
            status=status,
            source=store.read_source(test_name),
            source_sha256=str(metadata["source_sha256"]),
            request_fingerprint=str(metadata.get("request_fingerprint", "")),
            confidence_level=str(confidence["level"]),
            confidence_score=int(confidence["score"]),
            assumptions=tuple(metadata.get("assumptions", ())),
            evidence=tuple(metadata.get("evidence", ())),
            metadata=metadata,
            expected_behavior=expected,
            boundary_cases=tuple(metadata.get("boundary_cases", ())),
            history=tuple(metadata.get("history", ())),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ReviewError(f"candidate metadata for {test_name} is malformed") from exc


def load_candidate(store: CandidateStore, identifier: str) -> StoredCandidate:
    """Load a candidate by test name or candidate ID."""
    identifier = str(identifier).strip()

    if _TEST_NAME.fullmatch(identifier):
        test_name = identifier
    elif _CANDIDATE_ID.fullmatch(identifier):
        matches = []
        for name in store.list_test_names():
            data = store.load_metadata(name)
            if data and data.get("candidate_id") == identifier:
                matches.append(name)
        if len(matches) != 1:
            raise ReviewError(f"no unique candidate matches {identifier}")
        test_name = matches[0]
    else:
        raise ReviewError("expected a test name (test_replay_...) or candidate ID (cand_...)")

    metadata = store.load_metadata(test_name)
    if metadata is None:
        raise ReviewError(f"candidate not found: {identifier}")
    return _to_candidate(store, test_name, metadata)


def list_candidates(
    store: CandidateStore,
    status: CandidateStatus | None = None,
) -> list[StoredCandidate]:
    """All candidates, optionally filtered by status. Skips malformed ones."""
    result = []
    for name in store.list_test_names():
        metadata = store.load_metadata(name)
        if metadata is None:
            continue
        try:
            candidate = _to_candidate(store, name, metadata)
        except Exception:
            continue
        if status is None or candidate.status is status:
            result.append(candidate)
    return result


def verify_integrity(candidate: StoredCandidate) -> None:
    """Fail if the source changed since it was generated."""
    actual = hashlib.sha256(candidate.source.encode("utf-8")).hexdigest()
    if actual != candidate.source_sha256:
        raise ReviewError(
            "the candidate file was modified after generation; regenerate it instead of approving"
        )


def _appended_history(
    metadata: dict[str, Any],
    state: CandidateStatus,
    *,
    note: str | None = None,
) -> list[dict[str, Any]]:
    history = [h for h in metadata.get("history", []) if isinstance(h, dict)]
    entry: dict[str, Any] = {
        "state": state.value,
        "at": datetime.now(UTC).isoformat(),
    }
    if note:
        entry["note"] = note
    history.append(entry)
    return history[-_MAX_HISTORY:]


def record_decision(
    store: CandidateStore,
    candidate: StoredCandidate,
    target: CandidateStatus,
    *,
    reviewer: str,
    reason: str | None,
    approved_path: str | None = None,
) -> None:
    """Persist a validated review decision (approve or reject)."""
    ensure_transition(candidate.status, target)
    updated = dict(candidate.metadata)
    updated["status"] = target.value
    updated["history"] = _appended_history(candidate.metadata, target, note=f"by {reviewer}")
    updated["review"] = {
        "decision": target.value,
        "reviewer": reviewer,
        "reason": reason,
        "decided_at": datetime.now(UTC).isoformat(),
        "approved_path": approved_path,
    }
    store.write_metadata(candidate.test_name, updated)


def record_execution(
    store: CandidateStore,
    candidate: StoredCandidate,
    *,
    passed: bool,
    duration_seconds: float = 0.0,
) -> CandidateStatus:
    """Record that an approved test ran: EXECUTED if it passed, else FAILED.

    Only approved tests can be executed. History gets an entry when the
    state changes; ``last_run`` always reflects the latest run.
    """
    target = CandidateStatus.EXECUTED if passed else CandidateStatus.FAILED
    ensure_transition(candidate.status, target)

    updated = dict(candidate.metadata)
    updated["status"] = target.value
    if candidate.status is not target:
        updated["history"] = _appended_history(candidate.metadata, target)
    updated["last_run"] = {
        "at": datetime.now(UTC).isoformat(),
        "passed": passed,
        "duration_seconds": round(max(0.0, float(duration_seconds)), 3),
    }
    store.write_metadata(candidate.test_name, updated)
    return target
