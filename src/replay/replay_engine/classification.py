"""Classification of replay preflight failures."""

from __future__ import annotations

from enum import StrEnum


class FailureCategory(StrEnum):
    SNAPSHOT = "snapshot"
    REQUEST = "request"
    POLICY = "policy"
    SANDBOX = "sandbox"
    EXECUTION = "execution"
    UNKNOWN = "unknown"


_DIAGNOSTIC_CATEGORIES = {
    "INVALID_SNAPSHOT_ID": FailureCategory.SNAPSHOT,
    "SNAPSHOT_LOAD_FAILED": FailureCategory.SNAPSHOT,
    "INVALID_SNAPSHOT": FailureCategory.SNAPSHOT,
    "SNAPSHOT_IDENTITY_MISMATCH": FailureCategory.SNAPSHOT,
    "REQUEST_RECONSTRUCTION_FAILED": FailureCategory.REQUEST,
    "SANDBOX_POLICY_REJECTED": FailureCategory.POLICY,
    "SANDBOX_CHECK_FAILED": FailureCategory.SANDBOX,
    "SANDBOX_UNAVAILABLE": FailureCategory.SANDBOX,
    "EXECUTION_PIPELINE_UNAVAILABLE": FailureCategory.EXECUTION,
}


def classify_diagnostic(code: str) -> FailureCategory:
    """Return the category associated with a diagnostic code."""
    return _DIAGNOSTIC_CATEGORIES.get(
        code,
        FailureCategory.UNKNOWN,
    )
