"""Native Linux sandbox: every isolation layer is exercised for real."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from replay.sandbox import resources, seccomp
from replay.sandbox.backend import BackendStatus, ResultSandboxBackend
from replay.sandbox.linux import LinuxSandboxBackend
from replay.sandbox.mounts import WorkspaceMount
from replay.sandbox.policy import SandboxPolicy

linux = pytest.mark.linux_sandbox


@pytest.fixture(scope="module")
def backend() -> LinuxSandboxBackend:
    return LinuxSandboxBackend()


def py(backend: LinuxSandboxBackend, code: str, **policy: float | int):
    result = backend.execute_result(
        ("python", "-c", textwrap.dedent(code)),
        policy=SandboxPolicy(**policy),  # type: ignore[arg-type]
    )
    return result


# --- contract / availability ------------------------------------------------


def test_is_a_result_backend() -> None:
    assert issubclass(LinuxSandboxBackend, ResultSandboxBackend)


@linux
def test_availability_reports_all_capabilities(backend: LinuxSandboxBackend) -> None:
    availability = backend.check_availability()
    assert availability.status is BackendStatus.AVAILABLE
    caps = availability.capabilities
    assert caps.network_isolation and caps.filesystem_isolation
    assert caps.resource_limits and caps.process_isolation


def test_rejects_invalid_commands(backend: LinuxSandboxBackend) -> None:
    with pytest.raises(ValueError):
        backend.execute_result((), policy=SandboxPolicy())
    with pytest.raises(ValueError):
        backend.execute_result(("python", "a\x00b"), policy=SandboxPolicy())


def test_policy_still_rejects_network(backend: LinuxSandboxBackend) -> None:
    with pytest.raises(ValueError):
        backend.execute_result(("true",), policy=SandboxPolicy(allow_network=True))


# --- identity, capabilities, filesystem ----------------------------------------


@linux
def test_runs_unprivileged_as_pid_one_with_no_capabilities(
    backend: LinuxSandboxBackend,
) -> None:
    result = py(
        backend,
        """
        import os
        status = open('/proc/self/status').read()
        field = lambda name: status.split(name + ':')[1].split()[0]
        print(os.getuid(), os.getgid(), os.getpid())
        print(field('CapEff'), field('CapPrm'), field('CapBnd'), field('CapAmb'))
        print(field('NoNewPrivs'), field('Seccomp'))
        """,
    )
    lines = result.stdout.decode().splitlines()
    assert result.exit_code == 0, result.stderr
    assert lines[0] == "65532 65532 1"
    assert set(lines[1].split()) == {"0000000000000000"}
    assert lines[2] == "1 2"  # no_new_privs, seccomp filter mode


@linux
def test_host_filesystem_is_not_visible(backend: LinuxSandboxBackend, tmp_path: Path) -> None:
    secret = tmp_path / "host-secret.txt"
    secret.write_text("TOP-SECRET")
    result = py(
        backend,
        f"""
        import os
        print(sorted(os.listdir('/')))
        for path in ({str(secret)!r}, '/root', '/home', '/etc/shadow', '/var', '/sys'):
            print(path, os.path.exists(path))
        """,
    )
    out = result.stdout.decode()
    assert result.exit_code == 0, result.stderr
    assert "TOP-SECRET" not in out
    assert out.count("False") == 6


@linux
def test_root_is_read_only_but_tmp_is_writable(backend: LinuxSandboxBackend) -> None:
    result = py(
        backend,
        """
        import os
        for path in ('/x', '/usr/x', '/etc/passwd', '/proc/x'):
            try:
                open(path, 'w').write('x')
            except OSError as exc:
                print(path, 'blocked', exc.errno)
            else:
                raise SystemExit('write succeeded: ' + path)
        open('/tmp/ok', 'w').write('x')
        print('tmp ok')
        """,
    )
    assert result.exit_code == 0, result.stderr
    assert b"tmp ok" in result.stdout


@linux
def test_tmp_is_noexec_and_size_limited(backend: LinuxSandboxBackend) -> None:
    result = py(
        backend,
        """
        import os, shutil
        shutil.copy('/usr/bin/true', '/tmp/t'); os.chmod('/tmp/t', 0o755)
        try:
            os.execv('/tmp/t', ['/tmp/t'])
        except OSError as exc:
            print('noexec', exc.errno)
        try:
            with open('/tmp/big', 'wb') as f:
                f.write(b'0' * (64 * 1024 * 1024))
        except OSError as exc:
            print('full', exc.errno)
        """,
    )
    out = result.stdout.decode()
    assert "noexec 13" in out
    assert "full 28" in out  # ENOSPC


@linux
def test_environment_is_scrubbed(
    backend: LinuxSandboxBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak-me")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid")
    result = py(backend, "import os; print(sorted(os.environ))")
    out = result.stdout.decode()
    assert "AWS_SECRET" not in out and "PROXY" not in out
    assert "leak-me" not in out


@linux
def test_workspace_is_read_only(backend: LinuxSandboxBackend, tmp_path: Path) -> None:
    # tmp_path's parents are mode 0700: the mount must not need to walk them.
    workspace = tmp_path / "ws"
    workspace.mkdir(mode=0o755)
    (workspace / "app.py").write_text("print('app')\n")
    (workspace / "app.py").chmod(0o644)
    result = backend.execute_result(
        (
            "python",
            "-c",
            "import os\n"
            "print(open('/workspace/app.py').read().strip(), os.getcwd())\n"
            "try:\n"
            "    open('/workspace/new.txt', 'w').write('x')\n"
            "except OSError as e:\n"
            "    print('ro', e.errno)\n",
        ),
        policy=SandboxPolicy(),
        workspace_mount=WorkspaceMount.create(workspace),
    )
    assert result.exit_code == 0, result.stderr
    assert b"print('app') /workspace" in result.stdout
    assert b"ro 30" in result.stdout  # EROFS
    assert not (workspace / "new.txt").exists()


# --- network ----------------------------------------------------------------


@linux
def test_no_network(backend: LinuxSandboxBackend) -> None:
    result = py(
        backend,
        """
        import socket
        for family in (socket.AF_INET, socket.AF_INET6):
            try:
                socket.socket(family, socket.SOCK_STREAM)
            except OSError as exc:
                print('denied', exc.errno)
            else:
                raise SystemExit('created an inet socket')
        a, b = socket.socketpair()      # AF_UNIX stays available
        a.send(b'x'); assert b.recv(1) == b'x'
        print('unix ok')
        """,
    )
    assert result.exit_code == 0, result.stderr
    assert b"unix ok" in result.stdout


@linux
def test_no_network_interfaces(backend: LinuxSandboxBackend) -> None:
    result = py(
        backend,
        "import os; print(os.listdir('/proc/net') if os.path.isdir('/proc/net') else [])"
        "; print(open('/proc/net/dev').read())",
    )
    interfaces = [
        line.split(":")[0].strip()
        for line in result.stdout.decode().splitlines()
        if ":" in line and "|" not in line
    ]
    assert interfaces in ([], ["lo"])


# --- syscalls ---------------------------------------------------------------


@linux
@pytest.mark.parametrize(
    ("call", "args"),
    [
        ("mount", 'b"x", b"/tmp", b"tmpfs", 0, None'),
        ("unshare", "0x10000000"),
        ("ptrace", "0, 0, 0, 0"),
        ("chroot", 'b"/tmp"'),
        ("pivot_root", 'b"/tmp", b"/tmp"'),
        ("setns", "-1, 0"),
        ("reboot", "0, 0, 0, 0"),
    ],
)
def test_dangerous_syscalls_are_denied(backend: LinuxSandboxBackend, call: str, args: str) -> None:
    nr = seccomp.X86_64_DENY[call]
    result = py(
        backend,
        f"""
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        ret = libc.syscall({nr}, {args})
        print(ret, ctypes.get_errno())
        """,
    )
    assert result.stdout.decode().split() == ["-1", "1"], result.stderr  # EPERM


@linux
def test_cannot_create_new_namespaces_via_clone(backend: LinuxSandboxBackend) -> None:
    result = py(
        backend,
        """
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        # clone(CLONE_NEWUSER|SIGCHLD) must be refused by the filter.
        ret = libc.syscall(56, 0x10000000 | 17, 0, 0, 0, 0)
        print(ret, ctypes.get_errno())
        """,
    )
    assert result.stdout.decode().split() == ["-1", "1"], result.stderr


@linux
def test_cannot_regain_capabilities_with_setuid(backend: LinuxSandboxBackend) -> None:
    result = py(
        backend,
        """
        import os
        for call in (lambda: os.setuid(0), lambda: os.chown('/tmp', 0, 0)):
            try:
                call()
            except OSError as exc:
                print('denied', exc.errno)
            else:
                raise SystemExit('privileged call succeeded')
        """,
    )
    assert result.exit_code == 0, result.stderr


# --- process isolation -------------------------------------------------------


@linux
def test_pid_namespace_hides_host_processes(backend: LinuxSandboxBackend) -> None:
    result = py(backend, "import os; print(sorted(p for p in os.listdir('/proc') if p.isdigit()))")
    assert result.stdout.decode().strip() == "['1']"


@linux
def test_fork_bomb_is_contained(backend: LinuxSandboxBackend) -> None:
    result = py(
        backend,
        """
        import os, time
        children, refused = 0, 0
        for _ in range(300):
            try:
                pid = os.fork()
            except OSError:
                refused += 1
                continue
            if pid == 0:
                time.sleep(3); os._exit(0)
            children += 1
        print(children, refused)
        """,
        timeout_seconds=15,
    )
    created, refused = (int(x) for x in result.stdout.decode().split())
    assert created < 64 and refused > 0


@linux
def test_memory_limit_kills_the_command(backend: LinuxSandboxBackend) -> None:
    result = py(
        backend,
        "blocks = []\nwhile True: blocks.append(bytearray(8 * 1024 * 1024))",
        max_memory_bytes=64 * 1024 * 1024,
        timeout_seconds=20,
    )
    assert result.exit_code == 137
    assert b"memory limit" in result.stderr


# --- timeout, output cap, tree kill ------------------------------------------


@linux
def test_timeout_kills_the_whole_process_tree(backend: LinuxSandboxBackend, tmp_path: Path) -> None:
    marker = f"replay-tree-marker-{os.getpid()}-{time.time_ns()}"
    code = f"""
