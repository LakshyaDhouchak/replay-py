"""Fail-closed orchestration for snapshot replay."""

from __future__ import annotations

from typing import Any

from replay.exceptions import ReplayError
from replay.replay_engine.diagnostics import (
    DiagnosticSeverity,
    ReplayDiagnostic,
)
from replay.replay_engine.execution import ReplayExecutionPlan
from replay.replay_engine.executor import ReplayExecutionReport, ReplayExecutor
from replay.replay_engine.outcomes import ReplayOutcome, ReplayStatus
from replay.replay_engine.request_builder import build_replay_request
from replay.sandbox.backend import (
    ResultSandboxBackend,
    SandboxBackend,
    UnavailableSandboxBackend,
)
from replay.sandbox.policy import SandboxPolicy
from replay.sandbox.verification import (
    verify_backend_availability,
    verify_policy,
)


class ReplayEngine:
    """Validate snapshots and orchestrate explicitly requested replay."""

    def __init__(
        self,
        snapshot_store: Any,
        *,
        backend: SandboxBackend | None = None,
        policy: SandboxPolicy | None = None,
    ) -> None:
        self._snapshot_store = snapshot_store
        self._backend = backend or UnavailableSandboxBackend()
        self._policy = policy or SandboxPolicy()

    def preflight(self, snapshot_id: str) -> ReplayOutcome:
        """Validate a snapshot without executing application code.

        This method never invokes backend execution, opens a network
        connection, or executes captured application code.
        """
        if not isinstance(snapshot_id, str) or not snapshot_id.strip():
            return self._blocked(
                snapshot_id if isinstance(snapshot_id, str) else "<invalid>",
                "INVALID_SNAPSHOT_ID",
                "A non-empty snapshot ID is required",
            )

        try:
            snapshot = self._snapshot_store.load(snapshot_id)
        except (ReplayError, OSError, ValueError, TypeError):
            return self._blocked(
                snapshot_id,
                "SNAPSHOT_LOAD_FAILED",
                "The snapshot could not be loaded or validated",
            )

        if not isinstance(snapshot, dict):
            return self._blocked(
                snapshot_id,
                "INVALID_SNAPSHOT",
                "The snapshot store returned an invalid snapshot value",
            )

        if snapshot.get("snapshot_id") != snapshot_id:
            return self._blocked(
                snapshot_id,
                "SNAPSHOT_IDENTITY_MISMATCH",
                "The stored snapshot identity does not match the requested ID",
            )

        try:
            build_replay_request(snapshot)
        except (ReplayError, ValueError, TypeError):
            return self._blocked(
                snapshot_id,
                "REQUEST_RECONSTRUCTION_FAILED",
                "The captured request could not be safely reconstructed",
            )

        policy_result = verify_policy(self._policy)
        if not policy_result.allowed:
            return self._blocked(
                snapshot_id,
                "SANDBOX_POLICY_REJECTED",
                "; ".join(policy_result.reasons),
            )

        try:
            availability = self._backend.check_availability()
        except Exception:
            return self._blocked(
                snapshot_id,
                "SANDBOX_CHECK_FAILED",
                "Sandbox availability could not be verified",
            )

        if not availability.available:
            return self._blocked(
                snapshot_id,
                "SANDBOX_UNAVAILABLE",
                availability.reason or "Sandbox is unavailable",
            )

        backend_result = verify_backend_availability(availability)
        if not backend_result.allowed:
            return self._blocked(
                snapshot_id,
                "SANDBOX_CAPABILITIES_INSUFFICIENT",
                "; ".join(backend_result.reasons),
            )

        return ReplayOutcome(
            snapshot_id=snapshot_id,
            status=ReplayStatus.NOT_RUN,
            diagnostics=(
                ReplayDiagnostic(
                    code="PREFLIGHT_PASSED",
                    message=(
                        "Snapshot and sandbox preflight checks passed. "
                        "No application code was executed."
                    ),
                    severity=DiagnosticSeverity.INFO,
                    retryable=False,
                ),
            ),
        )

    def execute(
        self,
        plan: ReplayExecutionPlan,
    ) -> ReplayExecutionReport:
        """Preflight a plan, then explicitly execute it in the sandbox."""
        if not isinstance(plan, ReplayExecutionPlan):
            raise TypeError("plan must be a ReplayExecutionPlan")

        if not isinstance(plan.snapshot_id, str) or not plan.snapshot_id.strip():
            return self._blocked_report(
                "<invalid>",
                "INVALID_SNAPSHOT_ID",
                "The execution plan must contain a non-empty snapshot ID",
            )

        # Execution needs a backend that implements bounded output and the
        # read-only workspace mount (Docker or the native Linux backend).
        if not isinstance(self._backend, ResultSandboxBackend):
            return self._blocked_report(
                plan.snapshot_id,
                "UNSUPPORTED_SANDBOX_BACKEND",
                "Replay execution requires a verified sandbox backend (docker or linux)",
            )

        preflight = self.preflight(plan.snapshot_id)
        if preflight.status is not ReplayStatus.NOT_RUN:
            return ReplayExecutionReport(outcome=preflight)

        executor = ReplayExecutor(
            backend=self._backend,
            policy=self._policy,
        )
        return executor.execute(plan)

    @staticmethod
    def _blocked(
        snapshot_id: str,
        code: str,
        message: str,
    ) -> ReplayOutcome:
        return ReplayOutcome(
            snapshot_id=snapshot_id,
            status=ReplayStatus.BLOCKED,
            diagnostics=(
                ReplayDiagnostic(
                    code=code,
                    message=message,
                    severity=DiagnosticSeverity.ERROR,
                    retryable=False,
                ),
            ),
        )

    @classmethod
    def _blocked_report(
        cls,
        snapshot_id: str,
        code: str,
        message: str,
    ) -> ReplayExecutionReport:
        return ReplayExecutionReport(
            outcome=cls._blocked(snapshot_id, code, message),
        )
