"""Build a report from a sandboxed replay execution."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from replay.replay_engine.executor import ReplayExecutionReport
from replay.replay_engine.reproduction import ReproductionResult
from replay.reporting.models import ReproductionReport
from replay.utils.filesystem import atomic_write_bytes

_MAX_CHARS = 20_000


def build_reproduction_report(
    execution: ReplayExecutionReport,
    *,
    command: tuple[str, ...],
) -> ReproductionReport:
    outcome = execution.outcome
    result = execution.result

    def decode(data: bytes) -> str:
        return data.decode("utf-8", errors="replace")[-_MAX_CHARS:]

    return ReproductionReport(
        generated_at=datetime.now(UTC).isoformat(),
        snapshot_id=outcome.snapshot_id,
        status=outcome.status.value,
        command=command,
        exit_code=outcome.exit_code,
        duration_seconds=round(outcome.duration_seconds, 3),
        diagnostics=outcome.diagnostics,
        stdout=decode(result.stdout) if result else "",
        stderr=decode(result.stderr) if result else "",
    )


def reproduction_result_json(result: ReproductionResult) -> str:
    """Stable, human-diffable JSON for a reproduction result."""
    return json.dumps(result.to_dict(), indent=2, sort_keys=True) + "\n"


def write_reproduction_result(path: str | Path, result: ReproductionResult) -> Path:
    """Write the JSON report privately (0600). Refuses symlinked targets."""
    destination = Path(path)
    if destination.is_symlink():
        raise OSError("refusing to write a report through a symbolic link")
    return atomic_write_bytes(
        destination,
        reproduction_result_json(result).encode("utf-8"),
        mode=0o600,
    )
