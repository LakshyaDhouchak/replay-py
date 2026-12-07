"""Docker-backed Linux sandbox with restrictive execution defaults."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import BinaryIO

from replay.sandbox.backend import (
    BackendAvailability,
    BackendCapabilities,
    BackendStatus,
    ResultSandboxBackend,
    SandboxExecutionResult,
)
from replay.sandbox.mounts import WorkspaceMount
from replay.sandbox.policy import SandboxPolicy

_DEFAULT_IMAGE = "python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"

_IMAGE_PATTERN = re.compile(r"^python@sha256:[a-f0-9]{64}$")

#: Optional override for mirrors and air-gapped hosts. The value must still be a
#: digest-pinned ``python@sha256:...`` reference; tags are rejected.
IMAGE_ENV_VAR = "REPLAY_SANDBOX_IMAGE"


class _Unset:
    """Sentinel: no image argument was passed (``None`` stays invalid)."""


_UNSET = _Unset()


def default_image() -> str:
    """Return the pinned image, honouring the digest-checked env override."""
    return os.environ.get(IMAGE_ENV_VAR) or _DEFAULT_IMAGE


_MAX_PID_COUNT = 64
_CPU_LIMIT = "1"
_TEMP_SIZE = "16m"
_CLEANUP_TIMEOUT_SECONDS = 10
_PROCESS_STOP_TIMEOUT_SECONDS = 2
_OUTPUT_CHUNK_SIZE = 8192


class DockerSandboxBackend(ResultSandboxBackend):
    """Execute commands in restricted, disposable Linux containers.

    No host directories are mounted into the container.
    The container receives no network access and has a read-only root
    filesystem. Execution is bounded by timeout and output limits.

    This backend does not itself make arbitrary application code safe.
    Replay's higher-level execution pipeline must still validate inputs.
    """

    def __init__(
        self,
        *,
        image: str | _Unset = _UNSET,
        docker_executable: str = "docker",
    ) -> None:
        if isinstance(image, _Unset):
            image = default_image()

        if not isinstance(image, str) or not _IMAGE_PATTERN.fullmatch(image):
            raise ValueError("A pinned Python image digest is required")

        if (
            not isinstance(docker_executable, str)
            or not docker_executable.strip()
            or "\x00" in docker_executable
        ):
            raise ValueError("Docker executable must be non-empty")

        self._image = image
        self._docker_executable = docker_executable
        self._docker_path: str | None = None

    def _docker(self, *args: str) -> list[str]:
        """Build an argument list without invoking a shell."""
        executable = self._docker_path or self._docker_executable
        return [executable, *args]

    def check_availability(self) -> BackendAvailability:
        """Check Docker daemon and pinned image availability."""
        docker_path = shutil.which(self._docker_executable)

        if docker_path is None:
            return self._unavailable("Docker executable was not found")

        self._docker_path = str(Path(docker_path).resolve())

        try:
            info = subprocess.run(
                self._docker("info", "--format", "{{.OSType}}"),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
                shell=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return self._unavailable("Docker daemon could not be verified")

        if info.returncode != 0 or info.stdout.strip() != "linux":
            return self._unavailable("A functioning Linux Docker engine is required")

        try:
            inspect = subprocess.run(
                self._docker(
                    "image",
                    "inspect",
                    "--format",
                    "{{json .RepoDigests}}",
                    self._image,
                ),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
                shell=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return self._unavailable("The pinned sandbox image could not be inspected")

        if inspect.returncode != 0:
            return self._unavailable("The pinned sandbox image is not available locally")

        try:
            digests = json.loads(inspect.stdout)
        except (ValueError, TypeError):
            return self._unavailable("Docker returned invalid image digest information")

        if not isinstance(digests, list) or self._image not in digests:
            return self._unavailable("The configured image digest could not be verified")

        return BackendAvailability(
            status=BackendStatus.AVAILABLE,
            reason="Linux Docker engine and pinned image are available",
            capabilities=BackendCapabilities(
                network_isolation=True,
                filesystem_isolation=True,
                resource_limits=True,
                process_isolation=True,
            ),
        )

    @staticmethod
    def _unavailable(reason: str) -> BackendAvailability:
        return BackendAvailability(
            status=BackendStatus.UNAVAILABLE,
            reason=reason,
            capabilities=BackendCapabilities(
                network_isolation=False,
                filesystem_isolation=False,
                resource_limits=False,
                process_isolation=False,
            ),
        )

    @staticmethod
    def _read_bounded(
        stream: BinaryIO,
        output: bytearray,
        other_output: bytearray,
        limit: int,
        lock: threading.Lock,
        overflow: threading.Event,
    ) -> None:
        """Drain a pipe while retaining at most the combined output limit."""
        try:
            while True:
                chunk = stream.read(_OUTPUT_CHUNK_SIZE)

                if not chunk:
                    return

                with lock:
                    remaining = limit - len(output) - len(other_output)

                    if remaining > 0:
                        output.extend(chunk[:remaining])

                    if len(chunk) > remaining:
                        overflow.set()

        except OSError:
            # The process may have been stopped and its pipe closed.
            return

    @staticmethod
    def _stop_process(process: subprocess.Popen[bytes]) -> None:
        """Stop the Docker CLI process and wait for it to exit."""
        if process.poll() is not None:
            return

        try:
            process.terminate()
        except ProcessLookupError:
            return

        try:
            process.wait(timeout=_PROCESS_STOP_TIMEOUT_SECONDS)
            return
        except subprocess.TimeoutExpired:
            pass

        try:
            process.kill()
        except ProcessLookupError:
            return

        process.wait()

    def _remove_container(self, name: str) -> None:
        """Force-remove a container and report unconfirmed cleanup."""
        try:
            result = subprocess.run(
                self._docker("rm", "--force", name),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=_CLEANUP_TIMEOUT_SECONDS,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Timed out while removing sandbox container {name}") from exc
        except OSError as exc:
            raise RuntimeError(f"Could not run Docker cleanup for container {name}: {exc}") from exc

        if result.returncode == 0:
            return

        error_text = (result.stderr or result.stdout or "").strip()
        normalized_error = error_text.lower()

        # Docker's --rm may already have removed the container.
        if "no such container" in normalized_error:
            return

        if not error_text:
            error_text = f"Docker exited with status {result.returncode}"

        raise RuntimeError(
            f"Could not confirm cleanup of sandbox container {name}: {error_text[:1000]}"
        )

    @staticmethod
    def _validate_command(command: tuple[str, ...]) -> None:
        if not isinstance(command, tuple) or not command:
            raise ValueError("Command must be a non-empty tuple")

        if any(not isinstance(part, str) or not part or "\x00" in part for part in command):
            raise ValueError("Command contains an invalid argument")

    def _build_run_command(
        self,
        container_name: str,
        command: tuple[str, ...],
        policy: SandboxPolicy,
        workspace_mount: WorkspaceMount | None = None,
    ) -> list[str]:
        """Build a restrictive Docker invocation."""
        docker_args = [
            "run",
            "--rm",
            "--name",
            container_name,
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--pids-limit={_MAX_PID_COUNT}",
            f"--memory={policy.max_memory_bytes}",
            f"--cpus={_CPU_LIMIT}",
            "--user=65532:65532",
        ]

        if workspace_mount is not None:
            docker_args.extend(
                [
                    "--mount",
                    (
                        "type=bind,"
                        f"source={workspace_mount.host_path},"
                        f"target={workspace_mount.container_path},"
                        "readonly"
                    ),
                ]
            )
            docker_args.append(f"--workdir={workspace_mount.container_path}")
        else:
            docker_args.append("--workdir=/tmp")

        docker_args.extend(
            [
                "--tmpfs",
                f"/tmp:rw,noexec,nosuid,nodev,size={_TEMP_SIZE},mode=1777",
                self._image,
                *command,
            ]
        )

        return self._docker(*docker_args)

    @staticmethod
    def _cleanup_process(
        process: subprocess.Popen[bytes] | None,
        readers: list[threading.Thread],
    ) -> list[str]:
        """Stop the CLI, close pipes, and report cleanup problems."""
        problems: list[str] = []

        if process is None:
            return problems

        try:
            DockerSandboxBackend._stop_process(process)
        except Exception as exc:
            problems.append(f"Could not stop Docker CLI process: {exc}")

        # Give readers a chance to consume EOF before closing their streams.
        for reader in readers:
            reader.join(timeout=2)

        for stream in (process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError as exc:
                    problems.append(f"Could not close Docker output stream: {exc}")

        for reader in readers:
            reader.join(timeout=2)

            if reader.is_alive():
                problems.append("A Docker output reader did not terminate")

        return problems

    def execute_result(
        self,
        command: tuple[str, ...],
        *,
        policy: SandboxPolicy,
        workspace_mount: WorkspaceMount | None = None,
    ) -> SandboxExecutionResult:
        """Execute a command and return bounded output and timing."""
        self._validate_command(command)
        policy.validate()

        if workspace_mount is not None:
            if not isinstance(workspace_mount, WorkspaceMount):
                raise ValueError("workspace_mount must be a WorkspaceMount")

        availability = self.check_availability()

        if not availability.available:
            raise RuntimeError(availability.reason)

        container_name = f"replay-{uuid.uuid4().hex}"
        docker_command = self._build_run_command(
            container_name,
            command,
            policy,
            workspace_mount,
        )

        process: subprocess.Popen[bytes] | None = None
        stdout_data = bytearray()
        stderr_data = bytearray()
        output_lock = threading.Lock()
        overflow = threading.Event()
        readers: list[threading.Thread] = []
        started_at = time.monotonic()

        try:
            process = subprocess.Popen(
                docker_command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
            )

            assert process.stdout is not None
            assert process.stderr is not None

            readers = [
                threading.Thread(
                    target=self._read_bounded,
                    args=(
                        process.stdout,
                        stdout_data,
                        stderr_data,
                        policy.max_output_bytes,
                        output_lock,
                        overflow,
                    ),
                    daemon=True,
                ),
                threading.Thread(
                    target=self._read_bounded,
                    args=(
                        process.stderr,
                        stderr_data,
                        stdout_data,
                        policy.max_output_bytes,
                        output_lock,
                        overflow,
                    ),
                    daemon=True,
                ),
            ]

            for reader in readers:
                reader.start()

            deadline = started_at + policy.timeout_seconds

            while process.poll() is None:
                if overflow.is_set():
                    self._stop_process(process)
                    raise RuntimeError("Replay output exceeded the configured limit")

                if time.monotonic() >= deadline:
                    self._stop_process(process)
                    raise TimeoutError("Replay execution exceeded its time limit")

                time.sleep(0.02)

            for reader in readers:
                reader.join(timeout=2)

            if any(reader.is_alive() for reader in readers):
                raise RuntimeError("Docker output streams did not close")

            if overflow.is_set():
                raise RuntimeError("Replay output exceeded the configured limit")

            return SandboxExecutionResult(
                exit_code=(process.returncode if process.returncode is not None else 0),
                stdout=bytes(stdout_data),
                stderr=bytes(stderr_data),
                duration_seconds=time.monotonic() - started_at,
            )

        finally:
            active_exception = sys.exc_info()[1]
            cleanup_problems = self._cleanup_process(
                process,
                readers,
            )

            try:
                self._remove_container(container_name)
            except RuntimeError as exc:
                cleanup_problems.append(str(exc))

            if cleanup_problems:
                message = "Sandbox cleanup problem(s): " + "; ".join(cleanup_problems)

                if active_exception is not None:
                    active_exception.add_note(message)
                else:
                    raise RuntimeError(message)

    def execute(
        self,
        command: tuple[str, ...],
        *,
        policy: SandboxPolicy,
    ) -> int:
        """Execute a command and return its exit code."""
        result = self.execute_result(
            command,
            policy=policy,
        )
        return result.exit_code
