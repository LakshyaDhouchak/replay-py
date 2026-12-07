"""High-level privacy redactor."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from replay.config.models import PrivacyConfig
from replay.privacy.body import redact_json_value
from replay.privacy.cookies import redact_cookie_headers
from replay.privacy.headers import redact_headers
from replay.privacy.query import redact_query_string, redact_url
from replay.privacy.secrets import redact_text
from replay.privacy.serializer import serialize_body
from replay.privacy.validator import (
    validate_header_names,
    validate_privacy_config,
)


class Redactor:
    """Apply configured redaction to captured request and response data."""

    def __init__(
        self,
        config: PrivacyConfig | None = None,
    ) -> None:
        self.config = config or PrivacyConfig()
        validate_privacy_config(self.config)

    def headers(
        self,
        headers: Mapping[str, str] | Iterable[tuple[str, str]],
    ) -> Any:
        """Redact HTTP headers.

        The result keeps the shape of the input: a mapping in gives a
        dict out; an iterable of pairs gives a tuple of pairs out.
        """
        if isinstance(headers, Mapping):
            return dict(self.headers(tuple(headers.items())))

        header_list = tuple(headers)
        validate_header_names(header_list)

        # Cookie headers receive cookie-aware redaction.
        cookie_redacted = redact_cookie_headers(
            header_list,
            self.config,
        )

        return redact_headers(
            cookie_redacted,
            self.config,
        )

    def query(self, query_string: str) -> str:
        """Redact sensitive parameters in a raw query string."""
        return redact_query_string(query_string, self.config)

    def secrets(self, text: str) -> str:
        """Redact common secret patterns (bearer tokens, password=...)."""
        return redact_text(text, self.config)

    def url(self, url: str) -> str:
        """Redact sensitive query parameters from a URL."""
        return redact_url(url, self.config)

    def body(self, body: Any) -> Any:
        """Return a redacted JSON-like body."""
        return redact_json_value(body, self.config)

    def body_text(self, body: Any) -> str:
        """Return a redacted serialized body."""
        return serialize_body(body, self.config)
