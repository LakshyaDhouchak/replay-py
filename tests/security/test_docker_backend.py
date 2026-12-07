"""Security tests for the Docker sandbox backend."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from replay.sandbox.docker_backend import DockerSandboxBackend
from replay.sandbox.policy import SandboxPolicy


@pytest.fixture
def backend() -> DockerSandboxBackend:
    return DockerSandboxBackend()


@pytest.fixture
def docker_available(backend: DockerSandboxBackend) -> bool:
    return backend.check_availability().available


@pytest.mark.docker
def test_backend_reports_availability(backend: DockerSandboxBackend) -> None:
    result = backend.check_availability()

    assert result.available
    assert result.capabilities.network_isolation
    assert result.capabilities.filesystem_isolation
    assert result.capabilities.resource_limits
    assert result.capabilities.process_isolation


def test_rejects_unpinned_image() -> None:
    with pytest.raises(ValueError):
        DockerSandboxBackend(image="python:3.12-slim")


@pytest.mark.docker
def test_executes_python(
    backend: DockerSandboxBackend,
    docker_available: bool,
) -> None:
    if not docker_available:
        pytest.skip("Docker sandbox is unavailable")

    result = backend.execute(
        ("python", "-c", "print('replay-test')"),
        policy=SandboxPolicy(),
    )

    assert result == 0


@pytest.mark.docker
def test_runs_as_non_root(
    backend: DockerSandboxBackend,
    docker_available: bool,
) -> None:
    if not docker_available:
        pytest.skip("Docker sandbox is unavailable")

    result = backend.execute(
        (
            "python",
            "-c",
            "import os; assert os.getuid() == 65532",
        ),
        policy=SandboxPolicy(),
    )

    assert result == 0


@pytest.mark.docker
def test_root_filesystem_is_read_only(
    backend: DockerSandboxBackend,
    docker_available: bool,
) -> None:
    if not docker_available:
        pytest.skip("Docker sandbox is unavailable")

    result = backend.execute(
        (
            "python",
            "-c",
            ("from pathlib import Path; Path('/replay-write-test').write_text('blocked')"),
        ),
        policy=SandboxPolicy(),
    )

    assert result != 0


@pytest.mark.docker
def test_timeout_is_enforced(
    backend: DockerSandboxBackend,
    docker_available: bool,
) -> None:
    if not docker_available:
        pytest.skip("Docker sandbox is unavailable")

    with pytest.raises(TimeoutError):
        backend.execute(
            ("python", "-c", "import time; time.sleep(15)"),
            policy=SandboxPolicy(timeout_seconds=2),
        )


@pytest.mark.docker
def test_output_limit_is_enforced(
    backend: DockerSandboxBackend,
    docker_available: bool,
) -> None:
    if not docker_available:
        pytest.skip("Docker sandbox is unavailable")

    with pytest.raises(RuntimeError, match="output"):
        backend.execute(
            (
                "python",
                "-c",
                "import sys; sys.stdout.write(chr(88) * 100000)",
            ),
            policy=SandboxPolicy(max_output_bytes=1024),
        )


def test_invalid_commands_are_rejected(
    backend: DockerSandboxBackend,
) -> None:
    with pytest.raises(ValueError):
        backend.execute((), policy=SandboxPolicy())

    with pytest.raises(ValueError):
        backend.execute(
            ("python", "-c", "print('bad\x00command')"),
            policy=SandboxPolicy(),
        )


@pytest.mark.docker
def test_network_access_is_blocked(
    backend: DockerSandboxBackend,
    docker_available: bool,
) -> None:
    if not docker_available:
        pytest.skip("Docker sandbox is unavailable")

    probe = (
        "import socket\n"
        "s = socket.socket()\n"
        "s.settimeout(3)\n"
        "try:\n"
        "    s.connect(('1.1.1.1', 443))\n"
        "except OSError:\n"
        "    pass\n"
        "else:\n"
        "    raise SystemExit('Network access unexpectedly available')\n"
        "finally:\n"
        "    s.close()\n"
    )

    result = backend.execute(
        ("python", "-c", probe),
        policy=SandboxPolicy(),
    )

    assert result == 0


def test_cleanup_accepts_successful_removal(
    backend: DockerSandboxBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["docker", "rm"],
            returncode=0,
            stdout="container-id\n",
            stderr="",
        )

    monkeypatch.setattr(
        "replay.sandbox.docker_backend.subprocess.run",
        fake_run,
    )

    backend._remove_container("replay-test")


def test_cleanup_accepts_already_removed_container(
    backend: DockerSandboxBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["docker", "rm"],
            returncode=1,
            stdout="",
            stderr="Error: No such container: replay-test",
        )

    monkeypatch.setattr(
        "replay.sandbox.docker_backend.subprocess.run",
        fake_run,
    )

    backend._remove_container("replay-test")


def test_cleanup_reports_docker_failure(
    backend: DockerSandboxBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["docker", "rm"],
            returncode=1,
            stdout="",
            stderr="permission denied",
        )

    monkeypatch.setattr(
        "replay.sandbox.docker_backend.subprocess.run",
        fake_run,
    )

    with pytest.raises(RuntimeError, match="permission denied"):
        backend._remove_container("replay-test")


def test_cleanup_reports_timeout(
    backend: DockerSandboxBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(
            cmd=["docker", "rm"],
            timeout=10,
        )

    monkeypatch.setattr(
        "replay.sandbox.docker_backend.subprocess.run",
        fake_run,
    )

    with pytest.raises(RuntimeError, match="Timed out"):
        backend._remove_container("replay-test")


def test_original_execution_error_survives_cleanup_failure(
    backend: DockerSandboxBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_to_start(*args: object, **kwargs: object) -> None:
        raise OSError("simulated Docker launch failure")

    monkeypatch.setattr(
        backend,
        "check_availability",
        lambda: SimpleNamespace(available=True, reason=""),
    )
    monkeypatch.setattr(
        "replay.sandbox.docker_backend.subprocess.Popen",
        fail_to_start,
    )
    monkeypatch.setattr(
        backend,
        "_remove_container",
        lambda name: (_ for _ in ()).throw(RuntimeError("simulated cleanup failure")),
    )

    with pytest.raises(OSError, match="simulated Docker launch failure") as exc:
        backend.execute(
            ("python", "-c", "print('test')"),
            policy=SandboxPolicy(),
        )

    notes = getattr(exc.value, "__notes__", [])
    assert any("simulated cleanup failure" in note for note in notes)


@pytest.mark.docker
def test_container_has_no_capabilities_and_no_new_privs(
    backend: DockerSandboxBackend,
) -> None:
    result = backend.execute_result(
        (
            "python",
            "-c",
            (
                "s = open('/proc/self/status').read()\n"
                "f = lambda n: s.split(n + ':')[1].split()[0]\n"
                "print(f('CapEff'), f('CapBnd'), f('NoNewPrivs'))\n"
            ),
        ),
        policy=SandboxPolicy(),
    )

    assert result.stdout.decode().split() == ["0000000000000000"] * 2 + ["1"]


@pytest.mark.docker
def test_container_tmp_is_noexec_and_bounded(backend: DockerSandboxBackend) -> None:
    result = backend.execute_result(
        (
            "python",
            "-c",
            (
                "import os\n"
                "try:\n"
                "    open('/tmp/big', 'wb').write(b'0' * (64 * 1024 * 1024))\n"
                "except OSError as e:\n"
                "    print('full', e.errno)\n"
                "print('noexec' if os.statvfs('/tmp').f_flag & 8 else 'exec')\n"
            ),
        ),
        policy=SandboxPolicy(),
    )

    assert result.stdout.decode().split() == ["full", "28", "noexec"]


@pytest.mark.docker
def test_container_memory_limit_is_enforced(backend: DockerSandboxBackend) -> None:
    result = backend.execute_result(
        (
            "python",
            "-c",
            "b = []\nwhile True: b.append(bytearray(8 * 1024 * 1024))",
        ),
        policy=SandboxPolicy(max_memory_bytes=64 * 1024 * 1024, timeout_seconds=30),
    )

    assert result.exit_code == 137


@pytest.mark.docker
def test_container_does_not_inherit_host_environment(
    backend: DockerSandboxBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak-me")

    result = backend.execute_result(
        ("python", "-c", "import os; print(sorted(os.environ))"),
        policy=SandboxPolicy(),
    )

    assert b"AWS_SECRET" not in result.stdout


@pytest.mark.docker
def test_timeout_leaves_no_container_behind(backend: DockerSandboxBackend) -> None:
    import subprocess as sp

    with pytest.raises(TimeoutError):
        backend.execute(
            ("python", "-c", "import time; time.sleep(30)"),
            policy=SandboxPolicy(timeout_seconds=2),
        )

    leftover = sp.run(
        ["docker", "ps", "-aq", "--filter", "name=replay-"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    assert leftover == []
