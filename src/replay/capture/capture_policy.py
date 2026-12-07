"""Decides which application outcomes are eligible for capture."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CapturePolicy:
    enabled: bool = True
    capture_server_errors: bool = True
    capture_exceptions: bool = True
    capture_client_errors: bool = False
    capture_successes: bool = False

    def should_capture_status(self, status_code: int) -> bool:
        if not self.enabled:
            return False
        if 500 <= status_code <= 599:
            return self.capture_server_errors
        if 400 <= status_code <= 499:
            return self.capture_client_errors
        if 200 <= status_code <= 399:
            return self.capture_successes
        return False

    def should_capture_exception(self) -> bool:
        return self.enabled and self.capture_exceptions
