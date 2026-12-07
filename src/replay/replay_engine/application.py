"""Application-level replay orchestration."""

from __future__ import annotations

from replay.replay_engine.dependencies import ReplayDependencies
from replay.replay_engine.engine import ReplayEngine
from replay.replay_engine.outcomes import ReplayOutcome


class ReplayApplication:
    """Application facade for safe replay preflight operations."""

    def __init__(self, dependencies: ReplayDependencies) -> None:
        self._engine = ReplayEngine(
            dependencies.snapshot_store,
            backend=dependencies.backend,
            policy=dependencies.policy,
        )

    def preflight(self, snapshot_id: str) -> ReplayOutcome:
        """Validate a snapshot without executing application code."""
        return self._engine.preflight(snapshot_id)
