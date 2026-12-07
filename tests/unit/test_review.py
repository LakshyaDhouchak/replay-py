"""Tests for the review workflow library."""

from __future__ import annotations

import json
import os

import pytest

from replay.config.models import StorageConfig
from replay.exceptions import ReviewError, SecurityPolicyError
from replay.generators import GeneratorOptions, PytestGenerator
from replay.generators.expectation import ExpectedBehavior
from replay.generators.store import CandidateStore
from replay.review.approval import approve_candidate
from replay.review.audit import AuditLog
from replay.review.lifecycle import list_candidates, load_candidate
from replay.review.models import CandidateStatus
from replay.review.rejection import reject_candidate
from replay.review.safe_writer import write_approved_test


def snapshot(snapshot_id="snap-1", path="/orders", status=500, body=None):
    return {
        "format": "replay.snapshot",
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "captured_at": "2026-12-05T10:00:00+00:00",
        "request": {
            "method": "POST",
            "url": f"https://example.test{path}",
            "headers": [["content-type", "application/json"]],
            "query": [],
            "body": body or {"kind": "json", "value": {"item": "book"}},
        },
        "response": {"status_code": status, "headers": [], "body": None},
        "failure": {"type": "X", "message": "m", "traceback": "tb"},
        "metadata": {},
    }


@pytest.fixture
def ctx(tmp_path):
    storage = StorageConfig(directory=tmp_path / ".replay")
    project = tmp_path / "project"
    project.mkdir()
    return {
        "store": CandidateStore(storage),
        "audit": AuditLog(storage),
        "project": project,
        "storage": storage,
    }


EXPECT_422 = ExpectedBehavior(422)


def add(ctx, snap=None, app="m.x:app", expected=EXPECT_422):
    candidate = PytestGenerator().generate(
        snap or snapshot(),
        GeneratorOptions(app_target=app, expected=expected),
    )
    ctx["store"].save(candidate)
    return candidate


def approve(ctx, candidate, **kwargs):
    return approve_candidate(
        ctx["store"],
        candidate.test_name,
        reviewer="alice",
        project_root=ctx["project"],
        audit=ctx["audit"],
        **kwargs,
    )


def test_approve_writes_identical_file_and_updates_state(ctx):
    candidate = add(ctx)
    result = approve(ctx, candidate)

    written = ctx["project"] / "tests" / "replay" / candidate.filename
    assert result.approved_path == written
    assert written.read_text() == candidate.source

    stored = load_candidate(ctx["store"], candidate.candidate_id)
    assert stored.status is CandidateStatus.APPROVED
    assert stored.metadata["review"]["reviewer"] == "alice"
    assert stored.metadata["review"]["approved_path"].endswith(candidate.filename)

    events = ctx["audit"].entries()
    assert [e["event"] for e in events] == ["candidate_approved"]
    assert events[0]["source_sha256"] == candidate.source_sha256


def test_cannot_approve_twice_or_after_rejection(ctx):
    candidate = add(ctx)
    approve(ctx, candidate)
    with pytest.raises(ReviewError):
        approve(ctx, candidate)

    other = add(ctx, snapshot("snap-2", "/other"))
    reject_candidate(
        ctx["store"],
        other.test_name,
        reviewer="bob",
        reason="not a real bug",
        audit=ctx["audit"],
    )
    with pytest.raises(ReviewError):
        approve(ctx, other)
    with pytest.raises(ReviewError):
        reject_candidate(
            ctx["store"],
            other.test_name,
            reviewer="bob",
            reason="again",
            audit=ctx["audit"],
        )


def test_tampered_candidate_is_refused(ctx):
    candidate = add(ctx)
    path = ctx["store"].directory / candidate.filename
    path.write_text(candidate.source + "\n# changed\n")

    with pytest.raises(ReviewError, match="modified after generation"):
        approve(ctx, candidate)
    assert not (ctx["project"] / "tests").exists()
    assert ctx["audit"].entries() == []


def test_tampered_with_matching_hash_still_fails_safety_validation(ctx):
    import hashlib

    candidate = add(ctx)
    evil = candidate.source + "\nimport os\n"
    (ctx["store"].directory / candidate.filename).write_text(evil)
    meta = ctx["store"].load_metadata(candidate.test_name)
    meta["source_sha256"] = hashlib.sha256(evil.encode()).hexdigest()
    ctx["store"].write_metadata(candidate.test_name, meta)

    with pytest.raises(ReviewError, match="safety validation"):
        approve(ctx, candidate)


def test_low_confidence_requires_acknowledgement(ctx):
    snap = snapshot(body={"kind": "json", "value": {"a": 1}, "truncated": True})
    candidate = add(ctx, snap)
    assert candidate.confidence.level.value == "low"

    with pytest.raises(ReviewError, match="low confidence"):
        approve(ctx, candidate)
    approve(ctx, candidate, acknowledge_low_confidence=True)
    assert ctx["audit"].entries()[0]["low_confidence_acknowledged"] is True


def test_duplicate_requests_are_blocked_unless_overridden(ctx):
    first = add(ctx, snapshot("snap-1"))
    approve(ctx, first)

    second = add(ctx, snapshot("snap-2"))  # same request, new snapshot
    assert second.request_fingerprint == first.request_fingerprint
    with pytest.raises(ReviewError, match="duplicate"):
        approve(ctx, second)

    approve(ctx, second, allow_duplicate=True)
    assert ctx["audit"].entries()[-1]["duplicate_override"] is True


