"""Last line of defence: refuse to store a snapshot that still holds secrets.

Capture already redacts. This module re-checks the finished snapshot with
the same rules, so a bug or a missed path in capture cannot silently put a
secret on disk. Messages name the *location* of a problem, never the value.
"""

from __future__ import annotations

import dataclasses
from typing import Any
from urllib.parse import parse_qsl, urlencode

from replay.config.models import PrivacyConfig
from replay.exceptions import PrivacyViolationError
from replay.privacy.headers import redact_headers
from replay.privacy.query import redact_query_string
from replay.privacy.rules import is_sensitive_name
from replay.privacy.secrets import redact_text

_MAX_DEPTH = 64
_MAX_REPORTED = 10


def sanitize_text_leaves(value: Any, config: PrivacyConfig, *, _depth: int = 0) -> Any:
    """Apply secret-pattern redaction to every string in JSON-like data."""
    if _depth > _MAX_DEPTH:
        return config.redact_replacement
    if isinstance(value, str):
        return redact_text(value, config)
    if isinstance(value, list):
        return [sanitize_text_leaves(v, config, _depth=_depth + 1) for v in value]
    if isinstance(value, tuple):
        return tuple(sanitize_text_leaves(v, config, _depth=_depth + 1) for v in value)
    if isinstance(value, dict):
        return {k: sanitize_text_leaves(v, config, _depth=_depth + 1) for k, v in value.items()}
    return value


_STAND_IN = "\x00R\x00"


def _has_secret_pattern(value: str, config: PrivacyConfig) -> bool:
    """True if redacting the text again would still change it.

    Correctly redacted text is a fixed point of redaction. A replacement
    that contains spaces is not (the patterns stop at whitespace), so our
    own replacement is swapped for a whitespace-free stand-in first.
    """
    probe_config = dataclasses.replace(config, redact_replacement=_STAND_IN)
    probe = value.replace(config.redact_replacement, _STAND_IN)
    return redact_text(probe, probe_config) != probe


def _check_value(
    value: Any, path: str, config: PrivacyConfig, found: list[str], depth: int = 0
) -> None:
    if len(found) >= _MAX_REPORTED:
        return
    if depth > _MAX_DEPTH:
        found.append(f"{path} (too deeply nested to verify)")
        return
    if isinstance(value, str):
        if _has_secret_pattern(value, config):
            found.append(f"{path} (secret pattern)")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check_value(item, f"{path}[{index}]", config, found, depth + 1)
    elif isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}"
            if isinstance(key, str) and is_sensitive_name(key, config.redact_body_fields):
                if item != config.redact_replacement:
                    found.append(f"{child} (sensitive field)")
                continue
            _check_value(item, child, config, found, depth + 1)


def _check_pairs(
    pairs: Any, path: str, config: PrivacyConfig, found: list[str], *, query: bool
) -> None:
    if not isinstance(pairs, list):
        return
    for index, pair in enumerate(pairs):
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
            continue
        name, value = pair
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        location = f"{path}[{index}] ({name})"
        if query:
            redacted = parse_qsl(
                redact_query_string(urlencode([(name, value)]), config),
                keep_blank_values=True,
            )
            if redacted != [(name, value)]:
                found.append(f"{location} (sensitive query parameter)")
        else:
            ((_, result),) = redact_headers([(name, value)], config)
            if result != value:
                found.append(f"{location} (sensitive header)")
            elif _has_secret_pattern(value, config):
                found.append(f"{location} (secret pattern)")


def find_privacy_violations(snapshot: dict[str, Any], config: PrivacyConfig) -> list[str]:
    """Locations in a snapshot dict that still look unredacted."""
    found: list[str] = []
    request = snapshot.get("request", {})
    response = snapshot.get("response", {})
    failure = snapshot.get("failure", {})

    _check_pairs(request.get("headers"), "request.headers", config, found, query=False)
    _check_pairs(request.get("query"), "request.query", config, found, query=True)
    _check_pairs(response.get("headers"), "response.headers", config, found, query=False)
    _check_value(request.get("body"), "request.body", config, found)
    _check_value(response.get("body"), "response.body", config, found)
    _check_value(request.get("url"), "request.url", config, found)
    _check_value(failure.get("message"), "failure.message", config, found)
    _check_value(failure.get("traceback"), "failure.traceback", config, found)
    _check_value(snapshot.get("metadata"), "metadata", config, found)
    return found


def ensure_no_privacy_violations(snapshot: dict[str, Any], config: PrivacyConfig) -> None:
    """Raise PrivacyViolationError when a snapshot is not safe to store."""
    found = find_privacy_violations(snapshot, config)
    if found:
        raise PrivacyViolationError(
            "snapshot rejected, sensitive data would be stored at: " + "; ".join(found)
        )
