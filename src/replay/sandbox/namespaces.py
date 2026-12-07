"""Linux namespace primitives (ctypes; no third-party dependencies).

Everything here fails closed: a failed ``unshare`` raises ``OSError`` and the
caller must not continue to execute untrusted work.
"""

from __future__ import annotations

import ctypes
import os
import sys

CLONE_NEWNS = 0x00020000
CLONE_NEWCGROUP = 0x02000000
CLONE_NEWUTS = 0x04000000
CLONE_NEWIPC = 0x08000000
CLONE_NEWUSER = 0x10000000
CLONE_NEWPID = 0x20000000
CLONE_NEWNET = 0x40000000

#: Every namespace the sandbox creates. A fresh network namespace has no
#: interfaces (not even a configured loopback), which is the network boundary.
SANDBOX_NAMESPACES = (
    CLONE_NEWUSER
    | CLONE_NEWNS
    | CLONE_NEWPID
    | CLONE_NEWNET
    | CLONE_NEWIPC
    | CLONE_NEWUTS
    | CLONE_NEWCGROUP
)

#: Unprivileged identity used inside the sandbox (same as the Docker backend).
SANDBOX_UID = 65532
SANDBOX_GID = 65532


def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None, use_errno=True)


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def unshare(flags: int) -> None:
    """Call unshare(2) and raise ``OSError`` on failure."""
    if _libc().unshare(flags) != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"unshare(0x{flags:x}) failed: {os.strerror(err)}")


def drop_host_privileges() -> None:
    """Become the unprivileged sandbox identity when started as root.

    Must run *before* ``unshare``: afterwards the process holds no host
    capabilities, and a user namespace it then creates is owned by the
    unprivileged id. Unprivileged callers keep their own id.
    """
    if os.geteuid() != 0:
        return
    os.setgroups([])
    os.setresgid(SANDBOX_GID, SANDBOX_GID, SANDBOX_GID)
    os.setresuid(SANDBOX_UID, SANDBOX_UID, SANDBOX_UID)
    if os.geteuid() == 0 or os.getuid() == 0:
        raise OSError("failed to drop root privileges")


def write_id_maps(uid: int, gid: int) -> None:
    """Map host ids ``uid``/``gid`` to ``SANDBOX_UID``/``SANDBOX_GID`` inside.

    ``uid``/``gid`` must be the process's own ids, read *before* ``unshare``
    (afterwards they read as the unmapped overflow id). Only the single
    mapping a process may write for itself is used, so this works without
    root and without setuid helpers. ``setgroups`` is denied first, as the
    kernel requires.
    """
    with open("/proc/self/setgroups", "w") as handle:
        handle.write("deny")
    with open("/proc/self/uid_map", "w") as handle:
        handle.write(f"{SANDBOX_UID} {uid} 1")
    with open("/proc/self/gid_map", "w") as handle:
        handle.write(f"{SANDBOX_GID} {gid} 1")


def namespaces_supported() -> tuple[bool, str]:
    """Probe whether a child can create the full namespace set."""
    pid = os.fork()
    if pid == 0:
        try:
            drop_host_privileges()
            uid, gid = os.geteuid(), os.getegid()
            unshare(SANDBOX_NAMESPACES)
            write_id_maps(uid, gid)
            os._exit(0)
        except BaseException:
            os._exit(1)
    _, status = os.waitpid(pid, 0)
    if os.waitstatus_to_exitcode(status) == 0:
        return True, ""
    return False, "the kernel refused to create user/mount/pid/net namespaces"
