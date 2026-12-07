"""Process exit codes for ``replay run``."""

from __future__ import annotations

from enum import IntEnum

from replay.runner.results import IssueKind, RunResult, RunStatus


class ExitCode(IntEnum):
    SUCCESS = 0
    TESTS_FAILED = 1
    USAGE = 2
    INTEGRITY = 3
    TIMEOUT = 4
    RUNNER_ERROR = 5
    NO_TESTS = 6


def exit_code_for(
    result: RunResult,
    *,
    fail_on_untracked: bool = False,
    fail_on_no_tests: bool = False,
) -> ExitCode:
    """Map a run to the exit code CI should see.

    Integrity problems outrank test failures: a tampered suite's results
    cannot be trusted.
    """
    if result.status is RunStatus.BLOCKED:
        return ExitCode.INTEGRITY

    if fail_on_untracked and any(i.kind is IssueKind.UNTRACKED for i in result.issues):
        return ExitCode.INTEGRITY

    if result.status is RunStatus.TIMED_OUT:
        return ExitCode.TIMEOUT
    if result.status is RunStatus.ERROR:
        return ExitCode.RUNNER_ERROR
    if result.status is RunStatus.FAILED:
        return ExitCode.TESTS_FAILED
    if result.status is RunStatus.NO_TESTS:
        return ExitCode.NO_TESTS if fail_on_no_tests else ExitCode.SUCCESS
    return ExitCode.SUCCESS
