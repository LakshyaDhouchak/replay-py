"""Tests for explicit ReplayEngine execution orchestration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from replay.replay_engine.engine import ReplayEngine
from replay.replay_engine.execution import ReplayExecutionPlan
from replay.replay_engine.outcomes import ReplayStatus
from replay.sandbox.backend import (
    BackendAvailability,
    BackendCapabilities,
    BackendStatus,
    SandboxExecutionResult,
)
from replay.sandbox.docker_backend import DockerSandboxBackend
from replay.sandbox.policy import SandboxPolicy


class FakeSnapshotStore:
    def __init__(self, snapshot: dict[str, Any]) -> None:
        self.snapshot = snapshot

    def load(self, snapshot_id: str) -> dict[str, Any]:
        return self.snapshot


class FakeDockerBackend(DockerSandboxBackend):
    def __init__(self, *, available: bool = True) -> None:
        self.available = available
        self.execute_calls = 0

    def check_availability(self) -> BackendAvailability:
        if not self.available:
            return BackendAvailability(
                status=BackendStatus.UNAVAILABLE,
                reason="Docker unavailable for test",
                capabilities=BackendCapabilities(
                    network_isolation=False,
                    filesystem_isolation=False,
                    resource_limits=False,
                    process_isolation=False,
                ),
            )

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
        self.execute_calls += 1
        assert workspace_mount is not None
        assert workspace_mount.read_only is True

        return SandboxExecutionResult(
            exit_code=0,
            stdout=b"replay test output",
            stderr=b"",
            duration_seconds=0.1,
        )


def make_engine(
    backend: FakeDockerBackend,
    snapshot: dict[str, Any],
) -> ReplayEngine:
    return ReplayEngine(
        FakeSnapshotStore(snapshot),
        backend=backend,
        policy=SandboxPolicy(),
    )


def make_plan(tmp_path: Path) -> ReplayExecutionPlan:
    return ReplayExecutionPlan.create(
        snapshot_id="snapshot-test",
        workspace=tmp_path,
        command=("python", "-c", "print('replay test output')"),
    )


def patch_request_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "replay.replay_engine.engine.build_replay_request",
        lambda snapshot: object(),
    )


def test_preflight_does_not_execute_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_request_builder(monkeypatch)
    backend = FakeDockerBackend()
    engine = make_engine(
        backend,
        {"snapshot_id": "snapshot-test"},
    )

    outcome = engine.preflight("snapshot-test")

    assert outcome.status is ReplayStatus.NOT_RUN
    assert backend.execute_calls == 0


def test_execute_does_not_run_when_preflight_blocks(
    tmp_path: Path,
) -> None:
    backend = FakeDockerBackend()
    engine = make_engine(
        backend,
        {"snapshot_id": "different-snapshot"},
    )

    report = engine.execute(make_plan(tmp_path))

    assert report.outcome.status is ReplayStatus.BLOCKED
    assert report.outcome.diagnostics[0].code == "SNAPSHOT_IDENTITY_MISMATCH"
    assert backend.execute_calls == 0


def test_execute_delegates_after_successful_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch_request_builder(monkeypatch)
    backend = FakeDockerBackend()
    engine = make_engine(
        backend,
        {"snapshot_id": "snapshot-test"},
    )

    report = engine.execute(make_plan(tmp_path))

    assert report.outcome.status is ReplayStatus.SUCCEEDED
    assert report.outcome.exit_code == 0
    assert report.result is not None
    assert report.result.stdout == b"replay test output"
    assert backend.execute_calls == 1
