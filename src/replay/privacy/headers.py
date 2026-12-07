"""HTTP header redaction."""

from __future__ import annotations

from collections.abc import Iterable

from replay.config.models import PrivacyConfig
from replay.privacy.rules import is_sensitive_name


def redact_headers(
    headers: Iterable[tuple[str, str]],
    config: PrivacyConfig,
) -> tuple[tuple[str, str], ...]:
    """Redact sensitive HTTP header values."""
    sensitive_headers = {name.strip().lower() for name in config.redact_headers}

    result: list[tuple[str, str]] = []

    for name, value in headers:
        normalized_name = name.strip().lower()

        # Exact configured names, plus any header whose name carries a
        # credential word (x-auth-token, x-client-secret, ...).
        if normalized_name in sensitive_headers or is_sensitive_name(name):
            result.append((name, config.redact_replacement))
        else:
            result.append((name, value))

    return tuple(result)
