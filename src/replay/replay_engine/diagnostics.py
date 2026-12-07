"""Structured diagnostics for replay operations."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class DiagnosticSeverity(StrEnum):
    """Severity levels for replay diagnostics."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ReplayDiagnostic:
    """A structured, machine-readable replay diagnostic."""

    code: str
    message: str
    severity: DiagnosticSeverity = DiagnosticSeverity.ERROR
    retryable: bool = False

    def __post_init__(self) -> None:
        if not self.code or not self.code.strip():
            raise ValueError("Diagnostic code cannot be empty")

        if not self.message or not self.message.strip():
            raise ValueError("Diagnostic message cannot be empty")
