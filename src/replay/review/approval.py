"""Approve a candidate: verify it, write it into the suite, record it."""

from __future__ import annotations

from pathlib import Path

from replay.constants import DEFAULT_APPROVED_TESTS_DIRECTORY
from replay.exceptions import GenerationError, ReviewError
from replay.generators.store import CandidateStore
from replay.generators.validation import validate_generated_source
from replay.review.audit import AuditLog
from replay.review.duplicate import find_duplicates
from replay.review.lifecycle import (
    clean_text,
    ensure_transition,
    load_candidate,
    record_decision,
    verify_integrity,
)
from replay.review.manifest import add_manifest_entry
from replay.review.models import CandidateStatus, ReviewResult
from replay.review.safe_writer import write_approved_test
from replay.utils.text import safe_text

_MAX_SOURCE_BYTES = 200_000


def approve_candidate(
    store: CandidateStore,
    identifier: str,
    *,
    reviewer: str,
    project_root: Path,
    audit: AuditLog,
    approved_directory: Path = Path(DEFAULT_APPROVED_TESTS_DIRECTORY),
    acknowledge_low_confidence: bool = False,
    allow_duplicate: bool = False,
) -> ReviewResult:
    """Approve a candidate that needs review and add it to the tests.

    Retrying after a partial failure is safe: an identical file already on
    disk is accepted, and the state change is only recorded once.
    """
    reviewer = clean_text(reviewer, name="reviewer", max_length=100)
    candidate = load_candidate(store, identifier)

    if candidate.status is CandidateStatus.GENERATED:
        raise ReviewError(
            "this candidate is incomplete: nobody confirmed what the test "
            "should expect. Regenerate it with the status the fixed "
            "application should return: replay generate "
            f"{safe_text(candidate.snapshot_id)} --expect-status <code>"
        )
    ensure_transition(candidate.status, CandidateStatus.APPROVED)
    verify_integrity(candidate)

    if not candidate.complete:
        raise ReviewError(
            "this candidate has no confirmed expected behaviour and cannot be approved"
        )

    try:
        validate_generated_source(
            candidate.source,
            max_bytes=_MAX_SOURCE_BYTES,
            require_expectation=True,
        )
    except GenerationError as exc:
        raise ReviewError(f"candidate failed safety validation: {exc}") from exc

    if candidate.confidence_level == "low" and not acknowledge_low_confidence:
        raise ReviewError(
            "this candidate has low confidence; review its assumptions and "
            "confirm explicitly to approve it"
        )

    duplicates = find_duplicates(store, candidate)
    if duplicates and not allow_duplicate:
        first = duplicates[0]
        raise ReviewError(f"possible duplicate of {first.other_test_name}: {first.reason}")

    path, created = write_approved_test(
        project_root=project_root,
        approved_directory=approved_directory,
        filename=f"{candidate.test_name}.py",
        source=candidate.source,
    )

    relative = str(path.relative_to(Path(project_root).resolve()))

    add_manifest_entry(
        project_root,
        approved_directory,
        filename=path.name,
        sha256=candidate.source_sha256,
        candidate_id=candidate.candidate_id,
        snapshot_id=candidate.snapshot_id,
    )

    audit.append(
        "candidate_approved",
        candidate_id=candidate.candidate_id,
        test_name=candidate.test_name,
        snapshot_id=candidate.snapshot_id,
        reviewer=reviewer,
        source_sha256=candidate.source_sha256,
        confidence=candidate.confidence_level,
        expected_status=candidate.expected_status,
        low_confidence_acknowledged=acknowledge_low_confidence,
        duplicate_override=bool(duplicates),
        path=relative,
    )
    record_decision(
        store,
        candidate,
        CandidateStatus.APPROVED,
        reviewer=reviewer,
        reason=None,
        approved_path=relative,
    )

    return ReviewResult(
        test_name=candidate.test_name,
        candidate_id=candidate.candidate_id,
        status=CandidateStatus.APPROVED,
        reviewer=reviewer,
        approved_path=path,
        already_applied=not created,
    )
