"""cgroup (v1 and v2) resource limits with read-back verification.

A limit that cannot be written *and read back* is an error: the backend then
reports itself unavailable instead of running without the limit.
"""

from __future__ import annotations

import os
import signal
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

CGROUP_ROOT = Path("/sys/fs/cgroup")
_V1_CONTROLLERS = ("memory", "pids", "cpu")
_CPU_PERIOD_US = 100_000


class CgroupError(RuntimeError):
    """A cgroup could not be created, limited, verified or removed."""


@dataclass(frozen=True, slots=True)
class CgroupLimits:
    memory_bytes: int
    max_pids: int
    cpus: float = 1.0


def detect_version() -> int | None:
    """Return 2 for a cgroup v2 hierarchy, 1 for v1 controllers, else None."""
    if (CGROUP_ROOT / "cgroup.controllers").is_file():
        return 2
    if all((CGROUP_ROOT / name).is_dir() for name in _V1_CONTROLLERS):
        return 1
    return None


def _write(path: Path, value: str) -> None:
    try:
        path.write_text(value)
    except OSError as exc:
        raise CgroupError(f"cannot write {value!r} to {path}: {exc}") from exc


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError as exc:
        raise CgroupError(f"cannot read {path}: {exc}") from exc


def _expect(path: Path, wanted: int) -> None:
    got = _read(path)
    # The kernel rounds memory limits to a page size; never accept *higher*.
    if not got.isdigit() or int(got) > wanted or int(got) < wanted - 65536:
        raise CgroupError(f"{path} reads {got!r}, expected {wanted}")


def _own_v2_dir() -> Path:
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        if line.startswith("0::"):
            return CGROUP_ROOT / line[3:].lstrip("/")
    raise CgroupError("cannot locate this process's cgroup (v2)")


