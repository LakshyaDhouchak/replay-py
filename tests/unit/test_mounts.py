"""Tests for read-only workspace mount definitions."""

from pathlib import Path

import pytest

from replay.sandbox.mounts import (
    WORKSPACE_CONTAINER_PATH,
    WorkspaceMount,
)


def test_create_resolves_workspace(tmp_path: Path) -> None:
    mount = WorkspaceMount.create(tmp_path)

    assert mount.host_path == tmp_path.resolve()
    assert mount.container_path == WORKSPACE_CONTAINER_PATH
    assert mount.read_only is True


def test_mount_requires_absolute_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="absolute"):
        WorkspaceMount(
            host_path=Path("."),
        )


def test_mount_requires_existing_directory(tmp_path: Path) -> None:
    missing = tmp_path / "missing"

    with pytest.raises(ValueError, match="existing directory"):
        WorkspaceMount.create(missing)


def test_mount_destination_is_fixed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="destination"):
        WorkspaceMount(
            host_path=tmp_path.resolve(),
            container_path="/",
        )


def test_mount_cannot_be_writable(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="read-only"):
        WorkspaceMount(
            host_path=tmp_path.resolve(),
            read_only=False,
        )
