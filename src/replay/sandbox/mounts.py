"""Validated host-to-container workspace mount definitions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

WORKSPACE_CONTAINER_PATH = "/workspace"


@dataclass(frozen=True, slots=True)
class WorkspaceMount:
    """A user-approved workspace mounted read-only into a sandbox."""

    host_path: Path
    container_path: str = WORKSPACE_CONTAINER_PATH
    read_only: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.host_path, Path):
            raise ValueError("host_path must be a Path")

        if not self.host_path.is_absolute():
            raise ValueError("host_path must be absolute")

        if not self.host_path.is_dir():
            raise ValueError("host_path must be an existing directory")

        if self.container_path != WORKSPACE_CONTAINER_PATH:
            raise ValueError("Workspace mount destination must be /workspace")

        if self.read_only is not True:
            raise ValueError("Workspace mounts must be read-only")

    @classmethod
    def create(cls, workspace: str | Path) -> WorkspaceMount:
        """Resolve and validate an existing workspace directory."""
        if not isinstance(workspace, (str, Path)):
            raise ValueError("workspace must be a path")

        try:
            resolved = Path(workspace).resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError("workspace must resolve to an existing directory") from exc

        if not resolved.is_dir():
            raise ValueError("workspace must be an existing directory")

        return cls(host_path=resolved)


# ---------------------------------------------------------------------------
# Native rootfs construction (used by the Linux backend's in-namespace stage).
# ---------------------------------------------------------------------------

import ctypes  # noqa: E402
import os  # noqa: E402

_MS_RDONLY, _MS_NOSUID, _MS_NODEV, _MS_NOEXEC = 1, 2, 4, 8
_MS_REMOUNT, _MS_BIND, _MS_REC, _MS_PRIVATE = 32, 4096, 16384, 1 << 18
_MS_NOATIME, _MS_NODIRATIME = 1024, 2048
_MNT_DETACH = 2
_SYS_PIVOT_ROOT = 155  # x86-64; the Linux backend is x86-64-only (see seccomp)

#: Host directories exposed read-only so ordinary interpreters and libraries
#: resolve. Nothing else from the host (home, /etc, /var, /root...) is visible.
SYSTEM_DIRS = ("usr", "lib", "lib64", "bin", "sbin")

_ST_TO_MS = (
    (2, _MS_NOSUID),
    (4, _MS_NODEV),
    (8, _MS_NOEXEC),
    (1024, _MS_NOATIME),
    (2048, _MS_NODIRATIME),
)


def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None, use_errno=True)


def _mount(
    source: str | None, target: str, fstype: str | None, flags: int, data: str | None = None
) -> None:
    result = _libc().mount(
        source.encode() if source else None,
        target.encode(),
        fstype.encode() if fstype else None,
        ctypes.c_ulong(flags),
        data.encode() if data else None,
    )
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"mount {source or fstype or ''} -> {target}: {os.strerror(err)}")


_SYS_OPEN_TREE, _SYS_MOVE_MOUNT = 428, 429
_OPEN_TREE_CLONE, _OPEN_TREE_CLOEXEC, _AT_RECURSIVE = 1, 0o2000000, 0x8000
_MOVE_MOUNT_F_EMPTY_PATH = 4
_AT_FDCWD = -100


def open_tree(path: str) -> int:
    """Detach a recursive clone of the mount at ``path`` and return its fd.

    Done while still privileged, so the unprivileged sandbox identity never
    needs to walk (or even be able to see) the host path leading to it.
    """
    fd = int(
        _libc().syscall(
            _SYS_OPEN_TREE,
            _AT_FDCWD,
            os.fsencode(path),
            _OPEN_TREE_CLONE | _OPEN_TREE_CLOEXEC | _AT_RECURSIVE,
        )
    )
    if fd < 0:
        err = ctypes.get_errno()
        raise OSError(err, f"open_tree({path}) failed: {os.strerror(err)}")
    return fd


def attach_read_only(tree_fd: int, target: str) -> None:
    """Attach a detached tree from :func:`open_tree` at ``target``, read-only.

    Locked flags of the source mount (nosuid/nodev/noexec/atime) are carried
    over: a user namespace may not clear them.
    """
    os.makedirs(target, exist_ok=True)
    result = _libc().syscall(
        _SYS_MOVE_MOUNT, tree_fd, b"", _AT_FDCWD, os.fsencode(target), _MOVE_MOUNT_F_EMPTY_PATH
    )
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"move_mount -> {target} failed: {os.strerror(err)}")
    keep = 0
    st_flags = os.statvfs(target).f_flag
    for st_bit, ms_bit in _ST_TO_MS:
        if st_flags & st_bit:
            keep |= ms_bit
    _mount(None, target, None, _MS_BIND | _MS_REMOUNT | _MS_RDONLY | keep)


def bind_read_only(source: str, target: str) -> None:
    """Recursive bind of ``source`` onto ``target``, then remount read-only.

    For paths the sandbox identity can already reach (system directories).
    """
    if os.path.isdir(source):
        os.makedirs(target, exist_ok=True)
    else:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "ab"):
            pass
    _mount(source, target, None, _MS_BIND | _MS_REC)
    keep = 0
    for st_bit, ms_bit in _ST_TO_MS:
        if os.statvfs(source).f_flag & st_bit:
            keep |= ms_bit
    _mount(None, target, None, _MS_BIND | _MS_REMOUNT | _MS_RDONLY | keep)


def _mount_tmpfs(target: str, size: str, mode: str, *, noexec: bool, rw: bool = True) -> None:
    os.makedirs(target, exist_ok=True)
    flags = _MS_NOSUID | _MS_NODEV | (_MS_NOEXEC if noexec else 0)
    if not rw:
        flags |= _MS_RDONLY
    _mount("tmpfs", target, "tmpfs", flags, f"size={size},mode={mode}")


def needs_extra_bind(path: str) -> bool:
    """True if ``path`` is a directory not already covered by SYSTEM_DIRS."""
    real = os.path.realpath(path)
    top = real.lstrip("/").split("/", 1)[0]
    return os.path.isdir(real) and top not in SYSTEM_DIRS


#: A directory to expose: its host path and, when it was detached while
#: privileged, the fd from :func:`open_tree` (``None`` means bind by path).
Tree = tuple[str, int | None]


def _attach(tree: Tree, target: str) -> None:
    path, fd = tree
    if fd is None:
        bind_read_only(path, target)
    else:
        attach_read_only(fd, target)


def enter_rootfs(
    new_root: str,
    *,
    extra_read_only: tuple[Tree, ...] = (),
    workspace: Tree | None = None,
) -> None:
    """Build a minimal root at ``new_root`` and pivot into it.

    Must run inside fresh user+mount(+pid) namespaces with mount privileges.
    The resulting root is a read-only tmpfs; the old root is detached, so no
    host path remains reachable.
    """
    _mount(None, "/", None, _MS_REC | _MS_PRIVATE)
    _mount("tmpfs", new_root, "tmpfs", _MS_NOSUID | _MS_NODEV, "size=4m,mode=0755")

    for name in SYSTEM_DIRS:
        host = "/" + name
        dest = os.path.join(new_root, name)
        if os.path.islink(host):
            os.symlink(os.readlink(host), dest)
        elif os.path.isdir(host):
            bind_read_only(host, dest)

    for tree in extra_read_only:
        _attach(tree, os.path.join(new_root, tree[0].lstrip("/")))

    etc = os.path.join(new_root, "etc")
    os.makedirs(etc)
    with open(os.path.join(etc, "passwd"), "w") as handle:
        handle.write("sandbox:x:65532:65532:sandbox:/tmp:/usr/sbin/nologin\n")
    with open(os.path.join(etc, "group"), "w") as handle:
        handle.write("sandbox:x:65532:\n")
    if os.path.isfile("/etc/ld.so.cache"):
        bind_read_only("/etc/ld.so.cache", os.path.join(etc, "ld.so.cache"))

    dev = os.path.join(new_root, "dev")
    _mount_tmpfs(dev, "64k", "0755", noexec=True)
    for node in ("null", "zero", "full", "random", "urandom"):
        host_node = "/dev/" + node
        if os.path.exists(host_node):
            target = os.path.join(dev, node)
            with open(target, "ab"):
                pass
            _mount(host_node, target, None, _MS_BIND)
    os.symlink("/proc/self/fd", os.path.join(dev, "fd"))

    proc = os.path.join(new_root, "proc")
    os.makedirs(proc)
    _mount("proc", proc, "proc", _MS_NOSUID | _MS_NODEV | _MS_NOEXEC)

    _mount_tmpfs(os.path.join(new_root, "tmp"), "16m", "1777", noexec=True)

    if workspace is not None:
        _attach(workspace, os.path.join(new_root, "workspace"))

    # Read-only root: stray writes outside /tmp fail with EROFS.
    _mount(None, new_root, None, _MS_BIND | _MS_REMOUNT | _MS_RDONLY | _MS_NOSUID | _MS_NODEV)

    os.chdir(new_root)
    result = _libc().syscall(_SYS_PIVOT_ROOT, b".", b".")
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"pivot_root failed: {os.strerror(err)}")
    if _libc().umount2(b".", _MNT_DETACH) != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"detaching the old root failed: {os.strerror(err)}")
    os.chdir("/")
