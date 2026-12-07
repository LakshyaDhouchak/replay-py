"""Default sensitive-data redaction rules."""

from __future__ import annotations

DEFAULT_SENSITIVE_NAMES = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "apikey",
        "client_secret",
        "private_key",
        "authorization",
        "credential",
        "credentials",
        "session",
        "session_id",
        "ssn",
        "credit_card",
        "card_number",
        "cvv",
    }
)


def normalize_sensitive_name(value: str) -> str:
    """Normalize a field name for sensitive-name comparison."""
    return value.strip().lower().replace("-", "_")


def is_sensitive_name(
    name: str,
    additional_names: tuple[str, ...] = (),
) -> bool:
    """Return whether a field name should be considered sensitive."""
    normalized = normalize_sensitive_name(name)

    sensitive_names = DEFAULT_SENSITIVE_NAMES | frozenset(
        normalize_sensitive_name(item) for item in additional_names
    )

    if normalized in sensitive_names:
        return True

    # Catch common suffix/prefix patterns without matching every field
    # containing the word "key" or "id".
    sensitive_fragments = (
        "password",
        "passwd",
        "secret",
        "token",
        "credential",
        "api_key",
        "private_key",
    )

    return any(fragment in normalized for fragment in sensitive_fragments)
