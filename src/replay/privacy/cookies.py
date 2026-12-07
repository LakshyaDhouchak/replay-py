"""Cookie redaction."""

from __future__ import annotations

from collections.abc import Iterable

from replay.config.models import PrivacyConfig


def redact_cookie_header(
    value: str,
    config: PrivacyConfig,
) -> str:
    """Redact cookie values while preserving cookie names."""
    if config.redact_all_cookies:
        return config.redact_replacement

    parts: list[str] = []

    for item in value.split(";"):
        name, separator, _cookie_value = item.partition("=")

        if not separator:
            parts.append(item.strip())
            continue

        parts.append(f"{name.strip()}={config.redact_replacement}")

    return "; ".join(parts)


def redact_cookie_headers(
    headers: Iterable[tuple[str, str]],
    config: PrivacyConfig,
) -> tuple[tuple[str, str], ...]:
    """Redact Cookie and Set-Cookie headers."""
    result: list[tuple[str, str]] = []

    for name, value in headers:
        normalized_name = name.strip().lower()

        if normalized_name in {"cookie", "set-cookie"}:
            result.append(
                (
                    name,
                    redact_cookie_header(value, config),
                )
            )
        else:
            result.append((name, value))

    return tuple(result)
