"""Generator contract and options."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from replay.generators.expectation import ExpectedBehavior

if TYPE_CHECKING:
    from replay.generators.candidate import RegressionCandidate

GENERATOR_VERSION = 2

_APP_TARGET_PATTERN = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*"
    r":[A-Za-z_][A-Za-z0-9_]*$"
)


@dataclass(frozen=True, slots=True)
class GeneratorOptions:
    """User-controlled settings for test generation.

    ``app_target`` is an import path such as ``"myapp.main:app"``. When it
    is omitted, the generated test expects a ``client`` fixture supplied by
    the project's own conftest.

    ``expected`` is what the developer confirms the fixed application should
    do. Without it the candidate is incomplete: it is saved for the
    developer to finish, and it cannot be approved. ``boundary_cases`` asks
    for extra requests next to the captured one, but only where the
    snapshot itself supports them, and only with ``expected`` confirmed.
    """

    app_target: str | None = None
    redact_replacement: str = "[REDACTED]"
    max_source_bytes: int = 200_000
    expected: ExpectedBehavior | None = None
    boundary_cases: bool = False

    def __post_init__(self) -> None:
        if self.app_target is not None and not _APP_TARGET_PATTERN.fullmatch(self.app_target):
            raise ValueError("app_target must look like 'package.module:attribute'")

        if not self.redact_replacement:
            raise ValueError("redact_replacement cannot be empty")

        if self.max_source_bytes <= 0:
            raise ValueError("max_source_bytes must be positive")

        if self.boundary_cases and self.expected is None:
            raise ValueError(
                "boundary cases reuse your confirmed expectation; give --expect-status as well"
            )


class RegressionGenerator(ABC):
    """Turns a validated snapshot into a regression test candidate.

    Generators never write files and never execute captured data.
    """

    name: str

    @abstractmethod
    def generate(
        self,
        snapshot: Mapping[str, Any],
        options: GeneratorOptions | None = None,
    ) -> RegressionCandidate:
        """Return a candidate. Raises GenerationError on failure."""
