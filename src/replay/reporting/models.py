"""Report data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from replay.replay_engine.diagnostics import ReplayDiagnostic
from replay.runner.results import IntegrityIssue, TestOutcome

REPORT_FORMAT = "replay.report"
REPORT_VERSION = 1


@dataclass(frozen=True, slots=True)
class TestRunReport:
    """Result of ``replay run``."""

    __test__ = False

    generated_at: str
    status: str
    exit_code: int
    duration_seconds: float
    passed: int
    failed: int
    skipped: int
    approved_directory: str
    tests: tuple[TestOutcome, ...] = ()
    issues: tuple[IntegrityIssue, ...] = ()
    message: str = ""
    output_truncated: bool = False


@dataclass(frozen=True, slots=True)
class ReproductionReport:
    """Result of ``replay reproduce --execute``."""

    generated_at: str
    snapshot_id: str
    status: str
    command: tuple[str, ...]
    exit_code: int | None
    duration_seconds: float
    diagnostics: tuple[ReplayDiagnostic, ...] = ()
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True, slots=True)
class ProjectSummary:
    """Overview of Replay's state for a project."""

    generated_at: str
    snapshots: int
    candidates: dict[str, int] = field(default_factory=dict)
    unreadable_candidates: int = 0
    approved_tests: int = 0
    approved_issues: tuple[IntegrityIssue, ...] = ()
    audit_entries: int = 0
    audit_intact: bool = True
    audit_problem: str | None = None
    recent_events: tuple[dict[str, Any], ...] = ()
