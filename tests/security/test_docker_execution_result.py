"""Docker backend structured-result tests."""

from pathlib import Path

import pytest

from replay.sandbox.docker_backend import DockerSandboxBackend
from replay.sandbox.mounts import WorkspaceMount
from replay.sandbox.policy import SandboxPolicy

pytestmark = pytest.mark.docker


def test_execute_result_captures_stdout() -> None:
    backend = DockerSandboxBackend()

    result = backend.execute_result(
        ("python", "-c", "print('replay-output')"),
        policy=SandboxPolicy(),
    )

    assert result.exit_code == 0
    assert b"replay-output" in result.stdout
    assert result.duration_seconds >= 0


def test_execute_result_captures_stderr() -> None:
    backend = DockerSandboxBackend()

    result = backend.execute_result(
        (
            "python",
            "-c",
            "import sys; print('replay-error', file=sys.stderr)",
        ),
        policy=SandboxPolicy(),
    )

    assert result.exit_code == 0
    assert b"replay-error" in result.stderr


def test_workspace_mount_is_read_only(tmp_path: Path) -> None:
    # The container runs as uid 65532, so the workspace must be readable by
    # "others" (pytest's tmp_path itself is 0700).
    workspace = (tmp_path / "workspace").resolve()
    workspace.mkdir(mode=0o755)
    workspace.chmod(0o755)
    example_file = workspace / "example.txt"
    example_file.write_text(
        "workspace-content",
        encoding="utf-8",
    )
    example_file.chmod(0o644)

    mount = WorkspaceMount.create(workspace)
    backend = DockerSandboxBackend()

    result = backend.execute_result(
        (
            "python",
            "-c",
            (
                "from pathlib import Path\n"
                "p = Path('/workspace/example.txt')\n"
                "print(p.read_text())\n"
                "try:\n"
                "    p.write_text('modified')\n"
                "except OSError:\n"
                "    print('read-only enforced')\n"
                "else:\n"
                "    raise AssertionError('Workspace write succeeded')\n"
            ),
        ),
        policy=SandboxPolicy(),
        workspace_mount=mount,
    )

    assert result.exit_code == 0
    assert b"workspace-content" in result.stdout
    assert b"read-only enforced" in result.stdout
    assert example_file.read_text(encoding="utf-8") == "workspace-content"


def test_unreadable_workspace_fails_closed_inside_the_container(tmp_path: Path) -> None:
    """A 0700 workspace is not silently readable by the unprivileged user."""
    workspace = (tmp_path / "private").resolve()
    workspace.mkdir(mode=0o700)
    workspace.chmod(0o700)
    (workspace / "secret.txt").write_text("secret", encoding="utf-8")

    result = DockerSandboxBackend().execute_result(
        ("python", "-c", "print(open('/workspace/secret.txt').read())"),
        policy=SandboxPolicy(),
        workspace_mount=WorkspaceMount.create(workspace),
    )

    assert result.exit_code != 0
    assert b"secret" not in result.stdout
    assert b"Permission" in result.stderr
