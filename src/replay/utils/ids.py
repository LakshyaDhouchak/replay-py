"""Unique identifier generation."""

from __future__ import annotations

import secrets
import time
import uuid


def new_id(prefix: str = "rpl") -> str:
    """Return a unique, time-sortable identifier.

    The identifier contains a millisecond timestamp and random data.
    It is not intended to be a security token.
    """
    timestamp = time.time_ns() // 1_000_000
    random_part = secrets.token_hex(8)
    return f"{prefix}_{timestamp:x}_{random_part}"


def new_snapshot_id() -> str:
    """Return a random UUID (version 4) string for a snapshot."""
    return str(uuid.uuid4())
