"""Safely inspect a snapshot before replay execution."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path
from typing import Any, cast

from replay.cli.output.console import error, info, success, write
from replay.config.models import ReplayConfig
from replay.exceptions import ReplayError
from replay.replay_engine.engine import ReplayEngine
from replay.replay_engine.execution import ReplayExecutionPlan
from replay.replay_engine.reproducer import Reproducer
from replay.replay_engine.reproduction import ReproductionResult, ReproductionStatus
from replay.reporting.reproduction_report import (
    build_reproduction_report,
    reproduction_result_json,
    write_reproduction_result,
)
from replay.reporting.terminal import render_reproduction, render_reproduction_result
from replay.sandbox.backend import SandboxBackend
from replay.sandbox.docker_backend import DockerSandboxBackend
from replay.sandbox.linux import LinuxSandboxBackend
from replay.sandbox.policy import SandboxPolicy
from replay.sdk.configure import get_config
from replay.snapshots.storage import SnapshotStore

EXIT_REPRODUCED = 0
EXIT_NOT_REPRODUCED = 1
EXIT_USAGE = 2
EXIT_UNDECIDED = 3
EXIT_TIMEOUT = 4


def exit_code_for(result: ReproductionResult) -> int:
    """Map a reproduction result to a process exit code."""
    if result.timed_out:
        return EXIT_TIMEOUT
    if result.status is ReproductionStatus.REPRODUCED:
        return EXIT_REPRODUCED
    if result.status in (
        ReproductionStatus.PARTIALLY_REPRODUCED,
        ReproductionStatus.NOT_REPRODUCED,
    ):
        return EXIT_NOT_REPRODUCED
    return EXIT_UNDECIDED


def _replay_in_process(
    args: Namespace,
    store: SnapshotStore,
    config: ReplayConfig,
    snapshot_id: str,
) -> int:
    """``--app``: replay the request against the app and classify it."""
    as_json = getattr(args, "format", "text") == "json"
    timeout = getattr(args, "timeout", None)
    if timeout is not None and timeout <= 0:
        error("--timeout must be greater than zero.")
        return EXIT_USAGE

    root = getattr(args, "project_root", None)
    reproducer = Reproducer(store, config, project_root=Path(root) if root else None)

    try:
        result = reproducer.reproduce(
            snapshot_id,
            app_target=str(args.app),
            timeout_seconds=timeout,
        )
    except (ReplayError, OSError, ValueError, TypeError) as exc:
        error(f"Reproduction could not start: {exc}")
        return 1

    if as_json:
        write(reproduction_result_json(result).rstrip("\n"))
    else:
        write(render_reproduction_result(result))

    report_path = getattr(args, "report", None)
    if report_path:
        try:
            written = write_reproduction_result(report_path, result)
        except OSError as exc:
            error(f"Could not write the report: {exc}")
            return 1
        if not as_json:
            info(f"Report written to {written}")

    return exit_code_for(result)


def make_backend(name: str) -> SandboxBackend:
    """Return the explicitly chosen backend. There is no automatic fallback:
    a missing backend fails closed instead of silently weakening isolation."""
    if name == "docker":
        return DockerSandboxBackend()
    if name == "linux":
        return LinuxSandboxBackend()
    raise ValueError(f"Unknown sandbox backend: {name!r}")


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
    backend: SandboxBackend | None = None,
) -> int:
    """Verify a snapshot; with --execute, also run a reviewed command in
    the chosen sandbox (docker or native linux) and report the result."""
    snapshot_id = str(args.snapshot_id).strip()

    if not snapshot_id:
        error("A snapshot ID is required.")
        return 2

    wants_execution = bool(getattr(args, "execute", False))
    workspace = getattr(args, "workspace", None)
    command = list(getattr(args, "sandbox_command", None) or [])
    if command and command[0] == "--":
        command = command[1:]

    if getattr(args, "app", None) and wants_execution:
        error("--app and --execute cannot be combined: choose one.")
        return EXIT_USAGE

    if not wants_execution and (workspace or command):
        error("--workspace and --command only apply together with --execute. Nothing was executed.")
        return 2

    if wants_execution and (not workspace or not command):
        error(
            "--execute needs both --workspace DIR and "
            "--command COMMAND [ARGS...] (last on the line)."
        )
        return 2

    try:
        selected_config = config if config is not None else get_config()
        store = SnapshotStore(selected_config.storage)
        snapshot_path = store.path_for(snapshot_id)

        if snapshot_path.is_symlink():
            error("Refusing to read a symlinked snapshot.")
            return 1

        if not snapshot_path.is_file():
            error(f"Snapshot not found: {snapshot_id}")
            return 1

        snapshot = store.load(snapshot_id)

    except (ReplayError, OSError, ValueError, TypeError) as exc:
        error(f"Snapshot preflight failed: {exc}")
        return 1

    stored_id = snapshot.get("snapshot_id")
    if stored_id != snapshot_id:
        error(f"Snapshot identity mismatch: requested {snapshot_id!r}, stored {stored_id!r}.")
        return 1

    request = cast("dict[str, Any]", snapshot["request"])
    response = cast("dict[str, Any]", snapshot["response"])
    failure = cast("dict[str, Any]", snapshot["failure"])

    if getattr(args, "app", None):
        if workspace or command:
            error("--workspace and --command only apply together with --execute.")
            return EXIT_USAGE
        return _replay_in_process(args, store, selected_config, snapshot_id)

    if not wants_execution:
        for flag in ("timeout", "report"):
            if getattr(args, flag, None) is not None:
                error(f"--{flag} only applies together with --app. Nothing was executed.")
                return EXIT_USAGE

    success("Snapshot integrity and schema validation passed.")
    info(f"Snapshot ID: {stored_id}")
    info(f"Captured at: {snapshot['captured_at']}")
    info(f"Request: {request['method']} {request['url']}")
    info(f"Response status: {response['status_code']}")
    info(f"Failure type: {failure['type']}")
    info(f"Failure message: {failure['message']}")

    if not wants_execution:
        info(
            "Preflight complete. No application code was executed, "
            "no network requests were made, and no application files were "
            "changed."
        )
        info(
            "To run a command you have reviewed in a sandbox, add "
            "--execute --workspace DIR --command COMMAND [ARGS...]."
        )
        return 0

    try:
        plan = ReplayExecutionPlan.create(
            snapshot_id=snapshot_id,
            workspace=str(workspace),
            command=tuple(command),
        )
        execution_config = selected_config.execution
        policy = SandboxPolicy(
            allow_network=execution_config.allow_network,
            allow_subprocesses=execution_config.allow_subprocesses,
            timeout_seconds=execution_config.timeout_seconds,
            max_output_bytes=execution_config.max_output_bytes,
        )
    except (ValueError, TypeError) as exc:
        error(f"Invalid execution request: {exc}")
        return 2

    sandbox_name = getattr(args, "sandbox", None) or "docker"
    info(
        f"Preflight passed. Running the command you supplied in the {sandbox_name} "
        "sandbox: no network, read-only workspace."
    )
    engine = ReplayEngine(
        store,
        backend=backend if backend is not None else make_backend(sandbox_name),
        policy=policy,
    )

    try:
        execution = engine.execute(plan)
    except (ReplayError, OSError, ValueError, TypeError) as exc:
        error(f"Sandbox execution failed: {exc}")
        return 1

    report = build_reproduction_report(execution, command=tuple(command))
    write(render_reproduction(report))
    return 0 if report.status == "succeeded" else 1
