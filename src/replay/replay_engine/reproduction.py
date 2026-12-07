"""Result models for in-process request reproduction.

A reproduction answers one question: when the request captured in a snapshot
is sent to the application again, does the same failure happen?
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from replay.replay_engine.diagnostics import ReplayDiagnostic

REPRODUCTION_FORMAT = "replay.reproduction"
REPRODUCTION_VERSION = 1


class ReproductionStatus(StrEnum):
    """How well a replay matched the captured failure."""

    REPRODUCED = "REPRODUCED"
    PARTIALLY_REPRODUCED = "PARTIALLY_REPRODUCED"
    NOT_REPRODUCED = "NOT_REPRODUCED"
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"
    ENVIRONMENT_MISMATCH = "ENVIRONMENT_MISMATCH"
    EXTERNAL_DEPENDENCY_UNAVAILABLE = "EXTERNAL_DEPENDENCY_UNAVAILABLE"
    SECURITY_RESTRICTION = "SECURITY_RESTRICTION"


# What each status means, shown in reports so the label is never a guess.
STATUS_MEANING: dict[ReproductionStatus, str] = {
    ReproductionStatus.REPRODUCED: (
        "The replayed request failed in the same way as the captured one."
    ),
    ReproductionStatus.PARTIALLY_REPRODUCED: (
        "The replay failed, but only some of the captured evidence matched."
    ),
    ReproductionStatus.NOT_REPRODUCED: (
        "The replayed request did not fail the way the captured one did. "
        "The bug may be fixed, or it may depend on state Replay cannot see."
    ),
    ReproductionStatus.INSUFFICIENT_INFORMATION: (
        "The snapshot or the replay did not give enough evidence to decide."
    ),
    ReproductionStatus.ENVIRONMENT_MISMATCH: (
        "The application loaded here does not match the one that was "
        "captured (missing route or dependency, or it failed to import)."
    ),
    ReproductionStatus.EXTERNAL_DEPENDENCY_UNAVAILABLE: (
        "The request needed a network service that is not available during replay."
    ),
    ReproductionStatus.SECURITY_RESTRICTION: (
        "Replay refused or blocked part of the request for safety reasons."
    ),
}


@dataclass(frozen=True, slots=True)
class ObservedException:
    """An exception that escaped the application during replay."""

    type: str
    qualified_type: str
    message: str
    origin: str = ""


@dataclass(frozen=True, slots=True)
class GuardViolation:
    """An operation the replay guards refused."""

    kind: str  # "network" or "subprocess"
    detail: str


@dataclass(frozen=True, slots=True)
class ReplayObservation:
    """What happened when the request was sent to the app."""

    completed: bool
    timed_out: bool
    duration_seconds: float
    status_code: int | None = None
    response_headers: tuple[tuple[str, str], ...] = ()
    response_body: bytes = b""
    response_truncated: bool = False
    exception: ObservedException | None = None
    violations: tuple[GuardViolation, ...] = ()
    worker_still_running: bool = False


@dataclass(frozen=True, slots=True)
class ComparisonCheck:
    """One comparison between the captured and the replayed behaviour."""

    name: str
    matched: bool | None  # None: could not be compared
    captured: str
    replayed: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "matched": self.matched,
            "captured": self.captured,
            "replayed": self.replayed,
        }


@dataclass(frozen=True, slots=True)
class ReproductionResult:
    """The full, serializable outcome of one reproduction."""

    snapshot_id: str
    status: ReproductionStatus
    started_at: str
    duration_seconds: float
    app_target: str = ""
    request_line: str = ""
    captured_status: int | None = None
    captured_failure_type: str = ""
    captured_failure_message: str = ""
    replayed_status: int | None = None
    replayed_exception_type: str = ""
    replayed_exception_message: str = ""
    replayed_exception_origin: str = ""
    timed_out: bool = False
    checks: tuple[ComparisonCheck, ...] = ()
    diagnostics: tuple[ReplayDiagnostic, ...] = ()
    redacted_fields: tuple[str, ...] = ()
    unreplayed_headers: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    environment: dict[str, str] = field(default_factory=dict)

    @property
    def meaning(self) -> str:
        return STATUS_MEANING[self.status]

    @property
    def reproduced(self) -> bool:
        return self.status is ReproductionStatus.REPRODUCED

    def to_dict(self) -> dict[str, Any]:
        """JSON-compatible report. Contains no request or response bodies."""
        return {
            "format": REPRODUCTION_FORMAT,
            "version": REPRODUCTION_VERSION,
            "snapshot_id": self.snapshot_id,
            "status": self.status.value,
            "meaning": self.meaning,
            "started_at": self.started_at,
            "duration_seconds": round(self.duration_seconds, 4),
            "app_target": self.app_target,
            "request": self.request_line,
            "captured": {
                "status_code": self.captured_status,
                "failure_type": self.captured_failure_type,
                "failure_message": self.captured_failure_message,
            },
            "replayed": {
                "status_code": self.replayed_status,
                "exception_type": self.replayed_exception_type,
                "exception_message": self.replayed_exception_message,
                "exception_origin": self.replayed_exception_origin,
                "timed_out": self.timed_out,
            },
            "checks": [check.to_dict() for check in self.checks],
            "diagnostics": [
                {
                    "code": d.code,
                    "severity": d.severity.value,
                    "message": d.message,
                }
                for d in self.diagnostics
            ],
            "redacted_fields": list(self.redacted_fields),
            "unreplayed_headers": list(self.unreplayed_headers),
            "limitations": list(self.limitations),
            "environment": dict(self.environment),
        }
