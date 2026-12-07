"""Redaction of common secret patterns in text."""

from __future__ import annotations

import re

from replay.config.models import PrivacyConfig

_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(authorization\s*:\s*bearer)\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(
        r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token)"
        r"(\s*[=:]\s*)[^\s,;]+"
    ),
)


def redact_text(
    text: str,
    config: PrivacyConfig,
) -> str:
    """Redact common secret assignments and bearer credentials."""
    result = text

    result = _SECRET_PATTERNS[0].sub(
        lambda match: f"{match.group(1)} {config.redact_replacement}",
        result,
    )

    result = _SECRET_PATTERNS[1].sub(
        lambda match: f"{match.group(1)}{match.group(2)}{config.redact_replacement}",
        result,
    )

    return result
