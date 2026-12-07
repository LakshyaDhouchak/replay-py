"""Sandbox backend contract and safe unavailable backend."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum

from replay.sandbox.mounts import WorkspaceMount
from replay.sandbox.policy import SandboxPolicy


class BackendStatus(StrEnum):
    """Availability states for sandbox backends."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class BackendCapabilities:
    """Capabilities explicitly supported by a backend."""

    network_isolation: bool
    filesystem_isolation: bool
    resource_limits: bool
    process_isolation: bool


@dataclass(frozen=True, slots=True)
class BackendAvailability:
    """Backend availability and diagnostic information."""

    status: BackendStatus
    reason: str
    capabilities: BackendCapabilities

    @property
    def available(self) -> bool:
        return self.status is BackendStatus.AVAILABLE


@dataclass(frozen=True, slots=True)
class SandboxExecutionResult:
    """Bounded output and exit information from sandbox execution."""

    exit_code: int
    stdout: bytes = b""
    stderr: bytes = b""
    duration_seconds: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.exit_code, int):
            raise ValueError("exit_code must be an integer")

        if not isinstance(self.stdout, bytes):
            raise ValueError("stdout must be bytes")

        if not isinstance(self.stderr, bytes):
            raise ValueError("stderr must be bytes")

        if self.duration_seconds < 0:
            raise ValueError("duration_seconds cannot be negative")


class SandboxBackend(ABC):
    """Interface implemented by concrete sandbox backends."""

    @abstractmethod
    def check_availability(self) -> BackendAvailability:
        """Report whether the backend can provide its advertised isolation."""

    @abstractmethod
    def execute(
        self,
        command: tuple[str, ...],
        *,
        policy: SandboxPolicy,
    ) -> int:
        """Execute a command under the backend's isolation boundary."""


class ResultSandboxBackend(SandboxBackend):
    """A backend that can also return bounded output (used by the engine)."""

    @abstractmethod
    def execute_result(
        self,
        command: tuple[str, ...],
        *,
        policy: SandboxPolicy,
        workspace_mount: WorkspaceMount | None = None,
    ) -> SandboxExecutionResult:
        """Execute a command and return exit code, bounded output and timing."""


class UnavailableSandboxBackend(SandboxBackend):
    """Backend that refuses execution when isolation is unavailable."""

    def check_availability(self) -> BackendAvailability:
        return BackendAvailability(
            status=BackendStatus.UNAVAILABLE,
            reason=("No verified sandbox backend is configured. Replay execution is disabled."),
            capabilities=BackendCapabilities(
                network_isolation=False,
                filesystem_isolation=False,
                resource_limits=False,
                process_isolation=False,
            ),
        )

    def execute(
        self,
        command: tuple[str, ...],
        *,
        policy: SandboxPolicy,
    ) -> int:
        raise RuntimeError("Refusing to execute: no verified sandbox backend is available")
