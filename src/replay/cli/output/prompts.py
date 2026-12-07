"""Interactive confirmation prompts."""

from __future__ import annotations

import sys


class PromptUnavailableError(Exception):
    """Raised when a confirmation is needed but nobody can answer."""


def _is_interactive() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def _read_line(prompt: str) -> str:
    return input(prompt)


def confirm(question: str, *, assume_yes: bool = False) -> bool:
    """Ask a yes/no question. Only an explicit yes counts.

    Raises PromptUnavailableError instead of guessing when the session is
    not interactive and ``assume_yes`` was not given.
    """
    if assume_yes:
        return True

    if not _is_interactive():
        raise PromptUnavailableError("confirmation required but this session is not interactive")

    try:
        answer = _read_line(f"{question} [y/N]: ")
    except (EOFError, KeyboardInterrupt):
        return False

    return answer.strip().lower() in {"y", "yes"}
