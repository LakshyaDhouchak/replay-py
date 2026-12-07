"""Pre-execution verification for replay operations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from replay.sandbox.backend import BackendAvailability
from replay.sandbox.policy import SandboxPolicy


@dataclass(frozen=True, slots=True)
class VerificationResult:
    """Result of checking whether replay may proceed."""

    allowed: bool
    reasons: tuple[str, ...] = ()


def verify_policy(policy: SandboxPolicy) -> VerificationResult:
    """Verify that a policy stays within the supported security boundary."""
    try:
        policy.validate()
    except ValueError as exc:
        return VerificationResult(
            allowed=False,
            reasons=(str(exc),),
        )

    return VerificationResult(allowed=True)


def verify_python_executable(executable: str) -> VerificationResult:
    """Check that a configured Python executable exists.

    This function does not execute the executable.
    """
    if not isinstance(executable, str) or not executable.strip():
        return VerificationResult(
            allowed=False,
            reasons=("Python executable path is empty or invalid",),
        )

    path = Path(executable)

    if not path.is_absolute():
        return VerificationResult(
            allowed=False,
            reasons=("Python executable path must be absolute",),
        )

    if not path.is_file():
        return VerificationResult(
            allowed=False,
            reasons=("Python executable does not exist",),
        )

    return VerificationResult(allowed=True)


def verify_backend_availability(
    availability: BackendAvailability,
) -> VerificationResult:
    """Require every isolation capability before permitting replay.

    Availability alone is insufficient. A backend must explicitly
    advertise all required security capabilities.
    """
    if not availability.available:
        return VerificationResult(
            allowed=False,
            reasons=(availability.reason or "Sandbox backend unavailable",),
        )

    capabilities = availability.capabilities

    required = {
        "network isolation": capabilities.network_isolation,
        "filesystem isolation": capabilities.filesystem_isolation,
        "resource limits": capabilities.resource_limits,
        "process isolation": capabilities.process_isolation,
    }

    missing = tuple(name for name, supported in required.items() if not supported)

    if missing:
        return VerificationResult(
            allowed=False,
            reasons=("Sandbox backend lacks required capabilities: " + ", ".join(missing),),
        )

    return VerificationResult(allowed=True)
