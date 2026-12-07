"""Small standard-library console helpers for Replay."""

from __future__ import annotations

import sys
from typing import TextIO


def write(
    message: str = "",
    *,
    stream: TextIO | None = None,
) -> None:
    """Write a message to the selected output stream."""
    target = stream if stream is not None else sys.stdout
    target.write(f"{message}\n")


def info(message: str) -> None:
    """Write an informational message."""
    write(message)


def success(message: str) -> None:
    """Write a success message."""
    write(f"[OK] {message}")


def warning(message: str) -> None:
    """Write a warning message to stderr."""
    write(f"[WARNING] {message}", stream=sys.stderr)


def error(message: str) -> None:
    """Write an error message to stderr."""
    write(f"[ERROR] {message}", stream=sys.stderr)
