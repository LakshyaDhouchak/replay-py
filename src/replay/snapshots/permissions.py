"""Filesystem permission helpers for Replay snapshot data."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from replay.exceptions import StorageError

PRIVATE_DIRECTORY_MODE = 0o700
PRIVATE_FILE_MODE = 0o600


def set_private_directory(path: str | Path) -> Path:
    """Create a directory and attempt to restrict access to its owner."""
    directory = Path(path)
    directory.mkdir(parents=True, exist_ok=True)

    if os.name == "posix":
        directory.chmod(PRIVATE_DIRECTORY_MODE)

        actual_mode = stat.S_IMODE(directory.stat().st_mode)
        if actual_mode & 0o077:
            raise StorageError(f"directory permissions are too broad: {directory}")

    return directory


def set_private_file(path: str | Path) -> Path:
    """Restrict an existing file to owner read/write on POSIX."""
    file_path = Path(path)

    if not file_path.is_file():
        raise StorageError(f"not a regular file: {file_path}")

    if os.name == "posix":
        file_path.chmod(PRIVATE_FILE_MODE)

        actual_mode = stat.S_IMODE(file_path.stat().st_mode)
        if actual_mode & 0o077:
            raise StorageError(f"file permissions are too broad: {file_path}")

    return file_path
