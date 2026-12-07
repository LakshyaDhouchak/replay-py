"""Continuous-integration detection and annotations."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, replace

from replay.runner.execution_policy import ExecutionPolicy
from replay.runner.results import IntegrityIssue, RunResult

_PROVIDERS = (
    ("GITHUB_ACTIONS", "github"),
    ("GITLAB_CI", "gitlab"),
    ("CIRCLECI", "circleci"),
    ("BUILDKITE", "buildkite"),
    ("TF_BUILD", "azure"),
    ("JENKINS_URL", "jenkins"),
)


@dataclass(frozen=True, slots=True)
class CIContext:
    is_ci: bool
    provider: str | None


def detect_ci(env: Mapping[str, str] | None = None) -> CIContext:
    source = os.environ if env is None else env
    for variable, provider in _PROVIDERS:
        if source.get(variable):
            return CIContext(True, provider)
    if source.get("CI", "").lower() in {"1", "true", "yes"}:
        return CIContext(True, "generic")
    return CIContext(False, None)


def strict_policy(policy: ExecutionPolicy) -> ExecutionPolicy:
    """CI should not silently ignore unlisted tests."""
    return replace(policy, fail_on_untracked=True)


def _escape(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(value: str) -> str:
    return _escape(value).replace(":", "%3A").replace(",", "%2C")


def github_annotations(result: RunResult, approved_directory: str) -> list[str]:
    """GitHub Actions workflow commands for failures and integrity issues."""
    lines = []
    for issue in result.issues:
        lines.append(_issue_line(issue, approved_directory))
    for test in result.tests:
        if test.outcome in {"failed", "error"}:
            lines.append(
                "::error title="
                f"{_escape_property('Replay regression failed')}::"
                f"{_escape(test.nodeid + ': ' + test.message)}"
            )
    return lines


def _issue_line(issue: IntegrityIssue, approved_directory: str) -> str:
    file_part = (
        f" file={_escape_property(approved_directory + '/' + issue.filename)}"
        if issue.filename
        else ""
    )
    level = "warning" if issue.kind.value in {"missing", "untracked"} else "error"
    return (
        f"::{level}{file_part} title="
        f"{_escape_property('Replay ' + issue.kind.value)}::"
        f"{_escape(issue.detail)}"
    )