def test_retry_after_partial_failure_is_safe(ctx):
    candidate = add(ctx)
    # Simulate: file written, then crash before state change.
    write_approved_test(
        project_root=ctx["project"],
        approved_directory=ctx["project"] / "tests" / "replay",
        filename=candidate.filename,
        source=candidate.source,
    )
    result = approve(ctx, candidate)
    assert result.already_applied
    assert load_candidate(ctx["store"], candidate.test_name).status is (CandidateStatus.APPROVED)


def test_reject_requires_reason_and_records_it(ctx):
    candidate = add(ctx)
    with pytest.raises(ReviewError):
        reject_candidate(
            ctx["store"],
            candidate.test_name,
            reviewer="bob",
            reason="   ",
            audit=ctx["audit"],
        )
    reject_candidate(
        ctx["store"],
        candidate.candidate_id,
        reviewer="bob",
        reason="flaky\ninjected line",
        audit=ctx["audit"],
    )
    stored = load_candidate(ctx["store"], candidate.test_name)
    assert stored.status is CandidateStatus.REJECTED
    assert "\n" not in stored.metadata["review"]["reason"]
    assert not (ctx["project"] / "tests").exists()


def test_identifier_must_be_name_or_candidate_id(ctx):
    add(ctx)
    for bad in ("../../x", "snap-1", "", "cand_xyz"):
        with pytest.raises(ReviewError):
            load_candidate(ctx["store"], bad)


def test_list_filters_by_status(ctx):
    a = add(ctx, snapshot("snap-1"))
    b = add(ctx, snapshot("snap-2", "/two"))
    approve(ctx, a)
    assert [c.test_name for c in list_candidates(ctx["store"], CandidateStatus.NEEDS_REVIEW)] == [
        b.test_name
    ]
    assert len(list_candidates(ctx["store"])) == 2


def test_audit_log_detects_tampering(ctx):
    a = add(ctx, snapshot("snap-1"))
    b = add(ctx, snapshot("snap-2", "/two"))
    approve(ctx, a)
    reject_candidate(ctx["store"], b.test_name, reviewer="bob", reason="no", audit=ctx["audit"])
    assert ctx["audit"].verify() is None

    lines = ctx["audit"].path.read_text().splitlines()
    first = json.loads(lines[0])
    first["reviewer"] = "mallory"
    lines[0] = json.dumps(first, sort_keys=True, ensure_ascii=True)
    ctx["audit"].path.write_text("\n".join(lines) + "\n")

    assert ctx["audit"].verify() is not None
    with pytest.raises(ReviewError):
        ctx["audit"].append("candidate_rejected", x=1)


def test_audit_log_detects_deleted_entry(ctx):
    for i in range(3):
        ctx["audit"].append("e", n=i)
    lines = ctx["audit"].path.read_text().splitlines()
    ctx["audit"].path.write_text("\n".join([lines[0], lines[2]]) + "\n")
    assert ctx["audit"].verify() is not None


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_audit_log_is_private(ctx):
    ctx["audit"].append("e")
    assert (ctx["audit"].path.stat().st_mode & 0o077) == 0


def test_writer_refuses_directory_outside_project(ctx, tmp_path):
    with pytest.raises(SecurityPolicyError):
        write_approved_test(
            project_root=ctx["project"],
            approved_directory=tmp_path / "elsewhere",
            filename="test_replay_a.py",
            source="x",
        )
    with pytest.raises(SecurityPolicyError):
        write_approved_test(
            project_root=ctx["project"],
            approved_directory=__import__("pathlib").Path("../escape"),
            filename="test_replay_a.py",
            source="x",
        )


def test_writer_refuses_symlinked_directory(ctx, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (ctx["project"] / "tests").symlink_to(outside)
    with pytest.raises(SecurityPolicyError):
        write_approved_test(
            project_root=ctx["project"],
            approved_directory=__import__("pathlib").Path("tests/replay"),
            filename="test_replay_a.py",
            source="x",
        )
    assert list(outside.iterdir()) == []


def test_writer_never_overwrites_and_rejects_bad_names(ctx):
    kwargs = dict(
        project_root=ctx["project"],
        approved_directory=__import__("pathlib").Path("tests/replay"),
    )
    path, created = write_approved_test(filename="test_replay_a.py", source="one", **kwargs)
    assert created and path.read_text() == "one"

    _, created = write_approved_test(filename="test_replay_a.py", source="one", **kwargs)
    assert not created

    with pytest.raises(SecurityPolicyError):
        write_approved_test(filename="test_replay_a.py", source="two", **kwargs)
    assert path.read_text() == "one"

    for bad in ("../x.py", "test_replay_a.txt", "conftest.py", "a/b.py"):
        with pytest.raises(SecurityPolicyError):
            write_approved_test(filename=bad, source="x", **kwargs)


def test_approval_records_hash_in_manifest(ctx):
    from pathlib import Path

    from replay.review.manifest import read_manifest

    candidate = add(ctx)
    approve(ctx, candidate)

    entries = read_manifest(ctx["project"], Path("tests/replay"))
    assert entries[candidate.filename].sha256 == candidate.source_sha256
    assert entries[candidate.filename].snapshot_id == candidate.snapshot_id
