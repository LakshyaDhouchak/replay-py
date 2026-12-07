"""Shared pytest configuration."""

from __future__ import annotations

import os

import pytest

from replay.sandbox.docker_backend import DockerSandboxBackend


def _docker_available() -> bool:
    try:
        return DockerSandboxBackend().check_availability().available
    except Exception:
        return False


def _linux_sandbox_available() -> bool:
    try:
        from replay.sandbox.linux import LinuxSandboxBackend

        return LinuxSandboxBackend().check_availability().available
    except Exception:
        return False


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "docker: test requires a working Docker sandbox (skipped otherwise)",
    )
    config.addinivalue_line(
        "markers",
        "linux_sandbox: test requires the native Linux sandbox (skipped otherwise)",
    )


def _require(kind: str, reason: str) -> None:
    """Fail the run instead of skipping when a sandbox is mandatory (CI)."""
    required = os.environ.get("REPLAY_REQUIRE_SANDBOX", "").split(",")
    if kind in required or "all" in required:
        raise pytest.UsageError(
            f"REPLAY_REQUIRE_SANDBOX includes {kind!r} but that sandbox is unavailable: {reason}"
        )


def pytest_collection_modifyitems(
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    docker_items = [item for item in items if "docker" in item.keywords]
    if docker_items and not _docker_available():
        _require("docker", "docker daemon or pinned image missing")
        skip = pytest.mark.skip(reason="Docker sandbox is unavailable")
        for item in docker_items:
            item.add_marker(skip)

    linux_items = [item for item in items if "linux_sandbox" in item.keywords]
    if linux_items and not _linux_sandbox_available():
        _require("linux", "namespaces, seccomp or cgroup limits cannot be used here")
        skip = pytest.mark.skip(reason="Native Linux sandbox is unavailable")
        for item in linux_items:
            item.add_marker(skip)
