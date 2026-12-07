"""Validation helpers for privacy-sensitive captured data."""

from __future__ import annotations

from collections.abc import Iterable

from replay.config.models import PrivacyConfig
from replay.exceptions import SecurityPolicyError


def validate_header_names(
    headers: Iterable[tuple[str, str]],
) -> None:
    """Reject malformed header names and values."""
    for name, value in headers:
        if not isinstance(name, str) or not name:
            raise SecurityPolicyError("HTTP header name must be non-empty")

        if not isinstance(value, str):
            raise SecurityPolicyError(f"HTTP header value for {name!r} must be a string")

        if "\r" in name or "\n" in name:
            raise SecurityPolicyError("HTTP header name contains a newline")

        if "\r" in value or "\n" in value:
            raise SecurityPolicyError(f"HTTP header value for {name!r} contains a newline")


def validate_privacy_config(config: PrivacyConfig) -> None:
    """Ensure redaction configuration has a usable replacement."""
    if not isinstance(config.redact_replacement, str):
        raise SecurityPolicyError("redaction replacement must be a string")

    if not config.redact_replacement:
        raise SecurityPolicyError("redaction replacement must not be empty")
