"""Shared exception capture helper for framework integrations."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable
from typing import Any

_LOGGER = logging.getLogger("replay.capture")


def safe_exception_details(
    exc: Exception,
    *,
    redactor: Any,
    max_chars: int = 4_000,
) -> dict[str, str]:
    """Return bounded exception details with message secret redaction."""
    message = str(exc)[:max_chars]

    return {
        "type": type(exc).__name__[:200],
        "message": redactor.secrets(message),
    }


def make_exception_recorder(
    recorder: Callable[[dict[str, Any]], Any],
    *,
    redactor: Any,
    max_chars: int = 4_000,
) -> Callable[[Exception], Any]:
    """Create a callback that records exception details best-effort.

    This callback does not suppress the exception. The framework integration
    remains responsible for propagating it or producing its normal response.
    """

    def record_exception(exc: Exception) -> Any:
        try:
            result = recorder(
                {
                    "capture_version": 1,
                    "exception": safe_exception_details(
                        exc,
                        redactor=redactor,
                        max_chars=max_chars,
                    ),
                }
            )

            if inspect.isawaitable(result):
                return result

            return None

        except Exception:
            _LOGGER.exception("Replay exception recorder failed")
            return None

    return record_exception
