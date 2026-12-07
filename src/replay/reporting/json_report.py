"""Machine-readable JSON reports.

Raw process output is never included: it can contain sensitive data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from replay.exceptions import StorageError
from replay.reporting.models import (
    REPORT_FORMAT,
    REPORT_VERSION,
    ProjectSummary,
    ReproductionReport,
    TestRunReport,
)
from replay.utils.filesystem import atomic_write_bytes


def _issue(issue: Any) -> dict[str, str]:
    return {
        "kind": issue.kind.value,
        "filename": issue.filename,
        "detail": issue.detail,
    }


def report_to_dict(
    report: TestRunReport | ReproductionReport | ProjectSummary,
) -> dict[str, Any]:
    """Stable, versioned dictionary for a report."""
    base = {"format": REPORT_FORMAT, "version": REPORT_VERSION}

    if isinstance(report, TestRunReport):
        return {
            **base,
            "kind": "test_run",
            "generated_at": report.generated_at,
            "status": report.status,
            "exit_code": report.exit_code,
            "duration_seconds": report.duration_seconds,
            "counts": {
                "passed": report.passed,
                "failed": report.failed,
                "skipped": report.skipped,
            },
            "approved_directory": report.approved_directory,
            "message": report.message,
            "output_truncated": report.output_truncated,
            "tests": [
                {
                    "id": t.nodeid,
                    "outcome": t.outcome,
                    "duration_seconds": round(t.duration_seconds, 3),
                    "message": t.message,
                }
                for t in report.tests
            ],
            "issues": [_issue(i) for i in report.issues],
        }

    if isinstance(report, ReproductionReport):
        return {
            **base,
            "kind": "reproduction",
            "generated_at": report.generated_at,
            "snapshot_id": report.snapshot_id,
            "status": report.status,
            "command": list(report.command),
            "exit_code": report.exit_code,
            "duration_seconds": report.duration_seconds,
            "diagnostics": [
                {
                    "code": d.code,
                    "message": d.message,
                    "severity": d.severity.value,
                    "retryable": d.retryable,
                }
                for d in report.diagnostics
            ],
        }

    if isinstance(report, ProjectSummary):
        return {
            **base,
            "kind": "project_summary",
            "generated_at": report.generated_at,
            "snapshots": report.snapshots,
            "candidates": dict(report.candidates),
            "unreadable_candidates": report.unreadable_candidates,
            "approved_tests": report.approved_tests,
            "approved_issues": [_issue(i) for i in report.approved_issues],
            "audit": {
                "entries": report.audit_entries,
                "intact": report.audit_intact,
                "problem": report.audit_problem,
            },
            "recent_events": [dict(e) for e in report.recent_events],
        }

    raise TypeError(f"unsupported report type: {type(report).__name__}")


def report_to_json(report: Any) -> str:
    return json.dumps(report_to_dict(report), indent=2, sort_keys=True)


def write_json_report(path: Path, report: Any) -> Path:
    """Atomically write a report. Refuses symlinks and directories."""
    destination = Path(path)
    if destination.is_symlink():
        raise StorageError("refusing to write a report through a symlink")
    if destination.is_dir():
        raise StorageError("report path is a directory")
    parent = destination.parent
    if parent.is_symlink():
        raise StorageError("report directory must not be a symlink")
    return atomic_write_bytes(destination, (report_to_json(report) + "\n").encode("utf-8"))
