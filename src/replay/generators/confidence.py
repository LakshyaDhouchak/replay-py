"""Confidence scoring for generated candidates."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from replay.generators.assumptions import Assumption, AssumptionCode


class ConfidenceLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True, slots=True)
class ConfidenceAssessment:
    level: ConfidenceLevel
    score: int
    reasons: tuple[str, ...]


_DEDUCTIONS: dict[AssumptionCode, tuple[int, str]] = {
    AssumptionCode.REDACTED_VALUES: (
        30,
        "Redacted values may change application behavior.",
    ),
    AssumptionCode.BODY_NOT_REPLAYABLE: (
        35,
        "The original request body could not be reproduced.",
    ),
    AssumptionCode.REQUEST_LIMITATION: (
        10,
        "The captured request had limitations.",
    ),
    AssumptionCode.BOUNDARY_CASES: (
        5,
        "Boundary cases assume neighbouring values behave alike.",
    ),
}


def assess_confidence(
    assumptions: tuple[Assumption, ...],
    *,
    status_code: int,
    has_traceback: bool,
    app_target_known: bool,
    expectation_confirmed: bool = False,
) -> ConfidenceAssessment:
    """Score how likely the test reproduces the original failure."""
    score = 100
    reasons: list[str] = []

    seen: set[AssumptionCode] = set()
    for assumption in assumptions:
        if assumption.code in seen and (assumption.code is not AssumptionCode.REQUEST_LIMITATION):
            continue
        seen.add(assumption.code)
        deduction = _DEDUCTIONS.get(assumption.code)
        if deduction:
            score -= deduction[0]
            reasons.append(deduction[1])

    if not expectation_confirmed:
        score -= 40
        reasons.append("The expected behaviour has not been confirmed.")

    if not has_traceback:
        score -= 10
        reasons.append("No traceback was captured to confirm the cause.")

    if not app_target_known:
        score -= 10
        reasons.append("The application target must be supplied by a fixture.")

    score = max(0, min(100, score))

    if AssumptionCode.BODY_NOT_REPLAYABLE in seen or not expectation_confirmed:
        level = ConfidenceLevel.LOW
    elif score >= 75:
        level = ConfidenceLevel.HIGH
    elif score >= 45:
        level = ConfidenceLevel.MEDIUM
    else:
        level = ConfidenceLevel.LOW

    if not reasons:
        reasons.append("Request was fully captured and replayable.")

    return ConfidenceAssessment(level, score, tuple(reasons))
