"""Build a report from a test run."""

from __future__ import annotations

from datetime import UTC, datetime

from replay.reporting.models import TestRunReport
from replay.runner.results import RunResult


def build_test_report(
    result: RunResult,
    *,
    exit_code: int,
    approved_directory: str,
) -> TestRunReport:
    return TestRunReport(
        generated_at=datetime.now(UTC).isoformat(),
        status=result.status.value,
        exit_code=int(exit_code),
        duration_seconds=round(result.duration_seconds, 3),
        passed=result.passed,
        failed=result.failed,
        skipped=result.skipped,
        approved_directory=approved_directory,
        tests=result.tests,
        issues=result.issues,
        message=result.message,
        output_truncated=result.output_truncated,
    )
