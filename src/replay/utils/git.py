"""Read the current git revision without starting a subprocess."""

from __future__ import annotations

import re
from pathlib import Path

_HEX = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_REF = re.compile(r"ref: (refs/[A-Za-z0-9._/-]+)")
_MAX_BYTES = 4096


def _read_small(path: Path) -> str | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as handle:
            return handle.read(_MAX_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None


def _find_git_directory(start: Path) -> Path | None:
    for directory in (start, *start.parents):
        candidate = directory / ".git"
        if candidate.is_dir() and not candidate.is_symlink():
            return candidate
    return None


def read_git_revision(start: Path | None = None) -> str | None:
    """Return the commit hash HEAD points to, or None when unknown.

    Only reads ``.git/HEAD``, the referenced ref file and ``packed-refs``.
    Worktrees, submodules and anything unexpected give None.
    """
    git_directory = _find_git_directory((start or Path.cwd()).resolve())
    if git_directory is None:
        return None

    head = _read_small(git_directory / "HEAD")
    if head is None:
        return None
    head = head.strip()

    if _HEX.fullmatch(head):
        return head

    match = _REF.fullmatch(head)
    if match is None:
        return None
    ref = match.group(1)

    if ".." in ref.split("/"):
        return None

    loose = _read_small(git_directory / ref)
    if loose is not None and _HEX.fullmatch(loose.strip()):
        return loose.strip()

    packed = _read_small(git_directory / "packed-refs")
    if packed is not None:
        for line in packed.splitlines():
            parts = line.split(" ", maxsplit=1)
            if len(parts) == 2 and parts[1].strip() == ref:
                if _HEX.fullmatch(parts[0]):
                    return parts[0]

    return None
