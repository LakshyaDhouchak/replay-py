"""Tests for explicit replay execution plans."""

from pathlib import Path

import pytest

from replay.replay_engine.execution import ReplayExecutionPlan


def test_create_normalizes_workspace(tmp_path: Path) -> None:
    plan = ReplayExecutionPlan.create(
        snapshot_id="snapshot-123",
        workspace=tmp_path,
        command=("python", "-m", "pytest"),
    )

    assert plan.snapshot_id == "snapshot-123"
    assert plan.workspace == tmp_path.resolve()
    assert plan.command == ("python", "-m", "pytest")


def test_plan_requires_snapshot_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="snapshot_id"):
        ReplayExecutionPlan(
            snapshot_id="",
            workspace=tmp_path,
            command=("python",),
        )


def test_plan_requires_absolute_workspace(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="absolute"):
        ReplayExecutionPlan(
            snapshot_id="snapshot-123",
            workspace=Path("."),
            command=("python",),
        )


def test_plan_requires_existing_workspace(tmp_path: Path) -> None:
    missing = tmp_path / "missing"

    with pytest.raises(ValueError, match="existing directory"):
        ReplayExecutionPlan.create(
            snapshot_id="snapshot-123",
            workspace=missing,
            command=("python",),
        )


def test_plan_rejects_empty_command() -> None:
    with pytest.raises(ValueError, match="non-empty tuple"):
        ReplayExecutionPlan(
            snapshot_id="snapshot-123",
            workspace=Path.cwd(),
            command=(),
        )


def test_plan_rejects_invalid_command_argument() -> None:
    with pytest.raises(ValueError, match="command arguments"):
        ReplayExecutionPlan(
            snapshot_id="snapshot-123",
            workspace=Path.cwd(),
            command=("python", "\x00"),
        )
