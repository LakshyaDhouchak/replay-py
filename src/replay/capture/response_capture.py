"""Bounded and privacy-filtered response capture helpers."""

from __future__ import annotations

import json
from typing import Any

from replay.capture.capture_limits import CaptureLimits


def capture_response_headers(
    raw_headers: list[tuple[bytes, bytes]],
    *,
    limits: CaptureLimits,
    redactor: Any,
) -> dict[str, str]:
    from replay.capture.request_capture import _decode_header_pairs

    headers = _decode_header_pairs(raw_headers, limits)
    redacted: dict[str, str] = redactor.headers(headers)
    return redacted


def capture_response_body(
    chunks: bytes,
    *,
    content_type: str,
    truncated: bool,
    redactor: Any,
) -> dict[str, Any]:
    """Convert a captured response body to a safe JSON-compatible record."""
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
            text = chunks.decode("utf-8", errors="replace")
            return {
                "kind": "text",
                "value": redactor.secrets(text),
                "truncated": truncated,
            }

        return {
            "kind": "json",
            "value": redactor.body(parsed),
            "truncated": truncated,
        }

    if media_type.startswith("text/") or media_type in {
        "application/xml",
        "application/javascript",
    }:
        text = chunks.decode("utf-8", errors="replace")
        return {
            "kind": "text",
            "value": redactor.secrets(text),
            "truncated": truncated,
        }

    # Binary response bodies are deliberately not persisted.
    return {
        "kind": "omitted",
        "value": None,
        "truncated": truncated,
        "reason": "binary_or_unsupported_content_type",
    }
