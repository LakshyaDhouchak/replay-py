"""Request-scoped context helpers for Replay."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from replay.utils.ids import new_id


@dataclass(frozen=True, slots=True)
class ReplayContext:
    """Context associated with one application request."""

    request_id: str
    capture_enabled: bool = True


_current_context: ContextVar[ReplayContext | None] = ContextVar(
    "replay_current_context",
    default=None,
)

_capture_suppressed: ContextVar[bool] = ContextVar(
    "replay_capture_suppressed",
    default=False,
)


def current_context() -> ReplayContext | None:
    """Return the current Replay context, if one exists."""
    return _current_context.get()


def current_request_id() -> str | None:
    """Return the current request identifier."""
    context = current_context()
    return context.request_id if context is not None else None


def is_capture_enabled() -> bool:
    """Return whether capture is enabled in the current context."""
    context = current_context()

    if _capture_suppressed.get():
        return False

    return context is None or context.capture_enabled


@contextmanager
def request_context(
    request_id: str | None = None,
    *,
    capture_enabled: bool = True,
) -> Iterator[ReplayContext]:
    """Set a context for the duration of a request.

    ContextVar values are isolated between asynchronous tasks and restored
    when the context exits.
    """
    context = ReplayContext(
        request_id=request_id or new_id(),
        capture_enabled=capture_enabled,
    )

    token = _current_context.set(context)

    try:
        yield context
    finally:
        _current_context.reset(token)


@contextmanager
def suppress_capture() -> Iterator[None]:
    """Temporarily disable capture for internal Replay operations."""
    token = _capture_suppressed.set(True)

    try:
        yield
    finally:
        _capture_suppressed.reset(token)
