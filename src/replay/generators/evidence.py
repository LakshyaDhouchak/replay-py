"""Evidence: facts from the snapshot that support a generated test."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from replay.generators.boundaries import BoundaryCase
from replay.replay_engine.request_builder import ReplayRequest


class EvidenceKind(StrEnum):
    REQUEST_LINE = "request_line"
    REQUEST_QUERY = "request_query"
    REQUEST_BODY = "request_body"
    RESPONSE_STATUS = "response_status"
    FAILURE_TYPE = "failure_type"
    TRACEBACK = "traceback"
    BOUNDARY = "boundary"


@dataclass(frozen=True, slots=True)
class Evidence:
    """One observed fact. Descriptions never contain captured values."""

    kind: EvidenceKind
    description: str


def collect_evidence(
    snapshot: Mapping[str, Any],
    request: ReplayRequest,
    boundary_cases: tuple[BoundaryCase, ...] = (),
) -> tuple[Evidence, ...]:
    """Collect descriptive evidence without copying sensitive values."""
    failure = snapshot["failure"]
    response = snapshot["response"]

    items = [
        Evidence(
            EvidenceKind.REQUEST_LINE,
            f"Captured a {request.method} request.",
        ),
        Evidence(
            EvidenceKind.RESPONSE_STATUS,
            f"The application responded with status {response['status_code']}.",
        ),
        Evidence(
            EvidenceKind.FAILURE_TYPE,
            f"Failure was recorded as {str(failure['type'])[:100]!r}.",
        ),
    ]

    if request.query:
        items.append(
            Evidence(
                EvidenceKind.REQUEST_QUERY,
                f"Request had {len(request.query)} query parameter(s).",
            )
        )

    if request.body_kind != "empty":
        state = "replayable" if request.body_replayable else "not replayable"
        items.append(
            Evidence(
                EvidenceKind.REQUEST_BODY,
                f"Request body was captured as {request.body_kind} ({state}).",
            )
        )

    if failure.get("traceback"):
        items.append(
            Evidence(
                EvidenceKind.TRACEBACK,
                "A traceback was captured for this failure.",
            )
        )

    for case in boundary_cases:
        items.append(Evidence(EvidenceKind.BOUNDARY, case.reason))

    return tuple(items)
