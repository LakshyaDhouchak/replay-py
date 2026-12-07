"""Convert captured middleware records into validated local snapshots."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from replay.config.models import AppConfig, PrivacyConfig, ReplayConfig
from replay.privacy.snapshot_check import (
    ensure_no_privacy_violations,
    sanitize_text_leaves,
)
from replay.snapshots.models import (
    Snapshot,
    SnapshotFailure,
    SnapshotRequest,
    SnapshotResponse,
)
from replay.snapshots.storage import SnapshotStore
from replay.utils.git import read_git_revision
from replay.utils.ids import new_snapshot_id


def _safe_pairs(value: Any) -> tuple[tuple[str, str], ...]:
    """Convert captured headers or query data into string pairs."""
    if not isinstance(value, Mapping):
        return ()

    result: list[tuple[str, str]] = []

    for key, item in value.items():
        if not isinstance(key, str):
            continue

        if isinstance(item, (str, int, float, bool)):
            result.append((key, str(item)))

    return tuple(result)


def _clean_pairs(
    pairs: tuple[tuple[str, str], ...],
    privacy: PrivacyConfig,
) -> tuple[tuple[str, str], ...]:
    """Apply secret-pattern redaction to header values."""
    return tuple((name, sanitize_text_leaves(value, privacy)) for name, value in pairs)


def _request_url_parts(url: Any) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Separate the URL from its query parameters."""
    if not isinstance(url, str):
        return "", ()

    try:
        parsed = urlsplit(url)
        clean_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        query = tuple(parse_qsl(parsed.query, keep_blank_values=True))
        return clean_url, query
    except ValueError:
        return url, ()


def _failure_details(
    record: Mapping[str, Any],
    status_code: int,
) -> SnapshotFailure:
    """Create a failure model from an exception or failed HTTP response."""
    exception = record.get("exception")

    if isinstance(exception, Mapping):
        failure_type = exception.get("type")
        failure_message = exception.get("message")

        failure_traceback = exception.get("traceback")

        return SnapshotFailure(
            type=(
                failure_type[:200]
                if isinstance(failure_type, str) and failure_type
                else "ApplicationException"
            ),
            message=(
                failure_message[:2000]
                if isinstance(failure_message, str)
                else "Application exception captured"
            ),
            traceback=(
                failure_traceback[:50_000]
                if isinstance(failure_traceback, str) and failure_traceback
                else None
            ),
        )

    return SnapshotFailure(
        type="HTTPFailure",
        message=f"HTTP response returned status {status_code}",
    )


class SnapshotRecorder:
    """Persist middleware capture records as local Replay snapshots.

    The recorder is intentionally synchronous. Snapshot serialization and
    storage are handled by SnapshotStore, which validates the snapshot
    before writing it.
    """

    def __init__(
        self,
        store: SnapshotStore,
        *,
        privacy: PrivacyConfig | None = None,
        app: AppConfig | None = None,
    ) -> None:
        self.store = store
        self.privacy = privacy if privacy is not None else PrivacyConfig()
        self.app = app if app is not None else AppConfig()
        # Read once: HEAD does not change while the process runs.
        self.git_revision = self.app.git_revision or read_git_revision()

    @classmethod
    def from_config(
        cls,
        config: ReplayConfig | None = None,
    ) -> SnapshotRecorder:
        """Create a recorder using the supplied Replay configuration."""
        selected = config if config is not None else ReplayConfig()
        return cls(
            SnapshotStore(selected.storage),
            privacy=selected.privacy,
            app=selected.app,
        )

    def __call__(self, record: dict[str, Any]) -> Snapshot:
        """Convert and persist one middleware record."""
        if not isinstance(record, Mapping):
            raise TypeError("capture record must be a mapping")

        request_data = record.get("request")
        response_data = record.get("response")

        if not isinstance(request_data, Mapping):
            raise ValueError("capture record has no valid request object")

        if not isinstance(response_data, Mapping):
            raise ValueError("capture record has no valid response object")

        method = request_data.get("method", "GET")
        if not isinstance(method, str) or not method:
            method = "GET"

        url, query = _request_url_parts(request_data.get("url", ""))

        status_code = response_data.get("status_code")
        if (
            isinstance(status_code, bool)
            or not isinstance(status_code, int)
            or not 100 <= status_code <= 599
        ):
            # An application exception may occur before response.start.
            status_code = 500

        request = SnapshotRequest(
            method=method[:32],
            url=url,
            headers=_clean_pairs(_safe_pairs(request_data.get("headers")), self.privacy),
            query=query,
            body=sanitize_text_leaves(request_data.get("body"), self.privacy),
        )

        response = SnapshotResponse(
            status_code=status_code,
            headers=_clean_pairs(_safe_pairs(response_data.get("headers")), self.privacy),
            body=sanitize_text_leaves(response_data.get("body"), self.privacy),
        )

        failure = _failure_details(record, status_code)
        failure = SnapshotFailure(
            type=failure.type,
            message=sanitize_text_leaves(failure.message, self.privacy),
            traceback=sanitize_text_leaves(failure.traceback, self.privacy),
        )

        request_id = record.get("request_id")
        metadata: dict[str, Any] = {
            "capture_version": record.get("capture_version", 1),
        }

        if isinstance(request_id, str) and request_id:
            metadata["request_id"] = request_id

        status = record.get("capture_status")
        metadata["capture_status"] = (
            status if status in {"complete", "partial", "truncated"} else "complete"
        )

        route = record.get("route")
        extras = {
            "route": route if isinstance(route, str) else "",
            "environment": self.app.environment,
            "app_version": self.app.version,
            "git_revision": self.git_revision or "",
        }
        metadata.update({key: value for key, value in extras.items() if value})

        snapshot = Snapshot(
            snapshot_id=new_snapshot_id(),
            captured_at=datetime.now(UTC).isoformat(),
            request=request,
            response=response,
            failure=failure,
            metadata=metadata,
        )

        # Final check: refuse to write anything that still looks sensitive.
        ensure_no_privacy_violations(snapshot.to_dict(), self.privacy)

        self.store.save(snapshot)
        return snapshot
