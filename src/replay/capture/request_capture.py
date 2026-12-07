"""Bounded and privacy-filtered request capture helpers."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from replay.capture.capture_limits import CaptureLimits


def _decode_header_pairs(
    raw_headers: Iterable[tuple[bytes, bytes]],
    limits: CaptureLimits,
) -> dict[str, str]:
    result: dict[str, str] = {}
    total_bytes = 0

    for name, value in raw_headers:
        if len(result) >= limits.max_headers:
            break

        try:
            key = name.decode("latin-1").strip().lower()
            val = value.decode("latin-1")
        except (AttributeError, UnicodeError):
            continue

        pair_size = len(name) + len(value)
        if total_bytes + pair_size > limits.max_header_bytes:
            break

        if key:
            result.setdefault(key, val)
            total_bytes += pair_size

    return result


def capture_request_headers(
    raw_headers: Iterable[tuple[bytes, bytes]],
    *,
    limits: CaptureLimits,
    redactor: Any,
) -> dict[str, str]:
    headers = _decode_header_pairs(raw_headers, limits)
    redacted: dict[str, str] = redactor.headers(headers)
    return redacted


def capture_request_url(
    scheme: str,
    raw_path: bytes,
    query_string: bytes,
    headers: dict[str, str],
    *,
    limits: CaptureLimits,
    redactor: Any,
) -> str:
    host = headers.get("host", "")

    try:
        path = raw_path.decode("latin-1")
        query = query_string.decode("latin-1")
    except UnicodeError:
        return "[URL OMITTED: invalid encoding]"

    url = f"{scheme}://{host}{path}"

    if query:
        safe_query = redactor.query(query)
        url += f"?{safe_query}"

    return url[: limits.max_url_chars]


def capture_request_body(
    chunks: bytes,
    *,
    content_type: str,
    truncated: bool,
    redactor: Any,
) -> dict[str, Any]:
    """Return a JSON-compatible body record safe for snapshot storage."""
    if not chunks:
        return {
            "kind": "empty",
            "value": "",
            "truncated": truncated,
        }

    media_type = content_type.split(";", 1)[0].strip().lower()

    if media_type == "application/json" or media_type.endswith("+json"):
        try:
            parsed = json.loads(chunks)
        except (UnicodeDecodeError, json.JSONDecodeError):
            safe_text = redactor.secrets(chunks.decode("utf-8", errors="replace"))
            return {
                "kind": "text",
                "value": safe_text,
                "truncated": truncated,
            }

        return {
            "kind": "json",
            "value": redactor.body(parsed),
            "truncated": truncated,
        }

    if media_type.startswith("text/") or media_type in {
        "application/xml",
        "application/x-www-form-urlencoded",
    }:
        text = chunks.decode("utf-8", errors="replace")
        return {
            "kind": "text",
            "value": redactor.secrets(text),
            "truncated": truncated,
        }

    # Never persist arbitrary binary request data.
    return {
        "kind": "omitted",
        "value": None,
        "truncated": truncated,
        "reason": "binary_or_unsupported_content_type",
    }


def content_length(headers: dict[str, str]) -> int | None:
    value = headers.get("content-length")
    if value is None:
        return None

    try:
        parsed = int(value)
    except ValueError:
        return None

    return parsed if parsed >= 0 else None
