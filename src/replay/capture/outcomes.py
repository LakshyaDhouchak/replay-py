"""Outcome types shared by capture and replay components."""

from dataclasses import dataclass
from enum import StrEnum


class OutcomeKind(StrEnum):
    HTTP_RESPONSE = "http_response"
    APPLICATION_EXCEPTION = "application_exception"
    CAPTURE_ERROR = "capture_error"


@dataclass(frozen=True, slots=True)
class CaptureOutcome:
    kind: OutcomeKind
    status_code: int | None = None
    exception_type: str | None = None
    exception_message: str | None = None
    detail: str | None = None
