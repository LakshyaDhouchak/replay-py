"""Boundary cases, derived only from evidence in the captured request.

A boundary case is an extra request next to the captured one. Replay adds
one only when the snapshot itself shows the value at an edge, and it never
invents what the answer should be: the developer's confirmed expectation is
applied to the neighbouring value, and the candidate lists that as an
assumption the reviewer must accept or remove.

Current rule: a top-level integer field of a replayable JSON body that was
captured negative gets the nearest negative integer, -1 (when the capture
was not already -1). Floats, strings, nested fields, redacted values and
queries are never used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from replay.replay_engine.request_builder import ReplayRequest

MAX_BOUNDARY_CASES = 5

_FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


@dataclass(frozen=True, slots=True)
class BoundaryCase:
    """One neighbouring value to try. ``reason`` never contains values."""

    field: str
    value: int
    reason: str


def derive_boundary_cases(request: ReplayRequest) -> tuple[BoundaryCase, ...]:
    """Boundary cases the captured request supports (possibly none)."""
    if request.body_kind != "json" or not request.body_replayable:
        return ()
    body = request.body
    if not isinstance(body, dict):
        return ()

    cases: list[BoundaryCase] = []
    for name, value in body.items():
        if len(cases) >= MAX_BOUNDARY_CASES:
            break
        if not isinstance(name, str) or not _FIELD_NAME.fullmatch(name):
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        if value < 0 and value != -1:
            cases.append(
                BoundaryCase(
                    field=name,
                    value=-1,
                    reason=(
                        f"Field {name!r} was captured with a negative "
                        "value; -1 is the nearest negative integer."
                    ),
                )
            )
    return tuple(cases)
