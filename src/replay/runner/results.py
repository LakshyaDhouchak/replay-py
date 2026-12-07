"""Result models for regression runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class RunStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"  # integrity problem; nothing was run
    TIMED_OUT = "timed_out"
    ERROR = "error"  # pytest crashed or produced no usable result
    NO_TESTS = "no_tests"


class IssueKind(StrEnum):
    MODIFIED = "modified"  # file hash differs from the manifest
    MISSING = "missing"  # in the manifest but not on disk
    UNTRACKED = "untracked"  # replay-named file not in the manifest
    MANIFEST_INVALID = "manifest_invalid"
    UNSAFE_PATH = "unsafe_path"


@dataclass(frozen=True, slots=True)
class IntegrityIssue:
    kind: IssueKind
    filename: str
    detail: str


@dataclass(frozen=True, slots=True)
class TestOutcome:
    __test__ = False  # not a pytest test class

    nodeid: str
    outcome: str  # passed | failed | error | skipped
    duration_seconds: float = 0.0
    message: str = ""


@dataclass(frozen=True, slots=True)
class RunResult:
    status: RunStatus
    tests: tuple[TestOutcome, ...] = ()
    issues: tuple[IntegrityIssue, ...] = ()
    duration_seconds: float = 0.0
    pytest_exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    output_truncated: bool = False
    selected_files: tuple[str, ...] = field(default_factory=tuple)
    message: str = ""

    def count(self, outcome: str) -> int:
        return sum(1 for t in self.tests if t.outcome == outcome)

    @property
    def passed(self) -> int:
        return self.count("passed")

    @property
    def failed(self) -> int:
        return self.count("failed") + self.count("error")

    @property
    def skipped(self) -> int:
        return self.count("skipped")
