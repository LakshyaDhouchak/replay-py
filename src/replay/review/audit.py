"""Append-only, hash-chained audit log of review decisions."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from replay.config.models import StorageConfig
from replay.constants import AUDIT_LOG_FILENAME, DEFAULT_LOG_DIRECTORY
from replay.exceptions import ReviewError, StorageError
from replay.utils.filesystem import ensure_directory

_GENESIS = "0" * 64


def _digest(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


class AuditLog:
    """Each entry stores the hash of the previous line, so edits, deletions
    and reordering of earlier entries are detectable by ``verify``."""

    def __init__(self, config: StorageConfig) -> None:
        base = Path(config.directory).expanduser()
        if base.is_symlink():
            raise StorageError("storage directory must not be a symlink")
        directory = base / DEFAULT_LOG_DIRECTORY
        if directory.is_symlink():
            raise StorageError("log directory must not be a symlink")
        self.path = ensure_directory(directory, mode=0o700) / AUDIT_LOG_FILENAME
        if self.path.is_symlink():
            raise StorageError("audit log must not be a symlink")

    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        return self.path.read_text(encoding="utf-8").splitlines()

    def append(self, event: str, **fields: Any) -> dict[str, Any]:
        """Append one event. Raises ReviewError if the log is corrupt."""
        problem = self.verify()
        if problem:
            raise ReviewError(f"audit log failed verification: {problem}")

        lines = self._lines()
        entry = {
            "time": datetime.now(UTC).isoformat(),
            "event": event,
            **fields,
            "prev_hash": _digest(lines[-1]) if lines else _GENESIS,
        }
        line = json.dumps(entry, sort_keys=True, ensure_ascii=True)

        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(self.path, flags, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as file:
            file.write(line + "\n")
            file.flush()
            os.fsync(file.fileno())
        return entry

    def entries(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self._lines()]

    def verify(self) -> str | None:
        """Return a description of the first problem, or None if intact."""
        previous = _GENESIS
        for number, line in enumerate(self._lines(), start=1):
            try:
                entry = json.loads(line)
            except ValueError:
                return f"line {number} is not valid JSON"
            if not isinstance(entry, dict) or entry.get("prev_hash") != previous:
                return f"line {number} does not follow the previous entry"
            previous = _digest(line)
        return None
