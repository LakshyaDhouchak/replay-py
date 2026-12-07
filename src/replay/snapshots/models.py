"""Snapshot data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from replay.constants import SNAPSHOT_SCHEMA_VERSION
from replay.types import JSONObject


@dataclass(frozen=True, slots=True)
class SnapshotRequest:
    """Captured request information."""

    method: str
    url: str
    headers: tuple[tuple[str, str], ...] = ()
    query: tuple[tuple[str, str], ...] = ()
    body: Any = None


@dataclass(frozen=True, slots=True)
class SnapshotResponse:
    """Captured response information."""

    status_code: int
    headers: tuple[tuple[str, str], ...] = ()
    body: Any = None


@dataclass(frozen=True, slots=True)
class SnapshotFailure:
    """Captured failure details."""

    type: str
    message: str
    traceback: str | None = None


@dataclass(frozen=True, slots=True)
class Snapshot:
    """A single captured production failure."""

    snapshot_id: str
    captured_at: str
    request: SnapshotRequest
    response: SnapshotResponse
    failure: SnapshotFailure
    metadata: JSONObject = field(default_factory=dict)
    schema_version: int = SNAPSHOT_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        """Convert the snapshot into JSON-compatible dictionary data."""
        return {
            "format": "replay.snapshot",
            "schema_version": self.schema_version,
            "snapshot_id": self.snapshot_id,
            "captured_at": self.captured_at,
            "request": {
                "method": self.request.method,
                "url": self.request.url,
                "headers": [list(pair) for pair in self.request.headers],
                "query": [list(pair) for pair in self.request.query],
                "body": self.request.body,
            },
            "response": {
                "status_code": self.response.status_code,
                "headers": [list(pair) for pair in self.response.headers],
                "body": self.response.body,
            },
            "failure": {
                "type": self.failure.type,
                "message": self.failure.message,
                "traceback": self.failure.traceback,
            },
            "metadata": self.metadata,
        }
