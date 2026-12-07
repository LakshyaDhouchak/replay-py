"""Terminal rendering of reports."""

from __future__ import annotations

from typing import Any

from replay.replay_engine.reproduction import ReproductionResult, ReproductionStatus
from replay.reporting.models import (
    ProjectSummary,
    ReproductionReport,
)
from replay.utils.text import safe_text

_OUTPUT_TAIL_LINES = 60

_STATUS_HEADLINES = {
    "passed": "All approved regression tests passed.",
    "failed": "Regression tests FAILED.",
    "blocked": "BLOCKED: approved tests failed integrity checks.",
    "timed_out": "Run TIMED OUT.",
    "error": "Run could not complete.",
    "no_tests": "No approved regression tests to run.",
}


def render_run_result(result: Any, *, show_output: bool = False) -> str:
    """Human-readable summary of a ReplayRunner result."""
    lines = [_STATUS_HEADLINES.get(result.status.value, result.status.value)]

    if result.message:
        lines.append(safe_text(result.message))

    if result.tests:
        lines.append(
            f"{result.passed} passed, {result.failed} failed, "
            f"{result.skipped} skipped in {result.duration_seconds:.2f}s"
        )

    failing = [t for t in result.tests if t.outcome in {"failed", "error"}]
    if failing:
        lines.append("")
        lines.append("Failures:")
        for test in failing:
            detail = f" - {safe_text(test.message)}" if test.message else ""
            lines.append(f"  {safe_text(test.nodeid)}{detail}")

    if result.issues:
        lines.append("")
        lines.append("Integrity findings:")
        for issue in result.issues:
            name = safe_text(issue.filename) or "(manifest)"
            lines.append(f"  [{issue.kind.value}] {name}: {safe_text(issue.detail)}")

    wanted_output = show_output or result.status.value in {
        "failed",
        "timed_out",
        "error",
    }
    if wanted_output and (result.stdout or result.stderr):
        combined = "\n".join(part for part in (result.stdout, result.stderr) if part).splitlines()
        tail = combined[-_OUTPUT_TAIL_LINES:]
        lines.append("")
        lines.append(
            f"pytest output (last {len(tail)} of {len(combined)} lines"
            + (", truncated" if result.output_truncated else "")
            + "):"
        )
        lines.extend(f"  {safe_text(line)}" for line in tail)

    return "\n".join(lines)


def render_summary(summary: ProjectSummary) -> str:
    """Human-readable project overview."""
    c = summary.candidates
    lines = [
        "Replay project summary",
        f"  Snapshots captured:   {summary.snapshots}",
        "  Candidates:           "
        f"{c.get('generated', 0)} incomplete, "
        f"{c.get('needs_review', 0)} need review, "
        f"{c.get('approved', 0)} approved, "
        f"{c.get('executed', 0)} executed, "
        f"{c.get('failed', 0)} failed, "
        f"{c.get('rejected', 0)} rejected",
        f"  Approved tests:       {summary.approved_tests} verified",
    ]
    if summary.unreadable_candidates:
        lines.append(
            f"  WARNING: {summary.unreadable_candidates} candidate(s) have unreadable metadata"
        )

    if summary.audit_intact:
        lines.append(f"  Audit log:            intact, {summary.audit_entries} entries")
    else:
        lines.append(
            f"  Audit log:            FAILED VERIFICATION - {safe_text(summary.audit_problem)}"
        )

    if summary.approved_issues:
        lines += ["", "Approved-test findings:"]
        for issue in summary.approved_issues:
            name = safe_text(issue.filename) or "(manifest)"
            lines.append(f"  [{issue.kind.value}] {name}: {safe_text(issue.detail)}")

    if summary.recent_events:
        lines += ["", "Recent decisions:"]
        for event in summary.recent_events:
            what = str(event.get("event", "")).replace("candidate_", "")
            extra = f" - {event['reason']}" if event.get("reason") else ""
            lines.append(
                f"  {safe_text(event.get('time', '?'))[:19]}  "
                f"{safe_text(what)}  "
                f"{safe_text(event.get('test_name', '?'))}  "
                f"by {safe_text(event.get('reviewer', '?'))}"
                f"{safe_text(extra)}"
            )
    return "\n".join(lines)


