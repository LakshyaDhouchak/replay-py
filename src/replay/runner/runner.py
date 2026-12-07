"""Run approved regression tests."""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from pathlib import Path

from replay.constants import DEFAULT_APPROVED_TESTS_DIRECTORY
from replay.runner.approved_tests import discover_approved_tests
from replay.runner.execution_policy import ExecutionPolicy, build_environment
from replay.runner.pytest_adapter import (
    build_command,
    parse_junit,
    run_process,
)
from replay.runner.results import RunResult, RunStatus

# pytest's own exit codes
_PYTEST_OK = 0
_PYTEST_TESTS_FAILED = 1


def _text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


class ReplayRunner:
    """Verify approved tests against the manifest, then run only those.

    Fail-closed: if any approved file was modified, nothing is run.
    """

    def __init__(
        self,
        project_root: Path,
        *,
        approved_directory: Path = Path(DEFAULT_APPROVED_TESTS_DIRECTORY),
        policy: ExecutionPolicy | None = None,
    ) -> None:
        self.project_root = Path(project_root).resolve()
        self.approved_directory = Path(approved_directory)
        self.policy = policy or ExecutionPolicy()

    def run(self, only: Sequence[str] | None = None) -> RunResult:
        """Run all approved tests, or just those named in ``only``.

        ``only`` holds test names (``test_replay_...``) or filenames.
        """
        approved = discover_approved_tests(self.project_root, self.approved_directory)

        if approved.blocking:
            return RunResult(
                status=RunStatus.BLOCKED,
                issues=approved.issues,
                message=("Approved tests failed integrity checks. Nothing was run."),
            )

        tests = list(approved.verified)

        if only:
            wanted = {(n[:-3] if n.endswith(".py") else n) for n in only}
            known = {t.filename[:-3] for t in tests}
            unknown = sorted(wanted - known)
            if unknown:
                return RunResult(
                    status=RunStatus.ERROR,
                    issues=approved.issues,
                    message="Not an approved test: " + ", ".join(unknown),
                )
            tests = [t for t in tests if t.filename[:-3] in wanted]

        if not tests:
            return RunResult(
                status=RunStatus.NO_TESTS,
                issues=approved.issues,
                message="There are no approved tests to run.",
            )

        files = tuple(t.relative_path for t in tests)

        with tempfile.TemporaryDirectory(prefix="replay-run-") as scratch:
            junit_path = Path(scratch) / "junit.xml"
            process = run_process(
                build_command(files, junit_path, self.project_root),
                cwd=self.project_root,
                env=build_environment(self.policy),
                timeout=self.policy.timeout_seconds,
                max_output_bytes=self.policy.max_output_bytes,
            )
            outcomes = parse_junit(junit_path)

        def result(status: RunStatus, message: str = "") -> RunResult:
            return RunResult(
                status=status,
                message=message,
                tests=outcomes,
                issues=approved.issues,
                duration_seconds=process.duration_seconds,
                pytest_exit_code=process.returncode,
                stdout=_text(process.stdout),
                stderr=_text(process.stderr),
                output_truncated=process.truncated,
                selected_files=files,
            )

        if process.timed_out:
            return result(
                RunStatus.TIMED_OUT,
                f"Timed out after {self.policy.timeout_seconds:g} "
                "seconds; the test process was killed.",
            )

        if process.returncode not in (_PYTEST_OK, _PYTEST_TESTS_FAILED) or not outcomes:
            return result(
                RunStatus.ERROR,
                f"pytest did not complete normally (exit code {process.returncode}).",
            )

        failed = any(o.outcome in {"failed", "error"} for o in outcomes)
        return result(RunStatus.FAILED if failed else RunStatus.PASSED)
