"""Time and timestamp helpers."""

from __future__ import annotations

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(UTC)


def utc_timestamp() -> str:
    """Return the current UTC timestamp in ISO 8601 format."""
    return utc_now().isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_utc_timestamp(value: str) -> datetime:
    """Parse an ISO 8601 timestamp and require timezone information."""
    normalized = value.strip()

    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"

    parsed = datetime.fromisoformat(normalized)

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include timezone information")

    return parsed.astimezone(UTC)
