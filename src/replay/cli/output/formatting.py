"""Formatting helpers for Replay CLI output."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from replay.utils.text import safe_text


def format_snapshot_list(snapshots: list[dict[str, Any]]) -> str:
    """Format snapshot summaries as a readable table."""
    if not snapshots:
        return "No snapshots found."

    columns = ("SNAPSHOT ID", "METHOD", "STATUS", "FAILURE", "CAPTURED")
    rows: list[tuple[str, ...]] = []

    for snapshot in snapshots:
        request = _mapping(snapshot.get("request"))
        response = _mapping(snapshot.get("response"))
        failure = _mapping(snapshot.get("failure"))

        snapshot_id = str(snapshot.get("snapshot_id", "unknown"))
        method = str(request.get("method", "-"))
        status = str(response.get("status_code", "-"))
        failure_type = str(failure.get("type", failure.get("exception_type", "-")))
        captured_at = str(snapshot.get("captured_at", "-"))

        rows.append(
            (
                snapshot_id,
                method,
                status,
                failure_type,
                captured_at,
            )
        )

    widths = [
        max(len(columns[index]), *(len(row[index]) for row in rows))
        for index in range(len(columns))
    ]

    header = "  ".join(columns[index].ljust(widths[index]) for index in range(len(columns)))
    separator = "  ".join("-" * width for width in widths)

    lines = [header, separator]

    for row in rows:
        lines.append("  ".join(row[index].ljust(widths[index]) for index in range(len(columns))))

    return "\n".join(lines)


def format_snapshot_detail(snapshot: Mapping[str, Any]) -> str:
    """Format one snapshot as readable JSON."""
    return json.dumps(
        snapshot,
        indent=2,
        ensure_ascii=False,
        sort_keys=True,
    )


def _mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    return {}


_HISTORY_LINES = 8


def _expectation_text(candidate: Any) -> str:
    """One line describing what the test expects (or that nothing is)."""
    if not candidate.complete:
        return "not confirmed - candidate is incomplete"
    expected = candidate.expected_behavior or {}
    text = f"status {safe_text(expected.get('status_code', '?'))}"
    keys = expected.get("json_keys") or []
    if keys:
        text += " and JSON keys " + ", ".join(safe_text(k) for k in keys)
    return text


def format_candidate_list(candidates: list[Any]) -> str:
    """Format candidates as a table."""
    if not candidates:
        return "No candidates found."

    columns = ("TEST", "STATUS", "EXPECTS", "CONFIDENCE", "SNAPSHOT")
    rows = [
        (
            safe_text(c.test_name),
            c.status.value,
            "-" if c.expected_status is None else str(c.expected_status),
            f"{safe_text(c.confidence_level)} ({c.confidence_score})",
            safe_text(c.snapshot_id),
        )
        for c in candidates
    ]
    widths = [max(len(columns[i]), *(len(r[i]) for r in rows)) for i in range(len(columns))]
    lines = ["  ".join(c.ljust(widths[i]) for i, c in enumerate(columns))]
    lines += ["  ".join(v.ljust(widths[i]) for i, v in enumerate(row)) for row in rows]
    return "\n".join(lines)


def format_candidate_detail(
    candidate: Any,
    *,
    include_source: bool = True,
    integrity_ok: bool = True,
) -> str:
    """Format everything a reviewer needs to judge one candidate."""
    lines = [
        f"Test:        {safe_text(candidate.test_name)}",
        f"Candidate:   {safe_text(candidate.candidate_id)}",
        f"Snapshot:    {safe_text(candidate.snapshot_id)}",
        f"Status:      {candidate.status.value}" + ("" if candidate.complete else "  (INCOMPLETE)"),
        f"Expects:     {_expectation_text(candidate)}",
        f"Confidence:  {safe_text(candidate.confidence_level)} ({candidate.confidence_score}/100)",
    ]

    if not integrity_ok:
        lines.append("WARNING:     this file was modified after generation and cannot be approved.")

    reasons = candidate.metadata.get("confidence", {}).get("reasons", [])
    for reason in reasons:
        lines.append(f"  - {safe_text(reason)}")

    lines.append("")
    lines.append("Assumptions to confirm:")
    for item in candidate.assumptions:
        lines.append(f"  - {safe_text(_mapping(item).get('message', ''))}")

    lines.append("")
    lines.append("Evidence:")
    for item in candidate.evidence:
        lines.append(f"  - {safe_text(_mapping(item).get('description', ''))}")

    if candidate.boundary_cases:
        lines.append("")
        lines.append("Boundary cases (assumed, not confirmed):")
        for case in candidate.boundary_cases:
            data = _mapping(case)
            lines.append(
                f"  - {safe_text(data.get('field', '?'))} = {safe_text(data.get('value', '?'))}"
            )

    if candidate.history:
        lines.append("")
        lines.append("History:")
        for entry in candidate.history[-_HISTORY_LINES:]:
            data = _mapping(entry)
            note = f" - {safe_text(data['note'])}" if data.get("note") else ""
            lines.append(
                f"  {safe_text(data.get('at', '?'))[:19]}  "
                f"{safe_text(data.get('state', '?'))}{note}"
            )

    last_run = candidate.metadata.get("last_run")
    if isinstance(last_run, Mapping):
        verdict = "passed" if last_run.get("passed") else "FAILED"
        lines.append(f"Last run: {verdict} at {safe_text(last_run.get('at', '?'))[:19]}")

    review = candidate.metadata.get("review")
    if isinstance(review, Mapping):
        lines.append("")
        lines.append(
            f"Reviewed by {safe_text(review.get('reviewer', '?'))} "
            f"at {safe_text(review.get('decided_at', '?'))}"
        )
        if review.get("reason"):
            lines.append(f"Reason: {safe_text(review['reason'])}")

    if include_source:
        lines += [
            "",
            "--- test source ---",
            safe_text(candidate.source).rstrip("\n"),
            "--- end ---",
        ]

    return "\n".join(lines)