import os, sys, time
os.environ['M'] = {marker!r}
for _ in range(3):
    if os.fork() == 0:
        os.setsid()                  # escape the process group
        if os.fork() == 0:           # double fork: orphaned grandchild
            sys.argv[0] = {marker!r}
            time.sleep(120)
        os._exit(0)
time.sleep(120)
"""
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        backend.execute_result(
            ("python", "-c", code, marker), policy=SandboxPolicy(timeout_seconds=2)
        )
    assert time.monotonic() - started < 10
    time.sleep(0.3)
    survivors = subprocess.run(
        ["pgrep", "-f", marker], capture_output=True, text=True, check=False
    ).stdout.split()
    assert survivors == []


@linux
def test_output_limit_is_enforced(backend: LinuxSandboxBackend) -> None:
    with pytest.raises(RuntimeError, match="output"):
        py(
            backend,
            "import sys\nwhile True: sys.stdout.write('X' * 65536)",
            max_output_bytes=1024,
            timeout_seconds=20,
        )


@linux
def test_no_cgroups_or_roots_are_left_behind(backend: LinuxSandboxBackend) -> None:
    before = {p.name for p in Path("/tmp").glob("replay-root-*")}
    py(backend, "print('x')")
    with pytest.raises(TimeoutError):
        py(backend, "import time; time.sleep(30)", timeout_seconds=1)
    after = {p.name for p in Path("/tmp").glob("replay-root-*")}
    assert after == before
    for controller in ("memory", "pids", "cpu"):
        base = resources.CGROUP_ROOT / controller
        if base.is_dir():
            assert not list(base.glob("replay-*"))


@linux
def test_missing_command_reports_127_without_exception(
    backend: LinuxSandboxBackend,
) -> None:
    result = backend.execute_result(("definitely-not-a-command",), policy=SandboxPolicy())
    assert result.exit_code == 127
    assert b"cannot execute" in result.stderr


@linux
def test_exit_codes_pass_through(backend: LinuxSandboxBackend) -> None:
    assert py(backend, "raise SystemExit(7)").exit_code == 7
    assert py(backend, "pass").exit_code == 0


# --- fail closed ---------------------------------------------------------------


def test_unavailable_when_seccomp_is_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seccomp, "supported", lambda: (False, "no filter for this arch"))
    backend = LinuxSandboxBackend()
    availability = backend.check_availability()
    assert not availability.available
    assert "no filter" in availability.reason
    with pytest.raises(RuntimeError, match="no filter"):
        backend.execute_result(("true",), policy=SandboxPolicy())


def test_unavailable_when_cgroups_cannot_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "replay.sandbox.linux.resources.cgroups_supported",
        lambda: (False, "cgroup limits cannot be enforced: read-only"),
    )
    availability = LinuxSandboxBackend().check_availability()
    assert not availability.available
    assert not availability.capabilities.resource_limits


def test_unavailable_off_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("replay.sandbox.linux.namespaces.is_linux", lambda: False)
    assert not LinuxSandboxBackend().check_availability().available


@linux
def test_setup_failure_never_runs_the_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """If a layer fails inside the launcher, the command must not execute."""
    flag = tmp_path / "ran"
    backend = LinuxSandboxBackend()
    assert backend.check_availability().available
    # Point the launcher at a root directory that cannot be mounted on, so a
    # layer fails *inside* the namespaces, after the backend has started it.
    original = subprocess.Popen

    def popen(args: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
        spec = args[-1]
        args = [*args[:-1], spec.replace('"root": "', '"root": "/nonexistent-dir/')]
        return original(args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr("replay.sandbox.linux.subprocess.Popen", popen)
    with pytest.raises(RuntimeError, match="setup failed"):
        backend._run(
            ("python", "-c", f"open({str(flag)!r}, 'w').write('x')"),
            SandboxPolicy(),
            None,
        )
    assert not flag.exists()


# --- building blocks -----------------------------------------------------------


def test_seccomp_table_matches_kernel_header() -> None:
    header = Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h")
    if not header.is_file():
        pytest.skip("kernel syscall header not installed")
    table = {
        name: int(number)
        for name, number in re.findall(r"#define __NR_(\w+)\s+(\d+)", header.read_text())
    }
    wrong = {k: v for k, v in seccomp.X86_64_DENY.items() if table.get(k) != v}
    assert wrong == {}


def test_seccomp_program_is_well_formed() -> None:
    program = seccomp.build_program()
    assert 0 < len(program) < 4096
    for index, (code, jt, jf, _k) in enumerate(program):
        if code & 0x07 == 0x05:  # BPF_JMP
            assert index + 1 + max(jt, jf) < len(program)
    assert program[-1][3] == seccomp.SECCOMP_RET_ALLOW


@linux
def test_cgroup_limits_are_applied_and_read_back() -> None:
    cg = resources.Cgroup.create(resources.CgroupLimits(memory_bytes=32 * 1024 * 1024, max_pids=5))
    try:
        assert cg.pids() == set()
    finally:
        cg.remove()


def test_expect_rejects_a_limit_that_did_not_apply(tmp_path: Path) -> None:
    f = tmp_path / "limit"
    f.write_text("max")
    with pytest.raises(resources.CgroupError):
        resources._expect(f, 1024)
    f.write_text("1024")
    resources._expect(f, 1024)


def test_launcher_requires_go_signal() -> None:
    """The launcher must not set anything up if the backend never says go."""
    r, w = os.pipe()
    sr, sw = os.pipe()
    os.close(w)  # EOF without the go byte
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "replay.sandbox.launcher",
            '{"command":["true"],"root":"/nonexistent",'
            '"extra_read_only":[],"workspace":null,"env":{}}',
        ],
        env={"REPLAY_CTL_FD": str(r), "REPLAY_STATUS_FD": str(sw)},
        pass_fds=(r, sw),
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=15,
        check=False,
    )
    os.close(sw)
    status = os.read(sr, 4096).decode()
    assert proc.returncode == 125
    assert "aborted" in status


def test_cgroup_v2_falls_back_to_the_root_cgroup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Fake cgroup2 tree: the nested cgroup refuses limits, the root accepts."""
    root = tmp_path / "cg"
    nested = root / "user.slice"
    nested.mkdir(parents=True)
    (root / "cgroup.controllers").write_text("memory pids cpu")
    monkeypatch.setattr(resources, "CGROUP_ROOT", root)
    monkeypatch.setattr(resources, "_own_v2_dir", lambda: nested)

    real_mkdir = Path.mkdir

    def fake_mkdir(self: Path, *args: object, **kwargs: object) -> None:
        real_mkdir(self, *args, **kwargs)  # type: ignore[arg-type]
        if self.name.startswith("replay-"):
            files = {
                "memory.max": "max",
                "pids.max": "max",
                "cpu.max": "max 100000",
                "cgroup.procs": "",
            }
            for name, value in files.items():
                (self / name).write_text(value)

    monkeypatch.setattr(Path, "mkdir", fake_mkdir)
    original_write = resources._write

    def write(path: Path, value: str) -> None:
        if "user.slice" in str(path) and path.name in {"memory.max", "pids.max", "cpu.max"}:
            return  # kernel "accepted" but nothing changed: read-back must catch it
        original_write(path, value)

    monkeypatch.setattr(resources, "_write", write)
    cg = resources.Cgroup.create(resources.CgroupLimits(memory_bytes=1 << 26, max_pids=8))
    assert all("user.slice" not in str(p) for p in cg._dirs)
    assert (cg._dirs[0] / "pids.max").read_text() == "8"
