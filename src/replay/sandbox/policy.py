"""Security policy for replay execution."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SandboxPolicy:
    """Immutable security limits for a replay operation.

    Replay starts with restrictive defaults. No network access,
    writable application files, or shell execution is permitted.
    """

    allow_network: bool = False
    allow_application_writes: bool = False
    allow_shell: bool = False
    allow_subprocesses: bool = False

    timeout_seconds: float = 10.0
    max_memory_bytes: int = 256 * 1024 * 1024
    max_output_bytes: int = 1024 * 1024

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")

        if self.max_memory_bytes <= 0:
            raise ValueError("max_memory_bytes must be greater than zero")

        if self.max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be greater than zero")

    def validate(self) -> None:
        """Reject policies that enable currently unsupported capabilities."""
        if self.allow_network:
            raise ValueError("Network access is not supported by the safe backend")

        if self.allow_application_writes:
            raise ValueError("Application filesystem writes are not supported")

        if self.allow_shell:
            raise ValueError("Shell execution is not supported")

        if self.allow_subprocesses:
            raise ValueError("Subprocess execution is not supported")
