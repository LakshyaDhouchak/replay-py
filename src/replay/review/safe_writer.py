"""Write approved tests into the project without escaping it."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from replay.exceptions import SecurityPolicyError

_FILENAME = re.compile(r"^test_replay_[a-z0-9_]{1,120}\.py$")


def _reject_symlinks(root: Path, target: Path) -> None:
    """No existing component between root and target may be a symlink."""
    current = root
    for part in target.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise SecurityPolicyError(f"refusing to write through symlink: {current.name}")


def resolve_approved_directory(
    project_root: Path,
    approved_directory: Path,
) -> tuple[Path, Path]:
    """Return (root, directory), checking it is inside root and symlink-free.

    Does not create anything.
    """
    root = Path(project_root).resolve()
    if not root.is_dir():
        raise SecurityPolicyError("project root does not exist")

    directory = (
        approved_directory if Path(approved_directory).is_absolute() else root / approved_directory
    )
    directory = Path(os.path.abspath(directory))

    try:
        directory.relative_to(root)
    except ValueError as exc:
        raise SecurityPolicyError("approved test directory must be inside the project") from exc

    _reject_symlinks(root, directory)
    return root, directory


def write_approved_test(
    *,
    project_root: Path,
    approved_directory: Path,
    filename: str,
    source: str,
) -> tuple[Path, bool]:
    """Create the test file. Returns (path, created).

    Never overwrites: if the file exists with identical content the call
    succeeds with created=False; different content raises.
    """
    if not _FILENAME.fullmatch(filename):
        raise SecurityPolicyError("unsafe test filename")

    root, directory = resolve_approved_directory(project_root, approved_directory)
    directory.mkdir(parents=True, exist_ok=True)
    _reject_symlinks(root, directory)

    destination = directory / filename
    data = source.encode("utf-8")

    if destination.is_symlink():
        raise SecurityPolicyError("refusing to write through a symlink")

    if destination.exists():
        if destination.read_bytes() == data:
            return destination, False
        raise SecurityPolicyError(f"{filename} already exists with different content")

    descriptor, temporary = tempfile.mkstemp(prefix=f".{filename}.", suffix=".tmp", dir=directory)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary_path, 0o644)
        try:
            os.link(temporary_path, destination)  # fails if it appeared
        except FileExistsError as exc:
            raise SecurityPolicyError(f"{filename} was created by another process") from exc
    finally:
        temporary_path.unlink(missing_ok=True)

    return destination, True
