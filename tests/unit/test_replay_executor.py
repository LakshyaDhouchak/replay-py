from pathlib import Path

from replay.replay_engine.execution import ReplayExecutionPlan
from replay.replay_engine.executor import ReplayExecutor
from replay.replay_engine.outcomes import ReplayStatus
from replay.sandbox.backend import (
    BackendAvailability,
    BackendCapabilities,
    BackendStatus,
    SandboxExecutionResult,
)
from replay.sandbox.docker_backend import DockerSandboxBackend
from replay.sandbox.policy import SandboxPolicy


def test_executor_returns_blocked_when_docker_unavailable(
    tmp_path: Path,
) -> None:
    class UnavailableBackend(DockerSandboxBackend):
        def check_availability(self) -> BackendAvailability:
            return BackendAvailability(
                status=BackendStatus.UNAVAILABLE,
                reason="Docker is not available.",
                capabilities=BackendCapabilities(
                    network_isolation=False,
                    filesystem_isolation=False,
                    resource_limits=False,
                    process_isolation=False,
                ),
            )

    plan = ReplayExecutionPlan.create(
        snapshot_id="snapshot-test",
        workspace=tmp_path,
        command=("python", "-c", "print('hello')"),
    )

    executor = ReplayExecutor(
        backend=UnavailableBackend(),
        policy=SandboxPolicy(),
    )

    report = executor.execute(plan)

    assert report.outcome.status is ReplayStatus.BLOCKED
    assert report.outcome.diagnostics[0].code == "SANDBOX_UNAVAILABLE"
    assert report.result is None


def test_executor_maps_zero_exit_code_to_success(
    tmp_path: Path,
) -> None:
    class AvailableBackend(DockerSandboxBackend):
        def check_availability(self) -> BackendAvailability:
            return BackendAvailability(
                status=BackendStatus.AVAILABLE,
                reason=None,
                capabilities=BackendCapabilities(
                    network_isolation=True,
                    filesystem_isolation=True,
                    resource_limits=True,
                    process_isolation=True,
                ),
            )

        def execute_result(
            self,
            command: tuple[str, ...],
            *,
            policy: SandboxPolicy,
            workspace_mount=None,
        ) -> SandboxExecutionResult:
            assert workspace_mount is not None
            assert workspace_mount.read_only is True
            return SandboxExecutionResult(
                exit_code=0,
                stdout=b"hello",
                stderr=b"",
                duration_seconds=0.1,
            )

    plan = ReplayExecutionPlan.create(
        snapshot_id="snapshot-test",
        workspace=tmp_path,
        command=("python", "-c", "print('hello')"),
    )

    executor = ReplayExecutor(
        backend=AvailableBackend(),
        policy=SandboxPolicy(),
    )

    report = executor.execute(plan)

    assert report.outcome.status is ReplayStatus.SUCCEEDED
    assert report.outcome.exit_code == 0
    assert report.result is not None
    assert report.result.stdout == b"hello"


def test_executor_maps_nonzero_exit_code_to_failure(
    tmp_path: Path,
) -> None:
    class AvailableBackend(DockerSandboxBackend):
        def check_availability(self) -> BackendAvailability:
            return BackendAvailability(
                status=BackendStatus.AVAILABLE,
                reason=None,
                capabilities=BackendCapabilities(
                    network_isolation=True,
                    filesystem_isolation=True,
                    resource_limits=True,
                    process_isolation=True,
                ),
            )

        def execute_result(
            self,
            command: tuple[str, ...],
            *,
            policy: SandboxPolicy,
            workspace_mount=None,
        ) -> SandboxExecutionResult:
            return SandboxExecutionResult(
                exit_code=2,
                stdout=b"",
                stderr=b"failed",
                duration_seconds=0.1,
            )

    plan = ReplayExecutionPlan.create(
        snapshot_id="snapshot-test",
        workspace=tmp_path,
        command=("python", "-c", "raise SystemExit(2)"),
    )

    executor = ReplayExecutor(
        backend=AvailableBackend(),
        policy=SandboxPolicy(),
    )

    report = executor.execute(plan)

    assert report.outcome.status is ReplayStatus.FAILED
    assert report.outcome.exit_code == 2
    assert report.result is not None
    assert report.result.stderr == b"failed"
