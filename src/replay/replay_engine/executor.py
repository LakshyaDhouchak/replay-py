"""Execute validated replay plans through an isolated sandbox backend."""

from __future__ import annotations

from dataclasses import dataclass

from replay.replay_engine.diagnostics import (
    DiagnosticSeverity,
    ReplayDiagnostic,
)
from replay.replay_engine.execution import ReplayExecutionPlan
from replay.replay_engine.outcomes import ReplayOutcome, ReplayStatus
from replay.sandbox.backend import ResultSandboxBackend, SandboxExecutionResult
from replay.sandbox.mounts import WorkspaceMount
from replay.sandbox.policy import SandboxPolicy


@dataclass(frozen=True, slots=True)
class ReplayExecutionReport:
    """Outcome and bounded process output from a sandbox execution."""

    outcome: ReplayOutcome
    result: SandboxExecutionResult | None = None


class ReplayExecutor:
    """Execute replay plans through a verified isolation backend."""

    def __init__(
        self,
        backend: ResultSandboxBackend,
        policy: SandboxPolicy,
    ) -> None:
        self._backend = backend
        self._policy = policy

    def execute(
        self,
        plan: ReplayExecutionPlan,
    ) -> ReplayExecutionReport:
        """Run a plan in the sandbox and return its outcome and output."""

        try:
            self._policy.validate()
        except (TypeError, ValueError) as exc:
            return self._blocked(
                plan.snapshot_id,
                "SANDBOX_POLICY_INVALID",
                str(exc),
            )

        availability = self._backend.check_availability()
        if not availability.available:
            return self._blocked(
                plan.snapshot_id,
                "SANDBOX_UNAVAILABLE",
                availability.reason or "The sandbox is unavailable.",
            )

        capabilities = availability.capabilities
        if not (
            capabilities.network_isolation
            and capabilities.filesystem_isolation
            and capabilities.resource_limits
            and capabilities.process_isolation
        ):
            return self._blocked(
                plan.snapshot_id,
                "SANDBOX_CAPABILITIES_INSUFFICIENT",
                "The sandbox does not provide all required isolation capabilities.",
            )

        try:
            mount = WorkspaceMount.create(plan.workspace)
        except (OSError, TypeError, ValueError) as exc:
            return self._blocked(
                plan.snapshot_id,
                "WORKSPACE_INVALID",
                str(exc),
            )

        try:
            result = self._backend.execute_result(
                plan.command,
                policy=self._policy,
                workspace_mount=mount,
            )
        except TimeoutError as exc:
            outcome = ReplayOutcome(
                snapshot_id=plan.snapshot_id,
                status=ReplayStatus.TIMED_OUT,
                diagnostics=(
                    ReplayDiagnostic(
                        code="EXECUTION_TIMED_OUT",
                        message=str(exc) or "Sandbox execution timed out.",
                        severity=DiagnosticSeverity.ERROR,
                        retryable=True,
                    ),
                ),
            )
            return ReplayExecutionReport(outcome=outcome)
        except Exception as exc:
            outcome = ReplayOutcome(
                snapshot_id=plan.snapshot_id,
                status=ReplayStatus.FAILED,
                diagnostics=(
                    ReplayDiagnostic(
                        code="SANDBOX_EXECUTION_FAILED",
                        message=f"{type(exc).__name__}: {exc}",
                        severity=DiagnosticSeverity.ERROR,
                        retryable=False,
                    ),
                ),
            )
            return ReplayExecutionReport(outcome=outcome)

        status = ReplayStatus.SUCCEEDED if result.exit_code == 0 else ReplayStatus.FAILED

        outcome = ReplayOutcome(
            snapshot_id=plan.snapshot_id,
            status=status,
            exit_code=result.exit_code,
            duration_seconds=result.duration_seconds,
        )

        return ReplayExecutionReport(
            outcome=outcome,
            result=result,
        )

    @staticmethod
    def _blocked(
        snapshot_id: str,
        code: str,
        message: str,
    ) -> ReplayExecutionReport:
        outcome = ReplayOutcome(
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
        return ReplayExecutionReport(outcome=outcome)
