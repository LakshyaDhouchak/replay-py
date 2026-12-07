"""Validated execution plan models for application replay."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ReplayExecutionPlan:
    """Explicit instructions for replaying a snapshot in a sandbox.

    The command and workspace are supplied by the user or trusted
    configuration. They are never loaded from the snapshot.

    This model does not execute processes or access the network.
    """

    snapshot_id: str
    workspace: Path
    command: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.snapshot_id, str) or not self.snapshot_id.strip():
            raise ValueError("snapshot_id must be a non-empty string")

        if not isinstance(self.workspace, Path) or not self.workspace.is_absolute():
            raise ValueError("workspace must be an absolute Path")

        if not self.workspace.is_dir():
            raise ValueError("workspace must be an existing directory")

        if not isinstance(self.command, tuple) or not self.command:
            raise ValueError("command must be a non-empty tuple")

        for argument in self.command:
            if not isinstance(argument, str) or not argument or "\x00" in argument:
                raise ValueError(
                    "command arguments must be non-empty strings without NUL characters"
                )

    @classmethod
    def create(
        cls,
        *,
        snapshot_id: str,
        workspace: str | Path,
        command: tuple[str, ...],
    ) -> ReplayExecutionPlan:
        """Create a plan using a normalized absolute workspace path."""
        if not isinstance(workspace, (str, Path)):
            raise ValueError("workspace must be a path")

        try:
            normalized_workspace = Path(workspace).resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError("workspace must resolve to an existing directory") from exc

        if not normalized_workspace.is_dir():
            raise ValueError("workspace must be an existing directory")

        return cls(
            snapshot_id=snapshot_id,
            workspace=normalized_workspace,
            command=command,
        )
