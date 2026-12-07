"""Committed manifest of approved tests and their hashes.

Lives next to the approved tests so a clean checkout (such as CI) can
verify the tests without Replay's local ``.replay`` directory.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from replay.exceptions import ReviewError
from replay.review.safe_writer import (
    _reject_symlinks,
    resolve_approved_directory,
)
from replay.utils.filesystem import atomic_write_bytes

MANIFEST_FILENAME = "replay_manifest.json"
MANIFEST_FORMAT = "replay.manifest"
MANIFEST_VERSION = 1
_MAX_BYTES = 1_000_000

_FILENAME = re.compile(r"^test_replay_[a-z0-9_]{1,120}\.py$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class ManifestEntry:
    filename: str
    sha256: str
    candidate_id: str
    snapshot_id: str
    approved_at: str


def _manifest_file(project_root: Path, approved_directory: Path) -> Path:
    root, directory = resolve_approved_directory(project_root, approved_directory)
    path = directory / MANIFEST_FILENAME
    if path.exists() or path.is_symlink():
        _reject_symlinks(root, path)
    return path


def read_manifest(
    project_root: Path,
    approved_directory: Path,
) -> dict[str, ManifestEntry]:
    """Read and validate the manifest. Missing file means no approvals."""
    path = _manifest_file(project_root, approved_directory)
    if not path.exists():
        return {}

    try:
        if path.stat().st_size > _MAX_BYTES:
            raise ReviewError("manifest is too large")
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReviewError("manifest is unreadable") from exc

    if (
        not isinstance(data, dict)
        or data.get("format") != MANIFEST_FORMAT
        or data.get("version") != MANIFEST_VERSION
        or not isinstance(data.get("tests"), dict)
    ):
        raise ReviewError("manifest has an unexpected format")

    entries: dict[str, ManifestEntry] = {}
    for filename, item in data["tests"].items():
        if (
            not isinstance(filename, str)
            or not _FILENAME.fullmatch(filename)
            or not isinstance(item, dict)
            or not isinstance(item.get("sha256"), str)
            or not _SHA256.fullmatch(item["sha256"])
        ):
            raise ReviewError("manifest contains an invalid entry")
        entries[filename] = ManifestEntry(
            filename=filename,
            sha256=item["sha256"],
            candidate_id=str(item.get("candidate_id", ""))[:64],
            snapshot_id=str(item.get("snapshot_id", ""))[:128],
            approved_at=str(item.get("approved_at", ""))[:64],
        )
    return entries


def add_manifest_entry(
    project_root: Path,
    approved_directory: Path,
    *,
    filename: str,
    sha256: str,
    candidate_id: str,
    snapshot_id: str,
) -> None:
    """Add or confirm an entry. Refuses to change an existing hash."""
    if not _FILENAME.fullmatch(filename) or not _SHA256.fullmatch(sha256):
        raise ReviewError("invalid manifest entry")

    entries = read_manifest(project_root, approved_directory)
    existing = entries.get(filename)
    if existing is not None:
        if existing.sha256 != sha256:
            raise ReviewError(f"{filename} is already in the manifest with a different hash")
        return

    entries[filename] = ManifestEntry(
        filename=filename,
        sha256=sha256,
        candidate_id=candidate_id,
        snapshot_id=snapshot_id,
        approved_at=datetime.now(UTC).isoformat(),
    )

    document = {
        "format": MANIFEST_FORMAT,
        "version": MANIFEST_VERSION,
        "tests": {
            name: {
                "sha256": e.sha256,
                "candidate_id": e.candidate_id,
                "snapshot_id": e.snapshot_id,
                "approved_at": e.approved_at,
            }
            for name, e in sorted(entries.items())
        },
    }
    path = _manifest_file(project_root, approved_directory)
    atomic_write_bytes(
        path,
        (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        mode=0o644,
    )
