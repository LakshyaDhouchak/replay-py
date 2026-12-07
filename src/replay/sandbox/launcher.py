"""In-namespace launcher for the native Linux backend (``python -m``).

Stage 1 (this process, host namespaces) waits for the backend to attach it to
its cgroup, drops host privileges, unshares every namespace and forks. Stage 2
is pid 1 of the new pid namespace; it builds the root, drops capabilities,
loads seccomp and execs the command. Any failure before exec reports on the
status pipe and exits without running the command.

Imports are done up front: after privileges drop, the source tree may no
longer be readable.
"""

from __future__ import annotations

import ctypes
import json
import os
import resource
import signal
import sys

from replay.sandbox import mounts, namespaces, seccomp

_PR_SET_PDEATHSIG = 1
_PR_SET_DUMPABLE = 4
_PR_CAPBSET_DROP = 24
_PR_CAP_AMBIENT = 47
_PR_CAP_AMBIENT_CLEAR_ALL = 4
_CAP_LAST = 63
_CAP_V3 = 0x20080522
_SETUP_PREFIX = "S"
_EXEC_PREFIX = "E"


class _CapHeader(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]


class _CapData(ctypes.Structure):
    _fields_ = [
        ("effective", ctypes.c_uint32),
        ("permitted", ctypes.c_uint32),
        ("inheritable", ctypes.c_uint32),
    ]


def _drop_capabilities() -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    for cap in range(_CAP_LAST + 1):
        if libc.prctl(_PR_CAPBSET_DROP, cap, 0, 0, 0) != 0:
            if ctypes.get_errno() == 22:  # EINVAL: past the last valid cap
                break
            raise OSError(ctypes.get_errno(), "cannot drop bounding capability")
    libc.prctl(_PR_CAP_AMBIENT, _PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0)
    header = _CapHeader(_CAP_V3, 0)
    data = (_CapData * 2)()
    if libc.capset(ctypes.byref(header), data) != 0:
        raise OSError(ctypes.get_errno(), "capset failed")


def _set_hostname() -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.sethostname(b"replay-sandbox", 14) != 0:
        raise OSError(ctypes.get_errno(), "sethostname failed")


def _stage2(
    spec: dict[str, object],
    report_fd: int,
    host_ids: tuple[int, int],
    extra: tuple[tuple[str, int | None], ...],
    workspace: tuple[str, int | None] | None,
) -> None:
    """Runs as pid 1 inside the new namespaces. Never returns."""
    step = "start"
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(_PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
        # After dropping root the process is non-dumpable, which makes its
        # /proc/self files root-owned; allow it just long enough to map ids.
        libc.prctl(_PR_SET_DUMPABLE, 1, 0, 0, 0)
        step = "id mapping"
        namespaces.write_id_maps(*host_ids)
        step = "root filesystem"
        mounts.enter_rootfs(
            str(spec["root"]),
            extra_read_only=extra,
            workspace=workspace,
        )
        step = "hostname"
        _set_hostname()
        os.chdir("/workspace" if workspace is not None else "/tmp")
        step = "rlimits"
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_NOFILE, (1024, 1024))
        step = "dropping capabilities"
        _drop_capabilities()
        step = "seccomp"
        seccomp.install()
        libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0)
    except BaseException as exc:
        os.write(report_fd, f"{_SETUP_PREFIX}{step}: {type(exc).__name__}: {exc}".encode())
        os._exit(125)

    command = [str(part) for part in spec["command"]]  # type: ignore[attr-defined]
    env = {str(k): str(v) for k, v in spec["env"].items()}  # type: ignore[attr-defined]
    os.closerange(3, report_fd)
    os.closerange(report_fd + 1, 65536)
    try:
        os.execvpe(command[0], command, env)
    except OSError as exc:
        os.write(report_fd, f"{_EXEC_PREFIX}{exc}".encode())
        code = 126 if isinstance(exc, PermissionError) else 127
        os._exit(code)


def main() -> int:
    spec = json.loads(sys.argv[1])
    ctl_fd = int(os.environ["REPLAY_CTL_FD"])
    status_fd = int(os.environ["REPLAY_STATUS_FD"])

    def fail(message: str) -> int:
        os.write(status_fd, f"setup: {message}".encode())
        return 125

    if os.read(ctl_fd, 1) != b"g":
        return fail("backend aborted before the sandbox was ready")
    os.close(ctl_fd)
    try:
        # As root, detach the mounts while still privileged: the unprivileged
        # sandbox identity may not be able to walk the host path to them. An
        # unprivileged caller can already reach its own files by path.
        privileged = os.geteuid() == 0

        def tree(path: str) -> tuple[str, int | None]:
            return (path, mounts.open_tree(path) if privileged else None)

        workspace = tree(str(spec["workspace"])) if spec["workspace"] else None
        extra = tuple(
            tree(path) for path in spec["extra_read_only"] if mounts.needs_extra_bind(path)
        )
        namespaces.drop_host_privileges()
        host_ids = (os.geteuid(), os.getegid())
        namespaces.unshare(namespaces.SANDBOX_NAMESPACES)
    except OSError as exc:
        return fail(str(exc))

    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(read_fd)
        os.close(status_fd)
        _stage2(spec, write_fd, host_ids, extra, workspace)
        os._exit(125)  # unreachable

    os.close(write_fd)
    report = os.read(read_fd, 65536).decode("utf-8", "replace")
    os.close(read_fd)
    if report.startswith(_SETUP_PREFIX):
        os.write(status_fd, f"setup: {report[1:]}".encode())
        os.waitpid(pid, 0)
        return 125
    os.write(status_fd, b"ok")  # exec happened (or the command was not found)
    _, wait_status = os.waitpid(pid, 0)
    if report.startswith(_EXEC_PREFIX):
        sys.stderr.write(f"replay-sandbox: cannot execute {spec['command'][0]!r}: {report[1:]}\n")
    return (
        os.waitstatus_to_exitcode(wait_status)
        if os.WIFEXITED(wait_status)
        else (128 + os.WTERMSIG(wait_status))
    )


if __name__ == "__main__":
    sys.exit(main())
