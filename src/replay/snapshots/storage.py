"""Local snapshot storage."""

from __future__ import annotations

import re
from pathlib import Path

from replay.config.models import StorageConfig
from replay.exceptions import SnapshotValidationError, StorageError
from replay.snapshots.models import Snapshot
from replay.snapshots.reader import read_snapshot
from replay.snapshots.writer import write_snapshot
from replay.utils.filesystem import ensure_directory

SNAPSHOT_SUBDIRECTORY = "snapshots"

_SNAPSHOT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class SnapshotStore:
    """Store and retrieve Replay snapshots in a local directory."""

    def __init__(self, config: StorageConfig) -> None:
        self.config = config
        root = Path(config.directory).expanduser()

        if root.is_symlink():
            raise StorageError("snapshot storage directory must not be a symlink")

        if config.create_directory:
            ensure_directory(root, mode=0o700)

        if not root.exists():
            raise StorageError(f"snapshot storage directory does not exist: {root}")

        if not root.is_dir():
            raise StorageError(f"snapshot storage path is not a directory: {root}")

        #: The Replay state directory (``.replay``): snapshots, candidates, logs.
        self.root = root.resolve()

        #: Where snapshot files live: ``<root>/snapshots``.
        self.directory = self.root / SNAPSHOT_SUBDIRECTORY

        if self.directory.is_symlink():
            raise StorageError("snapshots directory must not be a symlink")

        if config.create_directory:
            ensure_directory(self.directory, mode=0o700)

        if self.directory.exists() and not self.directory.is_dir():
            raise StorageError(f"snapshots path is not a directory: {self.directory}")

    @staticmethod
    def _validate_snapshot_id(snapshot_id: str) -> str:
        if not isinstance(snapshot_id, str):
            raise SnapshotValidationError("snapshot_id must be a string")

        if not _SNAPSHOT_ID_PATTERN.fullmatch(snapshot_id):
            raise SnapshotValidationError("invalid snapshot_id")

        return snapshot_id

    def path_for(self, snapshot_id: str) -> Path:
        """Return the validated file path for a snapshot ID."""
        safe_id = self._validate_snapshot_id(snapshot_id)
        return self.directory / f"{safe_id}.json"

    def save(self, snapshot: Snapshot) -> Path:
        """Save a snapshot to the configured storage directory."""
        destination = self.path_for(snapshot.snapshot_id)

        try:
            return write_snapshot(
                destination,
                snapshot,
                max_bytes=self.config.max_snapshot_bytes,
            )
        except OSError as exc:
            raise StorageError(f"unable to save snapshot: {snapshot.snapshot_id}") from exc

    def load(self, snapshot_id: str) -> dict[str, object]:
        """Load and verify a snapshot by ID."""
        source = self.path_for(snapshot_id)

        try:
            return read_snapshot(
                source,
                max_bytes=self.config.max_snapshot_bytes,
                verify=True,
            )
        except OSError as exc:
            raise StorageError(f"unable to load snapshot: {snapshot_id}") from exc

    def list_ids(self) -> list[str]:
        """Return IDs for regular JSON snapshot files."""
        result: list[str] = []

        if not self.directory.is_dir():
            return result

        for path in self.directory.iterdir():
            if path.is_symlink() or not path.is_file():
                continue

            if path.suffix != ".json":
                continue

            snapshot_id = path.stem
            if _SNAPSHOT_ID_PATTERN.fullmatch(snapshot_id):
                result.append(snapshot_id)

        return sorted(result)

    def delete(self, snapshot_id: str) -> bool:
        """Delete a snapshot file by ID; return whether it existed."""
        path = self.path_for(snapshot_id)

        if path.is_symlink():
            raise StorageError("refusing to delete a symlinked snapshot")

        if not path.exists():
            return False

        if not path.is_file():
            raise StorageError("snapshot path is not a regular file")

        path.unlink()
        return True
