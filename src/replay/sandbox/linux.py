"""Native Linux sandbox backend (namespaces, mounts, seccomp, cgroups).

Layers, outermost first: the backend creates a cgroup (memory, pids, cpu) and
a process group; a launcher process unshares user/mount/pid/net/ipc/uts/cgroup
namespaces; the pid-1 child pivots into a minimal read-only root, drops every
capability, sets ``no_new_privs``, loads a seccomp filter and execs the command.
On timeout or output overflow the process group, the pid namespace and the
cgroup are all killed.

Failing closed: ``check_availability`` actually exercises every layer, and
``execute_result`` refuses to run if any of them is missing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from replay.sandbox import namespaces, resources, seccomp
from replay.sandbox.backend import (
    BackendAvailability,
    BackendCapabilities,
    BackendStatus,
    ResultSandboxBackend,
    SandboxExecutionResult,
)
from replay.sandbox.environment import sandbox_environment
from replay.sandbox.mounts import WorkspaceMount
from replay.sandbox.policy import SandboxPolicy
from replay.sandbox.process import (
    OutputLimitError,
    kill_process_group,
    run_bounded,
)

MAX_PIDS = 64
CPU_LIMIT = 1.0
SETUP_FAILED_MARKER = "setup:"


class LinuxSandboxBackend(ResultSandboxBackend):
    """Run commands under native Linux isolation primitives."""

    def __init__(self, *, extra_read_only: tuple[str, ...] = ()) -> None:
        self._extra_read_only = tuple(
            os.path.realpath(p) for p in (sys.base_prefix, *extra_read_only)
        )

    # -- availability -------------------------------------------------------

    @staticmethod
    def _unavailable(reason: str) -> BackendAvailability:
        return BackendAvailability(
            status=BackendStatus.UNAVAILABLE,
            reason=reason,
            capabilities=BackendCapabilities(False, False, False, False),
        )

    def check_availability(self) -> BackendAvailability:
        if not namespaces.is_linux():
            return self._unavailable("The native sandbox requires Linux")
        ok, reason = seccomp.supported()
        if not ok:
            return self._unavailable(reason)
        ok, reason = resources.cgroups_supported()
        if not ok:
            return self._unavailable(reason)
        true_bin = next((p for p in ("/usr/bin/true", "/bin/true") if os.path.exists(p)), None)
        if true_bin is None:
            return self._unavailable("No 'true' binary to probe the sandbox with")
        try:
            result = self._run((true_bin,), SandboxPolicy(timeout_seconds=15), None)
        except (RuntimeError, TimeoutError, OSError, ValueError) as exc:
            return self._unavailable(f"Native sandbox probe failed: {exc}")
        if result.exit_code != 0:
            return self._unavailable("Native sandbox probe command failed")
        return BackendAvailability(
            status=BackendStatus.AVAILABLE,
            reason="Native Linux sandbox verified end to end",
            capabilities=BackendCapabilities(True, True, True, True),
        )

    # -- execution ----------------------------------------------------------

    @staticmethod
    def _validate_command(command: tuple[str, ...]) -> None:
        if not isinstance(command, tuple) or not command:
            raise ValueError("Command must be a non-empty tuple")
        if any(not isinstance(p, str) or not p or "\x00" in p for p in command):
            raise ValueError("Command contains an invalid argument")

    def execute_result(
        self,
        command: tuple[str, ...],
        *,
        policy: SandboxPolicy,
        workspace_mount: WorkspaceMount | None = None,
    ) -> SandboxExecutionResult:
        self._validate_command(command)
        policy.validate()
        if workspace_mount is not None and not isinstance(workspace_mount, WorkspaceMount):
            raise ValueError("workspace_mount must be a WorkspaceMount")
        availability = self.check_availability()
        if not availability.available:
            raise RuntimeError(availability.reason)
        return self._run(command, policy, workspace_mount)

    def execute(self, command: tuple[str, ...], *, policy: SandboxPolicy) -> int:
        return self.execute_result(command, policy=policy).exit_code

    def _run(
        self,
        command: tuple[str, ...],
        policy: SandboxPolicy,
        workspace_mount: WorkspaceMount | None,
    ) -> SandboxExecutionResult:
        # Everything that can fail *before* a command exists happens first.
        cgroup = resources.Cgroup.create(
            resources.CgroupLimits(
                memory_bytes=policy.max_memory_bytes,
                max_pids=MAX_PIDS,
                cpus=CPU_LIMIT,
            )
        )
        base = Path(tempfile.mkdtemp(prefix="replay-root-"))
        base.chmod(0o755)
        root = base / "root"
        root.mkdir(mode=0o755)

        spec = {
            "command": list(command),
            "root": str(root),
            "extra_read_only": list(self._extra_read_only),
            "workspace": (str(workspace_mount.host_path) if workspace_mount is not None else None),
            "env": sandbox_environment(),
        }
        ctl_r, ctl_w = os.pipe()
        status_r, status_w = os.pipe()
        process: subprocess.Popen[bytes] | None = None
        problems: list[str] = []
        outcome: SandboxExecutionResult | None = None

        def kill_tree() -> None:
            if process is not None:
                kill_process_group(process.pid)
            try:
                cgroup.kill_all()
            except resources.CgroupError as exc:
                problems.append(str(exc))

        try:
            process = subprocess.Popen(
                [sys.executable, "-I", "-m", "replay.sandbox.launcher", json.dumps(spec)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                pass_fds=(ctl_r, status_w),
                env={"REPLAY_CTL_FD": str(ctl_r), "REPLAY_STATUS_FD": str(status_w)},
                cwd=str(base),
                start_new_session=True,
                shell=False,
            )
            os.close(ctl_r)
            os.close(status_w)
            ctl_r = status_w = -1

            def release() -> None:
                # Join the cgroup first, *then* let the launcher proceed.
                cgroup.add_process(process.pid)
                os.write(ctl_w, b"g")

            try:
                run = run_bounded(
                    process,
                    timeout_seconds=policy.timeout_seconds,
                    max_output_bytes=policy.max_output_bytes,
                    kill_tree=kill_tree,
                    on_started=release,
                )
            except OutputLimitError as exc:
                raise RuntimeError(str(exc)) from exc

            status = os.read(status_r, 65536).decode("utf-8", "replace")
            if not status.startswith("ok"):
                raise RuntimeError(
                    "Sandbox setup failed (nothing was executed): "
                    + (status or "launcher exited without a status")
                )
            code = run.returncode
            if code < 0:
                # The launcher itself was killed by a signal (for example the
                # cgroup OOM killer, which kills the whole group). Report it
                # the way a shell and the Docker backend do: 128 + signal.
                code = 128 - code
            if code == 137 and cgroup.oom_killed():
                run_stderr = run.stderr + b"\n[replay-sandbox] killed: memory limit exceeded\n"
            else:
                run_stderr = run.stderr
            outcome = SandboxExecutionResult(
                exit_code=code,
                stdout=run.stdout,
                stderr=run_stderr,
                duration_seconds=run.duration_seconds,
            )
        finally:
            active = sys.exc_info()[1]
            try:
                kill_tree()
            except Exception as exc:  # pragma: no cover - defensive
                problems.append(f"kill failed: {exc}")
            for fd in (ctl_r, ctl_w, status_r, status_w):
                if fd >= 0:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            try:
                cgroup.remove()
            except resources.CgroupError as exc:
                problems.append(str(exc))
            shutil.rmtree(base, ignore_errors=True)
            if base.exists():
                problems.append(f"could not remove {base}")
            if problems:
                message = "Sandbox cleanup problem(s): " + "; ".join(problems)
                if active is not None:
                    active.add_note(message)
                else:
                    raise RuntimeError(message)
        assert outcome is not None
        return outcome
