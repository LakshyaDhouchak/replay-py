"""Privacy-aware serialization helpers."""

from __future__ import annotations

import json
from typing import Any

from replay.config.models import PrivacyConfig
from replay.privacy.body import redact_json_value
from replay.privacy.secrets import redact_text


def serialize_body(
    body: Any,
    config: PrivacyConfig,
) -> str:
    """Serialize a body after applying structured or textual redaction."""
    if isinstance(body, (dict, list)):
        redacted = redact_json_value(body, config)

        return json.dumps(
            redacted,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )

    if isinstance(body, str):
        return redact_text(body, config)

    if body is None:
        return ""

    return config.redact_replacement
