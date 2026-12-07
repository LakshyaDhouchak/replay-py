"""The generated-but-unapproved regression test."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from replay.generators.assumptions import Assumption
from replay.generators.boundaries import BoundaryCase
from replay.generators.confidence import ConfidenceAssessment
from replay.generators.evidence import Evidence
from replay.generators.expectation import ExpectedBehavior


@dataclass(frozen=True, slots=True)
class RegressionCandidate:
    """A proposed test. Nothing here has been written to disk or approved."""

    snapshot_id: str
    test_name: str
    filename: str
    source: str
    confidence: ConfidenceAssessment
    assumptions: tuple[Assumption, ...]
    evidence: tuple[Evidence, ...]
    generator: str
    generator_version: int
    request_fingerprint: str = ""
    expected: ExpectedBehavior | None = None
    boundary_cases: tuple[BoundaryCase, ...] = ()

    def __post_init__(self) -> None:
        if not self.snapshot_id:
            raise ValueError("snapshot_id cannot be empty")
        if not self.source.strip():
            raise ValueError("source cannot be empty")

    @property
    def complete(self) -> bool:
        """Whether the developer confirmed the expected behaviour.

        An incomplete candidate is saved so it can be finished, but it
        cannot be approved.
        """
        return self.expected is not None

    @property
    def source_sha256(self) -> str:
        return hashlib.sha256(self.source.encode("utf-8")).hexdigest()

    @property
    def candidate_id(self) -> str:
        """Deterministic ID: identical source always yields the same ID."""
        return f"cand_{self.source_sha256[:16]}"
