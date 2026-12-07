"""Observable capture outcomes.

Counters only increase when something actually happened: ``saved`` is
incremented after the recorder returned successfully, never before.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CaptureStats:
    """A point-in-time copy of the capture counters."""

    saved: int = 0
    failed: int = 0
    timed_out: int = 0
    privacy_rejected: int = 0

    @property
    def attempted(self) -> int:
        return self.saved + self.failed + self.timed_out + self.privacy_rejected


_LOCK = threading.Lock()
_COUNTS = {"saved": 0, "failed": 0, "timed_out": 0, "privacy_rejected": 0}


def record_outcome(name: str) -> None:
    with _LOCK:
        _COUNTS[name] += 1


def get_capture_stats() -> CaptureStats:
    """Counters since the process started (or the last reset)."""
    with _LOCK:
        return CaptureStats(**_COUNTS)


def reset_capture_stats() -> None:
    with _LOCK:
        for key in _COUNTS:
            _COUNTS[key] = 0
