"""Safe, non-executing reconstruction of captured HTTP requests."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from replay.snapshots.validator import validate_snapshot_dict

_METHOD_PATTERN = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")

_SENSITIVE_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
    }
)

_HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)

_RESTRICTED_HEADERS = frozenset(
    {
        "host",
        "content-length",
    }
)


@dataclass(frozen=True, slots=True)
class ReplayRequest:
    """Reconstructed request data. This object performs no network I/O."""

    method: str
    url: str
    headers: tuple[tuple[str, str], ...]
    query: tuple[tuple[str, str], ...]
    body: Any = None
    body_kind: str = "empty"
    body_replayable: bool = True
    limitations: tuple[str, ...] = field(default_factory=tuple)


def _validate_method(value: Any) -> str:
    if not isinstance(value, str) or not _METHOD_PATTERN.fullmatch(value):
        raise ValueError("Snapshot contains an invalid HTTP method")

    return value.upper()


def _validate_url(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("Snapshot contains an invalid request URL")

    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("Request URL contains control characters")

    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        # Accessing port also validates malformed port values.
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Snapshot contains a malformed request URL") from exc

    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError("Only HTTP and HTTPS request URLs are supported")

    if not hostname:
        raise ValueError("Request URL must contain a hostname")

    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Request URLs containing credentials are not allowed")

    if parsed.fragment:
        raise ValueError("Request URLs containing fragments are not supported")

    return value


def _safe_headers(
    raw_headers: list[list[str]],
) -> tuple[tuple[str, str], ...]:
    """Remove headers unsafe or inappropriate to forward during replay."""
    connection_headers: set[str] = set()

    for name, value in raw_headers:
        if name.lower() == "connection":
            connection_headers.update(
                item.strip().lower() for item in value.split(",") if item.strip()
            )

    excluded = _SENSITIVE_HEADERS | _HOP_BY_HOP_HEADERS | _RESTRICTED_HEADERS | connection_headers

    result: list[tuple[str, str]] = []

    for name, value in raw_headers:
        normalized_name = name.strip().lower()

        if normalized_name in excluded:
            continue

        if not normalized_name:
            continue

        if any(ord(char) < 33 or ord(char) > 126 for char in normalized_name):
            continue

        if any(char in value for char in ("\r", "\n", "\x00")):
            continue

        result.append((normalized_name, value))

    return tuple(result)


def _build_body(
    raw_body: Any,
) -> tuple[Any, str, bool, tuple[str, ...]]:
    if raw_body is None:
        return None, "empty", True, ()

    if not isinstance(raw_body, Mapping):
        return None, "unknown", False, ("Captured request body has an unsupported structure",)

    kind = raw_body.get("kind")
    value = raw_body.get("value")
    truncated = raw_body.get("truncated", False)

    if not isinstance(truncated, bool):
        return None, "unknown", False, ("Captured request body has an invalid truncation flag",)

    if truncated:
        return None, str(kind), False, ("Captured request body was truncated",)

    if kind == "empty":
        return None, "empty", True, ()

    if kind == "json":
        return value, "json", True, ()

    if kind == "text":
        if not isinstance(value, str):
            return None, "text", False, ("Captured text body has an invalid value",)

        return value, "text", True, ()

    if kind == "omitted":
        return None, "omitted", False, ("Captured binary or unsupported request body was omitted",)

    return None, "unknown", False, ("Captured request body uses an unsupported representation",)


def build_replay_request(snapshot_data: Any) -> ReplayRequest:
    """Build a safe request representation without executing it.

    Snapshot schema validation is performed before any fields are used.
    This function never opens a socket, starts a process, or invokes
    application code.
    """
    snapshot = validate_snapshot_dict(snapshot_data)

    request = snapshot["request"]

    method = _validate_method(request["method"])
    url = _validate_url(request["url"])

    headers = _safe_headers(request["headers"])

    query = tuple((name, value) for name, value in request["query"])

    body, body_kind, body_replayable, limitations = _build_body(request["body"])

    return ReplayRequest(
        method=method,
        url=url,
        headers=headers,
        query=query,
        body=body,
        body_kind=body_kind,
        body_replayable=body_replayable,
        limitations=limitations,
    )