def render_reproduction(
    report: ReproductionReport,
    *,
    show_output: bool = True,
) -> str:
    """Human-readable result of a sandboxed execution."""
    headline = {
        "succeeded": "Sandboxed command finished successfully.",
        "failed": "Sandboxed command FAILED.",
        "blocked": "BLOCKED: nothing was executed.",
        "timed_out": "Sandboxed command TIMED OUT.",
        "not_run": "Nothing was executed.",
    }.get(report.status, report.status)

    lines = [
        headline,
        f"Snapshot: {safe_text(report.snapshot_id)}",
        "Command:  " + " ".join(safe_text(p) for p in report.command),
    ]
    if report.exit_code is not None:
        lines.append(f"Exit code: {report.exit_code} ({report.duration_seconds:.2f}s)")
    for d in report.diagnostics:
        lines.append(f"[{d.severity.value}] {d.code}: {safe_text(d.message)}")

    if show_output:
        for label, text in (
            ("stdout", report.stdout),
            ("stderr", report.stderr),
        ):
            if text.strip():
                tail = text.splitlines()[-_OUTPUT_TAIL_LINES:]
                lines += ["", f"{label}:"]
                lines.extend(f"  {safe_text(line)}" for line in tail)
    return "\n".join(lines)


_RESULT_HEADLINES = {
    ReproductionStatus.REPRODUCED: "REPRODUCED",
    ReproductionStatus.PARTIALLY_REPRODUCED: "PARTIALLY REPRODUCED",
    ReproductionStatus.NOT_REPRODUCED: "NOT REPRODUCED",
    ReproductionStatus.INSUFFICIENT_INFORMATION: "INSUFFICIENT INFORMATION",
    ReproductionStatus.ENVIRONMENT_MISMATCH: "ENVIRONMENT MISMATCH",
    ReproductionStatus.EXTERNAL_DEPENDENCY_UNAVAILABLE: "EXTERNAL DEPENDENCY UNAVAILABLE",
    ReproductionStatus.SECURITY_RESTRICTION: "SECURITY RESTRICTION",
}


def render_reproduction_result(result: ReproductionResult) -> str:
    """Human-readable report of an in-process reproduction."""
    lines = [
        f"Result: {_RESULT_HEADLINES[result.status]}",
        safe_text(result.meaning),
        "",
        f"Snapshot: {safe_text(result.snapshot_id)}",
        f"Request:  {safe_text(result.request_line)}",
    ]
    if result.app_target:
        lines.append(f"App:      {safe_text(result.app_target)}")
    lines.append(
        f"Captured: status {result.captured_status}, {safe_text(result.captured_failure_type)}"
    )
    if result.timed_out:
        lines.append(f"Replayed: timed out after {result.duration_seconds:.1f}s")
    elif result.replayed_status is not None:
        what = safe_text(result.replayed_exception_type) or "no exception"
        where = (
            f" at {safe_text(result.replayed_exception_origin)}"
            if result.replayed_exception_origin
            else ""
        )
        lines.append(f"Replayed: status {result.replayed_status}, {what}{where}")
    else:
        lines.append("Replayed: no response")

    if result.checks:
        lines += ["", "Comparison:"]
        for check in result.checks:
            mark = {True: "match", False: "DIFFERENT", None: "unknown"}[check.matched]
            lines.append(
                f"  {check.name:<15} {mark:<9} captured={safe_text(check.captured)}"
                f"  replayed={safe_text(check.replayed)}"
            )

    if result.diagnostics:
        lines += ["", "Diagnostics:"]
        for d in result.diagnostics:
            lines.append(f"  [{d.severity.value}] {d.code}: {safe_text(d.message)}")

    lines += ["", f"Finished in {result.duration_seconds:.2f}s."]
    return "\n".join(lines)
