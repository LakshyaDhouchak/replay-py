"""Replay exception hierarchy."""

from __future__ import annotations


class ReplayError(Exception):
    """Base exception for expected Replay errors."""


class ConfigurationError(ReplayError):
    """Raised when Replay configuration is invalid."""


class SnapshotError(ReplayError):
    """Base exception for snapshot-related errors."""


class SnapshotValidationError(SnapshotError):
    """Raised when a snapshot fails validation."""


class SnapshotIntegrityError(SnapshotError):
    """Raised when snapshot integrity verification fails."""


class SnapshotLimitError(SnapshotError):
    """Raised when a snapshot exceeds a configured size or resource limit."""


class CaptureError(ReplayError):
    """Raised when failure capture cannot be completed safely."""


class ReplayExecutionError(ReplayError):
    """Raised when replay execution fails."""


class SandboxError(ReplayError):
    """Raised when the requested execution isolation cannot be established."""


class ReviewError(ReplayError):
    """Raised when a review or approval operation is invalid."""


class GenerationError(ReplayError):
    """Raised when regression test generation fails."""


class StorageError(ReplayError):
    """Raised when Replay cannot safely access its storage."""


class SecurityPolicyError(ReplayError):
    """Raised when an operation violates Replay's security policy."""


class PrivacyViolationError(SecurityPolicyError):
    """Raised when a snapshot would store data that should be redacted."""
