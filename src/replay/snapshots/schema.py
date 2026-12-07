"""Snapshot format constants and schema definitions."""

from __future__ import annotations

from replay.constants import SNAPSHOT_SCHEMA_VERSION

SNAPSHOT_FORMAT = "replay.snapshot"
SNAPSHOT_VERSION = SNAPSHOT_SCHEMA_VERSION

REQUIRED_TOP_LEVEL_FIELDS = frozenset(
    {
        "format",
        "schema_version",
        "snapshot_id",
        "captured_at",
        "request",
        "response",
        "failure",
        "metadata",
    }
)

OPTIONAL_TOP_LEVEL_FIELDS = frozenset(
    {
        "integrity",
    }
)

ALLOWED_TOP_LEVEL_FIELDS = REQUIRED_TOP_LEVEL_FIELDS | OPTIONAL_TOP_LEVEL_FIELDS

REQUIRED_REQUEST_FIELDS = frozenset(
    {
        "method",
        "url",
        "headers",
        "query",
        "body",
    }
)

REQUIRED_RESPONSE_FIELDS = frozenset(
    {
        "status_code",
        "headers",
        "body",
    }
)

REQUIRED_FAILURE_FIELDS = frozenset(
    {
        "type",
        "message",
    }
)

MAX_NESTING_DEPTH = 64
MAX_STRING_LENGTH = 1_000_000
MAX_COLLECTION_ITEMS = 100_000
