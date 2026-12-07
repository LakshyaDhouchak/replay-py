"""Run approved regression tests."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from replay.cli.output.console import error, info, success, warning, write
from replay.config.discovery import resolve_cli_config
from replay.constants import (
    DEFAULT_APPROVED_TESTS_DIRECTORY,
    DEFAULT_GENERATED_DIRECTORY,
)
from replay.exceptions import ReplayError
from replay.generators.store import CandidateStore
from replay.reporting.json_report import write_json_report
from replay.reporting.terminal import render_run_result
from replay.reporting.test_report import build_test_report
from replay.review.audit import AuditLog
from replay.review.execution import record_run
from replay.runner.ci import detect_ci, github_annotations
from replay.runner.execution_policy import ExecutionPolicy
from replay.runner.exit_codes import ExitCode, exit_code_for
from replay.runner.results import RunResult, RunStatus
from replay.runner.runner import ReplayRunner
from replay.sdk.configure import get_config, is_configured


def _record_lifecycle(args: Namespace, result: RunResult) -> None:
    """Move approved candidates to EXECUTED or FAILED, if tracked locally.

    Best effort: this never changes the exit code. A checkout without Replay's
    local storage (such as CI) has nothing to update and stays silent.
    """
    try:
        explicit = getattr(args, "config", None)
        config = (
            get_config() if explicit is None and is_configured() else resolve_cli_config(explicit)
        )
        generated = Path(config.storage.directory).expanduser() / DEFAULT_GENERATED_DIRECTORY
        if generated.is_symlink() or not generated.is_dir():
            return

        summary = record_run(
            CandidateStore(config.storage),
            AuditLog(config.storage),
            result,
        )
    except (ReplayError, OSError, ValueError) as exc:
        warning(f"Candidate states were not updated: {exc}")
        return

    for change in summary.changes:
        info(f"{change.test_name}: {change.before.value} -> {change.after.value}")


def execute(args: Namespace) -> int:
    """Verify and run approved tests. Exit code follows ``ExitCode``."""
    ci = detect_ci()

    strict = getattr(args, "strict", None)
    if strict is None:
        # CI (detected, or forced with --ci) must not silently ignore unlisted tests.
        strict = ci.is_ci or bool(getattr(args, "ci", False))

    approved_dir = Path(getattr(args, "approved_dir", None) or DEFAULT_APPROVED_TESTS_DIRECTORY)
    project_root = Path(getattr(args, "project_root", None) or Path.cwd())

    timeout = getattr(args, "timeout", None)

    try:
        policy = ExecutionPolicy(
            timeout_seconds=300.0 if timeout is None else timeout,
            scrub_secrets=not getattr(args, "keep_env_secrets", False),
            pass_env=tuple(getattr(args, "pass_env", None) or ()),
            fail_on_untracked=bool(strict),
            fail_on_no_tests=bool(getattr(args, "fail_on_no_tests", False)),
        )
    except ValueError as exc:
        error(str(exc))
        return int(ExitCode.USAGE)

    try:
        result = ReplayRunner(
            project_root,
            approved_directory=approved_dir,
            policy=policy,
        ).run(only=list(getattr(args, "tests", None) or ()) or None)
    except (ReplayError, OSError, ValueError) as exc:
        error(f"Could not run regression tests: {exc}")
        return int(ExitCode.RUNNER_ERROR)

    write(render_run_result(result, show_output=bool(getattr(args, "show_output", False))))

    _record_lifecycle(args, result)

    code = exit_code_for(
        result,
        fail_on_untracked=policy.fail_on_untracked,
        fail_on_no_tests=policy.fail_on_no_tests,
    )

    report_path = getattr(args, "json_report", None)
    if report_path:
        try:
            written = write_json_report(
                Path(report_path),
                build_test_report(
                    result,
                    exit_code=int(code),
                    approved_directory=approved_dir.as_posix(),
                ),
            )
            info(f"JSON report written to {written}")
        except (ReplayError, OSError) as exc:
            error(f"Could not write the JSON report: {exc}")
            return int(ExitCode.RUNNER_ERROR)

    if ci.provider == "github":
        for line in github_annotations(result, approved_dir.as_posix()):
            write(line)

    if code is ExitCode.SUCCESS and result.status is RunStatus.PASSED:
        success("Regression suite is green.")
    elif code is ExitCode.INTEGRITY and result.status is not RunStatus.BLOCKED:
        error(
            "Strict mode: some replay-named test files are not in the "
            "manifest. Approve them with 'replay approve' or remove them."
        )
    elif result.status is RunStatus.NO_TESTS:
        info("Generate and approve a candidate first: replay generate <id>")

    return int(code)
