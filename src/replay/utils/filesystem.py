"""Basic filesystem helpers."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def ensure_directory(path: str | Path, *, mode: int = 0o700) -> Path:
    """Create a directory if needed and return its resolved path."""
    directory = Path(path)
    directory.mkdir(parents=True, exist_ok=True)

    try:
        directory.chmod(mode)
    except OSError:
        # Permission enforcement is platform-dependent. Security-sensitive
        # callers must verify permissions separately.
        pass

    return directory.resolve()


def atomic_write_bytes(
    path: str | Path,
    data: bytes,
    *,
    mode: int = 0o600,
) -> Path:
    """Atomically replace a file using a temporary file in the same directory."""
    destination = Path(path)
    parent = destination.parent
    parent.mkdir(parents=True, exist_ok=True)

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=parent,
    )
    temporary_path = Path(temporary_name)

    try:
        with os.fdopen(file_descriptor, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())

        try:
            temporary_path.chmod(mode)
        except OSError:
            pass

        os.replace(temporary_path, destination)

        try:
            destination.chmod(mode)
        except OSError:
            pass

        return destination

    except BaseException:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
