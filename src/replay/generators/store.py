"""Local storage for generated, not-yet-approved test candidates.

Candidates live under ``<storage directory>/generated``. Nothing here is
part of the project's test suite until it is explicitly approved.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from replay.config.models import StorageConfig
from replay.constants import DEFAULT_GENERATED_DIRECTORY
from replay.exceptions import GenerationError, StorageError
from replay.generators.candidate import RegressionCandidate
from replay.review.models import (
    OPEN_STATUSES,
    CandidateStatus,
    effective_status,
)
from replay.utils.filesystem import atomic_write_bytes, ensure_directory

METADATA_FORMAT = "replay.candidate"
# Version 2 added expected_behavior, boundary_cases, complete and history,
# and replaced the single "pending_review" state with the full lifecycle.
METADATA_VERSION = 2

_TEST_NAME = re.compile(r"^test_replay_[a-z0-9_]{1,120}$")
_MAX_METADATA_BYTES = 1_000_000
_MAX_SOURCE_BYTES = 1_000_000


@dataclass(frozen=True, slots=True)
class SaveResult:
    source_path: Path
    metadata_path: Path
    created: bool  # False when an identical candidate already existed


class CandidateStore:
    """Read and write candidate files safely."""

    def __init__(self, config: StorageConfig) -> None:
        base = Path(config.directory).expanduser()
        if base.is_symlink():
            raise StorageError("storage directory must not be a symlink")

        directory = base / DEFAULT_GENERATED_DIRECTORY
        if directory.is_symlink():
            raise StorageError("generated directory must not be a symlink")

        self.directory = ensure_directory(directory, mode=0o700)

    def _paths(self, test_name: str) -> tuple[Path, Path]:
        if not _TEST_NAME.fullmatch(test_name):
            raise GenerationError("candidate has an unsafe test name")
        return (
            self.directory / f"{test_name}.py",
            self.directory / f"{test_name}.json",
        )

    @staticmethod
    def _reject_symlink(path: Path) -> None:
        if path.is_symlink():
            raise StorageError(f"refusing to use symlinked file: {path.name}")

    def load_metadata(self, test_name: str) -> dict[str, Any] | None:
        """Return stored metadata, or None when no candidate exists."""
        _, metadata_path = self._paths(test_name)
        self._reject_symlink(metadata_path)

        if not metadata_path.exists():
            return None

        if metadata_path.stat().st_size > _MAX_METADATA_BYTES:
            raise StorageError("candidate metadata is too large")

        try:
            data = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StorageError("candidate metadata is unreadable") from exc

        if not isinstance(data, dict) or data.get("format") != METADATA_FORMAT:
            raise StorageError("candidate metadata has an unexpected format")
        return data

    def list_test_names(self) -> list[str]:
        """Names of all candidates that have metadata, sorted."""
        names = []
        for path in sorted(self.directory.glob("test_replay_*.json")):
            if path.is_symlink() or not path.is_file() or not _TEST_NAME.fullmatch(path.stem):
                continue
            names.append(path.stem)
        return names

    def read_source(self, test_name: str) -> str:
        """Read a candidate's test source."""
        source_path, _ = self._paths(test_name)
        self._reject_symlink(source_path)
        try:
            if source_path.stat().st_size > _MAX_SOURCE_BYTES:
                raise StorageError("candidate source is too large")
            return source_path.read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            raise StorageError("candidate source is unreadable") from exc

    def write_metadata(self, test_name: str, data: dict[str, Any]) -> None:
        """Atomically replace a candidate's metadata."""
        _, metadata_path = self._paths(test_name)
        self._reject_symlink(metadata_path)
        atomic_write_bytes(
            metadata_path,
            (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )

    def save(
        self,
        candidate: RegressionCandidate,
        *,
        force: bool = False,
    ) -> SaveResult:
        """Write a candidate. Never overwrites a reviewed candidate.

        A candidate without confirmed expectations is stored as GENERATED
        (incomplete); a complete one is stored as NEEDS_REVIEW. An
        incomplete candidate is replaced without ``force`` by a complete one
        for the same snapshot, because nobody has reviewed it.
        """
        source_path, metadata_path = self._paths(candidate.test_name)
        self._reject_symlink(source_path)

        existing = self.load_metadata(candidate.test_name)
        replaced_id: str | None = None

        if existing is not None:
            try:
                existing_status = effective_status(existing)
            except (KeyError, ValueError) as exc:
                raise StorageError("existing candidate metadata has an unknown status") from exc

            if existing_status not in OPEN_STATUSES:
                raise GenerationError(
                    "this candidate has already been reviewed and will not be overwritten"
                )
            if existing.get("source_sha256") == candidate.source_sha256:
                return SaveResult(source_path, metadata_path, created=False)

            finishing_incomplete = (
                existing_status is CandidateStatus.GENERATED and candidate.complete
            )
            if not finishing_incomplete and not force:
                raise GenerationError(
                    "a different unreviewed candidate already exists for "
                    "this snapshot; use --force to replace it"
                )
            replaced_id = str(existing.get("candidate_id", ""))[:64] or None
        elif source_path.exists() and not force:
            raise GenerationError(
                "a file with this name already exists without metadata; use --force to replace it"
            )

        now = datetime.now(UTC).isoformat()
        history: list[dict[str, Any]] = [
            {
                "state": CandidateStatus.GENERATED.value,
                "at": now,
                "note": (f"replaces {replaced_id}" if replaced_id else "created"),
            }
        ]
        status = CandidateStatus.GENERATED
        if candidate.complete:
            status = CandidateStatus.NEEDS_REVIEW
            history.append(
                {
                    "state": status.value,
                    "at": now,
                    "note": "expected behaviour confirmed",
                }
            )

        metadata = {
            "format": METADATA_FORMAT,
            "version": METADATA_VERSION,
            "status": status.value,
            "complete": candidate.complete,
            "candidate_id": candidate.candidate_id,
            "snapshot_id": candidate.snapshot_id,
            "test_name": candidate.test_name,
            "filename": candidate.filename,
            "source_sha256": candidate.source_sha256,
            "request_fingerprint": candidate.request_fingerprint,
            "generated_at": now,
            "generator": candidate.generator,
            "generator_version": candidate.generator_version,
            "expected_behavior": (candidate.expected.to_metadata() if candidate.expected else None),
            "boundary_cases": [
                {"field": b.field, "value": b.value, "reason": b.reason}
                for b in candidate.boundary_cases
            ],
            "history": history,
            "confidence": {
                "level": candidate.confidence.level.value,
                "score": candidate.confidence.score,
                "reasons": list(candidate.confidence.reasons),
            },
            "assumptions": [
                {"code": a.code.value, "message": a.message} for a in candidate.assumptions
            ],
            "evidence": [
                {"kind": e.kind.value, "description": e.description} for e in candidate.evidence
            ],
        }

        # Source first, metadata last: a crash leaves no half-registered
        # candidate (metadata is what marks a candidate as known).
        atomic_write_bytes(source_path, candidate.source.encode("utf-8"))
        atomic_write_bytes(
            metadata_path,
            (json.dumps(metadata, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )
        return SaveResult(source_path, metadata_path, created=True)
