"""URL query parameter redaction."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from replay.config.models import PrivacyConfig
from replay.privacy.rules import normalize_sensitive_name


def redact_query_string(
    query: str,
    config: PrivacyConfig,
) -> str:
    """Redact sensitive values in a query string."""
    sensitive_names = {normalize_sensitive_name(name) for name in config.redact_query_parameters}

    pairs = parse_qsl(
        query,
        keep_blank_values=True,
        strict_parsing=False,
    )

    redacted_pairs: list[tuple[str, str]] = []

    for name, value in pairs:
        normalized_name = normalize_sensitive_name(name)

        if normalized_name in sensitive_names:
            redacted_pairs.append((name, config.redact_replacement))
        else:
            redacted_pairs.append((name, value))

    return urlencode(redacted_pairs, doseq=True)


def redact_url(
    url: str,
    config: PrivacyConfig,
) -> str:
    """Redact sensitive query parameters from a URL."""
    parts = urlsplit(url)

    redacted_query = redact_query_string(
        parts.query,
        config,
    )

    return urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            redacted_query,
            parts.fragment,
        )
    )
