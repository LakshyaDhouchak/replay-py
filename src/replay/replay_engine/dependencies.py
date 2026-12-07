"""Dependency contracts for replay orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from replay.sandbox.backend import SandboxBackend
from replay.sandbox.policy import SandboxPolicy


@dataclass(frozen=True, slots=True)
class ReplayDependencies:
    """Explicit dependencies required by ReplayEngine."""

    snapshot_store: Any
    backend: SandboxBackend
    policy: SandboxPolicy
