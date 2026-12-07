"""Generate a regression test candidate from a stored snapshot."""

from __future__ import annotations

from argparse import Namespace

from replay.cli.output.console import error, info, success, warning, write
from replay.config.models import ReplayConfig
from replay.exceptions import ReplayError
from replay.generators.base import GeneratorOptions
from replay.generators.expectation import ExpectedBehavior
from replay.generators.pytest_generator import PytestGenerator
from replay.generators.store import CandidateStore
from replay.sdk.configure import get_config
from replay.snapshots.storage import SnapshotStore
from replay.utils.text import safe_text


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
) -> int:
    """Generate a candidate test. Nothing is added to the test suite."""
    snapshot_id = str(args.snapshot_id).strip()

    if not snapshot_id:
        error("A snapshot ID is required.")
        return 2

    selected = config if config is not None else get_config()

    expect_status = getattr(args, "expect_status", None)
    json_keys = tuple(getattr(args, "expect_json_key", None) or ())

    if expect_status is None and json_keys:
        error("--expect-json-key needs --expect-status.")
        return 2

    try:
        expected = ExpectedBehavior(expect_status, json_keys) if expect_status is not None else None
        options = GeneratorOptions(
            app_target=getattr(args, "app", None),
            redact_replacement=selected.privacy.redact_replacement,
            expected=expected,
            boundary_cases=bool(getattr(args, "boundary", False)),
        )
    except ValueError as exc:
        error(str(exc))
        return 2

    try:
        snapshot_store = SnapshotStore(selected.storage)
        snapshot_path = snapshot_store.path_for(snapshot_id)

        if snapshot_path.is_symlink():
            error("Refusing to read a symlinked snapshot.")
            return 1

        if not snapshot_path.is_file():
            error(f"Snapshot not found: {snapshot_id}")
            return 1

        snapshot = snapshot_store.load(snapshot_id)
        candidate = PytestGenerator().generate(snapshot, options)

        if getattr(args, "stdout", False):
            write(candidate.source.rstrip("\n"))
            if not candidate.complete:
                warning(_incomplete_notice(snapshot_id))
            return 0

        result = CandidateStore(selected.storage).save(
            candidate,
            force=bool(getattr(args, "force", False)),
        )
    except (ReplayError, OSError, ValueError, TypeError) as exc:
        error(f"Could not generate a test: {exc}")
        return 1

    if result.created:
        success("Generated a test candidate.")
    else:
        info("An identical candidate already exists; nothing changed.")

    info(f"Candidate ID: {candidate.candidate_id}")
    info(f"Test file: {result.source_path}")
    if candidate.complete:
        info("State: needs_review (expected behaviour confirmed)")
    else:
        info("State: generated (INCOMPLETE - expected behaviour unconfirmed)")
    info(f"Confidence: {candidate.confidence.level.value} ({candidate.confidence.score}/100)")
    for reason in candidate.confidence.reasons:
        info(f"  - {reason}")

    if options.boundary_cases:
        if candidate.boundary_cases:
            info(
                f"Boundary cases added: {len(candidate.boundary_cases)} (see the assumptions below)"
            )
        else:
            info("No boundary cases added: this snapshot gives no evidence for any.")

    info("Assumptions to confirm:")
    for assumption in candidate.assumptions:
        info(f"  - {assumption.message}")

    if not candidate.complete:
        warning(_incomplete_notice(snapshot_id))
    warning("Nothing was added to your test suite. Review this candidate before approving it.")
    return 0


def _incomplete_notice(snapshot_id: str) -> str:
    return (
        "This candidate is INCOMPLETE and cannot be approved. Confirm what "
        "the fixed application should return, for example: "
        f"replay generate {safe_text(snapshot_id)} --expect-status 422"
    )
