"""`replay reproduce` against a snapshot captured by the real pipeline."""

from __future__ import annotations

import pytest

import asgi_helpers as h
from replay.cli.main import main
from replay.sdk.configure import configure, reset_config


@pytest.fixture
def world(tmp_path):
    config = h.make_config(tmp_path)
    configure(config)
    project = tmp_path / "project"
    h.write_project(project)
    snapshot_id = h.capture_failure(project, config)
    yield {"config": config, "id": snapshot_id, "tmp": tmp_path, "project": project}
    reset_config()


def test_preflight_reports_the_failure_and_runs_nothing(world, capsys):
    assert main(["reproduce", world["id"]]) == 0
    out = capsys.readouterr().out

    assert "integrity and schema validation passed" in out
    assert "POST" in out and "/orders" in out
    assert "Response status: 500" in out
    assert "No application code was executed" in out
    for secret in h.ALL_SECRETS:
        assert secret not in out


def test_unknown_snapshot_is_an_error(world, capsys):
    assert main(["reproduce", "snap_does_not_exist"]) == 1
    assert "not found" in capsys.readouterr().err.lower()


def test_tampered_snapshot_is_refused(world):
    path = world["config"].storage.directory / "snapshots" / f"{world['id']}.json"
    path.write_text(path.read_text().replace("ZeroDivisionError", "Harmless"))

    assert main(["reproduce", world["id"]]) == 1


def test_execution_flags_without_execute_are_refused(world, capsys):
    code = main(["reproduce", world["id"], "--workspace", str(world["project"])])

    assert code == 2
    assert "only apply together with --execute" in capsys.readouterr().err


def test_execute_requires_workspace_and_command(world, capsys):
    assert main(["reproduce", world["id"], "--execute"]) == 2
    assert "needs both" in capsys.readouterr().err


def test_execute_with_unsupported_backend_does_not_run(world, tmp_path):
    from argparse import Namespace

    from replay.cli.commands import reproduce
    from replay.sandbox.backend import UnavailableSandboxBackend

    marker = tmp_path / "ran.txt"
    args = Namespace(
        snapshot_id=world["id"],
        execute=True,
        workspace=str(world["project"]),
        sandbox_command=["python", "-c", f"open({str(marker)!r}, 'w')"],
    )

    code = reproduce.execute(args, config=world["config"], backend=UnavailableSandboxBackend())

    assert code != 0
    assert not marker.exists()


@pytest.mark.linux_sandbox
def test_execute_in_native_linux_sandbox_end_to_end(world, capsys):
    code = main(
        [
            "reproduce",
            world["id"],
            "--execute",
            "--sandbox",
            "linux",
            "--workspace",
            str(world["project"]),
            "--command",
            "python",
            "-c",
            "import os; print('sandboxed as', os.getuid(), 'pid', os.getpid())",
        ]
    )
    out = capsys.readouterr().out

    assert code == 0, out
    assert "linux sandbox" in out
    assert "sandboxed as 65532 pid 1" in out


@pytest.mark.linux_sandbox
def test_native_sandbox_cannot_modify_the_workspace(world, capsys):
    target = world["project"] / "pwned.txt"
    code = main(
        [
            "reproduce",
            world["id"],
            "--execute",
            "--sandbox",
            "linux",
            "--workspace",
            str(world["project"]),
            "--command",
            "python",
            "-c",
            "open('/workspace/pwned.txt', 'w').write('x')",
        ]
    )

    assert code == 1
    assert not target.exists()


def test_unavailable_native_sandbox_fails_closed(world, monkeypatch, tmp_path, capsys):
    marker = tmp_path / "ran"
    monkeypatch.setattr(
        "replay.sandbox.linux.seccomp.supported", lambda: (False, "no filter for this arch")
    )

    code = main(
        [
            "reproduce",
            world["id"],
            "--execute",
            "--sandbox",
            "linux",
            "--workspace",
            str(world["project"]),
            "--command",
            "python",
            "-c",
            f"open({str(marker)!r}, 'w').write('x')",
        ]
    )

    assert code != 0
    assert not marker.exists()
    assert "no filter for this arch" in capsys.readouterr().out


def test_unknown_sandbox_backend_is_a_usage_error(world):
    with pytest.raises(SystemExit) as exc:
        main(["reproduce", world["id"], "--execute", "--sandbox", "firejail"])
    assert exc.value.code == 2