class Cgroup:
    """A disposable cgroup holding one sandbox run."""

    def __init__(self, dirs: list[Path], version: int) -> None:
        self._dirs = dirs
        self._version = version

    @classmethod
    def create(cls, limits: CgroupLimits) -> Cgroup:
        version = detect_version()
        if version is None:
            raise CgroupError("no usable cgroup hierarchy is mounted")
        name = f"replay-{uuid.uuid4().hex[:16]}"
        made: list[Path] = []
        try:
            if version == 2:
                cg = cls._create_v2(name, limits, made)
            else:
                cg = cls._create_v1(name, limits, made)
        except BaseException:
            for path in reversed(made):
                try:
                    path.rmdir()
                except OSError:
                    pass
            raise
        return cg

    @classmethod
    def _create_v2(cls, name: str, limits: CgroupLimits, made: list[Path]) -> Cgroup:
        # Try our own cgroup first (delegated subtree), then the hierarchy
        # root, which is exempt from the "no internal processes" rule.
        own = _own_v2_dir()
        parents = [own] if own == CGROUP_ROOT else [own, CGROUP_ROOT]
        last: CgroupError | None = None
        for parent in parents:
            attempt: list[Path] = []
            try:
                return cls._create_v2_in(parent, name, limits, attempt)
            except CgroupError as exc:
                last = exc
                for path in reversed(attempt):
                    try:
                        path.rmdir()
                    except OSError:
                        pass
        assert last is not None
        raise last

    @classmethod
    def _create_v2_in(
        cls, parent: Path, name: str, limits: CgroupLimits, made: list[Path]
    ) -> Cgroup:
        try:
            _write(parent / "cgroup.subtree_control", "+memory +pids +cpu")
        except CgroupError:
            pass  # may already be enabled, or not permitted; verified below
        path = parent / name
        try:
            path.mkdir()
        except OSError as exc:
            raise CgroupError(f"cannot create cgroup {path}: {exc}") from exc
        made.append(path)
        _write(path / "memory.max", str(limits.memory_bytes))
        _expect(path / "memory.max", limits.memory_bytes)
        if (path / "memory.swap.max").exists():
            _write(path / "memory.swap.max", "0")
        if (path / "memory.oom.group").exists():
            _write(path / "memory.oom.group", "1")
        _write(path / "pids.max", str(limits.max_pids))
        _expect(path / "pids.max", limits.max_pids)
        quota = int(limits.cpus * _CPU_PERIOD_US)
        _write(path / "cpu.max", f"{quota} {_CPU_PERIOD_US}")
        if _read(path / "cpu.max").split()[0] != str(quota):
            raise CgroupError("cpu.max was not applied")
        return cls([path], 2)

    @classmethod
    def _create_v1(cls, name: str, limits: CgroupLimits, made: list[Path]) -> Cgroup:
        paths: dict[str, Path] = {}
        for controller in _V1_CONTROLLERS:
            path = CGROUP_ROOT / controller / name
            try:
                path.mkdir()
            except OSError as exc:
                raise CgroupError(f"cannot create cgroup {path}: {exc}") from exc
            made.append(path)
            paths[controller] = path
        mem = paths["memory"]
        _write(mem / "memory.limit_in_bytes", str(limits.memory_bytes))
        _expect(mem / "memory.limit_in_bytes", limits.memory_bytes)
        swap = mem / "memory.memsw.limit_in_bytes"
        if swap.exists():
            _write(swap, str(limits.memory_bytes))  # no swap beyond the limit
        _write(paths["pids"] / "pids.max", str(limits.max_pids))
        _expect(paths["pids"] / "pids.max", limits.max_pids)
        quota = int(limits.cpus * _CPU_PERIOD_US)
        _write(paths["cpu"] / "cpu.cfs_period_us", str(_CPU_PERIOD_US))
        _write(paths["cpu"] / "cpu.cfs_quota_us", str(quota))
        _expect(paths["cpu"] / "cpu.cfs_quota_us", quota)
        return cls(list(paths.values()), 1)

    def add_process(self, pid: int) -> None:
        for path in self._dirs:
            _write(path / "cgroup.procs", str(pid))

    def pids(self) -> set[int]:
        found: set[int] = set()
        for path in self._dirs:
            for token in _read(path / "cgroup.procs").split():
                found.add(int(token))
        return found

    def kill_all(self, timeout: float = 5.0) -> None:
        """SIGKILL every member until the cgroup is empty."""
        if self._version == 2 and (self._dirs[0] / "cgroup.kill").exists():
            try:
                (self._dirs[0] / "cgroup.kill").write_text("1")
            except OSError:
                pass
        deadline = time.monotonic() + timeout
        while True:
            members = self.pids()
            if not members:
                return
            for pid in members:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if time.monotonic() >= deadline:
                raise CgroupError(
                    f"processes survived SIGKILL in the sandbox cgroup: {sorted(members)}"
                )
            time.sleep(0.02)

    def oom_killed(self) -> bool:
        """True if the kernel OOM-killed a member (best effort)."""
        try:
            if self._version == 2:
                text = _read(self._dirs[0] / "memory.events")
            else:
                text = _read(self._dirs[0] / "memory.oom_control")
        except CgroupError:
            return False
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] == "oom_kill" and parts[1].isdigit():
                return int(parts[1]) > 0
        return False

    def remove(self, timeout: float = 5.0) -> None:
        """Remove the cgroup directories, retrying while the kernel drains."""
        deadline = time.monotonic() + timeout
        remaining = list(self._dirs)
        while remaining:
            for path in list(remaining):
                try:
                    path.rmdir()
                    remaining.remove(path)
                except FileNotFoundError:
                    remaining.remove(path)
                except OSError:
                    pass
            if not remaining:
                return
            if time.monotonic() >= deadline:
                raise CgroupError(f"could not remove cgroup(s): {[str(p) for p in remaining]}")
            time.sleep(0.02)


def cgroups_supported() -> tuple[bool, str]:
    """Create, limit, verify and remove a throw-away cgroup."""
    try:
        cg = Cgroup.create(CgroupLimits(memory_bytes=64 * 1024 * 1024, max_pids=8))
    except CgroupError as exc:
        return False, f"cgroup limits cannot be enforced: {exc}"
    try:
        cg.remove()
    except CgroupError as exc:
        return False, str(exc)
    return True, ""
