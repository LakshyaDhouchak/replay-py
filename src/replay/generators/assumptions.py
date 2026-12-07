"""Assumptions a reviewer must confirm before approving a test."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from replay.generators.base import GeneratorOptions
from replay.generators.boundaries import BoundaryCase
from replay.replay_engine.request_builder import ReplayRequest


class AssumptionCode(StrEnum):
    EXPECTED_BEHAVIOR = "expected_behavior"
    EXPECTED_BEHAVIOR_UNCONFIRMED = "expected_behavior_unconfirmed"
    BOUNDARY_CASES = "boundary_cases"
    APP_UNDER_TEST = "app_under_test"
    REDACTED_VALUES = "redacted_values"
    AUTH_OMITTED = "auth_omitted"
    BODY_NOT_REPLAYABLE = "body_not_replayable"
    EXTERNAL_STATE = "external_state"
    REQUEST_LIMITATION = "request_limitation"


@dataclass(frozen=True, slots=True)
class Assumption:
    code: AssumptionCode
    message: str


def contains_replacement(value: Any, replacement: str) -> bool:
    """Whether any string in JSON-like data contains the redaction marker."""
    if isinstance(value, str):
        return replacement in value
    if isinstance(value, Mapping):
        return any(
            contains_replacement(key, replacement) or contains_replacement(item, replacement)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(contains_replacement(item, replacement) for item in value)
    return False


def derive_assumptions(
    snapshot: Mapping[str, Any],
    request: ReplayRequest,
    options: GeneratorOptions,
    *,
    redacted_header_count: int,
    boundary_cases: tuple[BoundaryCase, ...] = (),
) -> tuple[Assumption, ...]:
    """List what the generator had to guess."""
    status = snapshot["response"]["status_code"]
    result: list[Assumption] = []

    expected = options.expected
    if expected is None:
        result.append(
            Assumption(
                AssumptionCode.EXPECTED_BEHAVIOR_UNCONFIRMED,
                "The expected behaviour has not been confirmed, so this "
                "candidate is incomplete and cannot be approved. Replay "
                "will not guess it. Regenerate with --expect-status set "
                "to the status the fixed application should return.",
            )
        )
    else:
        message = (
            f"You confirmed that the fixed application responds with status {expected.status_code}"
        )
        if expected.json_keys:
            message += f" and a JSON object containing {len(expected.json_keys)} required key(s)"
        message += ". Replay did not verify that this is correct."
        result.append(Assumption(AssumptionCode.EXPECTED_BEHAVIOR, message))
        if expected.status_code == status:
            result.append(
                Assumption(
                    AssumptionCode.EXPECTED_BEHAVIOR,
                    f"The expected status equals the captured status "
                    f"({status}), so this test may already pass on the "
                    "unfixed application and then proves nothing about the "
                    "failure. Check that this is intended.",
                )
            )

    if boundary_cases:
        names = ", ".join(sorted({case.field for case in boundary_cases}))
        result.append(
            Assumption(
                AssumptionCode.BOUNDARY_CASES,
                f"Boundary requests for field(s) {names} assume the same "
                "expected response applies to neighbouring values. Replay "
                "only knows the captured value; remove any case that does "
                "not hold before approving.",
            )
        )

    if options.app_target:
        result.append(
            Assumption(
                AssumptionCode.APP_UNDER_TEST,
                f"The application is importable as {options.app_target!r} "
                "and is an ASGI app (FastAPI or Starlette).",
            )
        )
    else:
        result.append(
            Assumption(
                AssumptionCode.APP_UNDER_TEST,
                "No app target was given. The test expects a pytest "
                "fixture named 'client' (a Starlette-style test client).",
            )
        )

    result.append(
        Assumption(
            AssumptionCode.EXTERNAL_STATE,
            "Databases, queues and other services the request depends on "
            "must be prepared or mocked by the test environment. Replay "
            "does not capture application state.",
        )
    )

    replacement = options.redact_replacement
    if (
        contains_replacement(request.body, replacement)
        or contains_replacement(request.query, replacement)
        or redacted_header_count
    ):
        result.append(
            Assumption(
                AssumptionCode.REDACTED_VALUES,
                "Some captured values were redacted for privacy. The test "
                "sends the placeholder (or omits the header), which may "
                "behave differently from the original request.",
            )
        )

    result.append(
        Assumption(
            AssumptionCode.AUTH_OMITTED,
            "Authentication and cookie headers are never copied into "
            "tests. If the endpoint needs them, add test credentials.",
        )
    )

    if not request.body_replayable:
        result.append(
            Assumption(
                AssumptionCode.BODY_NOT_REPLAYABLE,
                "The original request body could not be reproduced, so the test sends no body.",
            )
        )

    for limitation in request.limitations:
        result.append(Assumption(AssumptionCode.REQUEST_LIMITATION, limitation))

    return tuple(result)
