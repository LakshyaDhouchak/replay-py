"""Hard limits applied while capturing request and response data."""

from dataclasses import dataclass

DEFAULT_CAPTURE_BODY_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True)
class CaptureLimits:
    max_body_bytes: int = DEFAULT_CAPTURE_BODY_BYTES
    max_headers: int = 100
    max_header_bytes: int = 16_384
    max_url_chars: int = 8_192
    max_exception_chars: int = 4_000
    max_traceback_chars: int = 20_000

    def __post_init__(self) -> None:
        for name in (
            "max_body_bytes",
            "max_headers",
            "max_header_bytes",
            "max_url_chars",
            "max_exception_chars",
            "max_traceback_chars",
        ):
            value = getattr(self, name)

            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
