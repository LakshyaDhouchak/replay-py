"""Result models for replay operations."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from replay.replay_engine.diagnostics import ReplayDiagnostic


class ReplayStatus(StrEnum):
    """Possible outcomes of a replay operation."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    TIMED_OUT = "timed_out"
    NOT_RUN = "not_run"


@dataclass(frozen=True, slots=True)
class ReplayOutcome:
    """Immutable result of a replay operation."""

    snapshot_id: str
    status: ReplayStatus
    exit_code: int | None = None
    duration_seconds: float = 0.0
    diagnostics: tuple[ReplayDiagnostic, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not self.snapshot_id or not self.snapshot_id.strip():
            raise ValueError("snapshot_id cannot be empty")

        if self.duration_seconds < 0:
            raise ValueError("duration_seconds cannot be negative")

        if self.status is ReplayStatus.SUCCEEDED and self.exit_code not in (0, None):
            raise ValueError("A successful replay cannot have a nonzero exit code")

    @property
    def successful(self) -> bool:
        """Whether replay completed successfully."""
        return self.status is ReplayStatus.SUCCEEDED

    @property
    def blocked(self) -> bool:
        """Whether replay was prevented by a safety or policy check."""
        return self.status is ReplayStatus.BLOCKED
