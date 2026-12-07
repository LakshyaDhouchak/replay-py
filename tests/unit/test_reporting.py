"""Tests for reports, `replay report`, `run --json-report`, and
`reproduce --execute`."""

from __future__ import annotations

import hashlib
import json
from argparse import Namespace
from pathlib import Path

import pytest

from replay.capture.recorder import SnapshotRecorder
from replay.cli.commands.reproduce import execute as reproduce_execute
from replay.cli.main import build_parser, main
from replay.config.models import ReplayConfig, StorageConfig
from replay.exceptions import StorageError
from replay.replay_engine.diagnostics import ReplayDiagnostic
from replay.reporting.json_report import (
    report_to_dict,
    report_to_json,
    write_json_report,
)
from replay.reporting.models import ProjectSummary, ReproductionReport
from replay.reporting.terminal import render_reproduction, render_summary
from replay.review.manifest import add_manifest_entry
from replay.sandbox.backend import (
    BackendAvailability,
    BackendCapabilities,
    BackendStatus,
    SandboxExecutionResult,
)
from replay.sandbox.docker_backend import DockerSandboxBackend
from replay.sdk.configure import configure, reset_config
from replay.snapshots.storage import SnapshotStore

APPROVED = Path("tests/replay")
CI_VARIABLES = (
    "CI",
    "GITHUB_ACTIONS",
    "GITLAB_CI",
    "CIRCLECI",
    "BUILDKITE",
    "TF_BUILD",
    "JENKINS_URL",
)


class FakeDocker(DockerSandboxBackend):
    """Docker backend double: no Docker needed."""

    def __init__(self, exit_code=0, stdout=b"hello\n", available=True):
        super().__init__()
        self.exit_code, self.stdout, self.available = exit_code, stdout, available
        self.calls = []

    def check_availability(self):
        ok = self.available
        return BackendAvailability(
            status=BackendStatus.AVAILABLE if ok else BackendStatus.UNAVAILABLE,
            reason="fake" if ok else "Docker is not running",
            capabilities=BackendCapabilities(ok, ok, ok, ok),
        )

    def execute_result(self, command, *, policy, workspace_mount=None):
        self.calls.append((command, policy, workspace_mount))
        return SandboxExecutionResult(
            exit_code=self.exit_code,
            stdout=self.stdout,
            stderr=b"\x1b[31merr",
            duration_seconds=0.5,
        )


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in CI_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    config = ReplayConfig(storage=StorageConfig(directory=tmp_path / ".replay"))
    configure(config)
    project = tmp_path / "proj"
    project.mkdir()
    snap = SnapshotRecorder(SnapshotStore(config.storage))(
        {
            "capture_version": 1,
            "request_id": "r",
            "request": {
                "method": "GET",
                "url": "https://x.test/ping",
                "headers": {},
                "body": {"kind": "empty"},
                "body_started": False,
            },
            "response": {"status_code": 500, "headers": {}, "body": None, "started": True},
            "exception": None,
        }
    ).snapshot_id
    yield {"config": config, "project": project, "snap": snap, "tmp": tmp_path}
    reset_config()


def approve_file(project, name, source):
    d = project / APPROVED
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(source)
    add_manifest_entry(
        project,
        APPROVED,
        filename=name,
        sha256=hashlib.sha256(source.encode()).hexdigest(),
        candidate_id="cand_" + "0" * 16,
        snapshot_id="s",
    )


# ---------- replay report ------------------------------------------------


def test_report_on_empty_project(env, capsys):
    assert main(["report", "--project-root", str(env["project"])]) == 0
    out = capsys.readouterr().out
    assert "Snapshots captured:   1" in out
    assert ("0 incomplete, 0 need review, 0 approved, 0 executed, 0 failed, 0 rejected") in out
    assert "Audit log:            intact, 0 entries" in out


def test_report_reflects_generate_approve_reject(env, capsys):
    assert main(["generate", env["snap"], "--expect-status", "422"]) == 0
    root = ["--project-root", str(env["project"])]
    name = next(p.stem for p in (env["config"].storage.directory / "generated").glob("*.json"))
    capsys.readouterr()

    assert main(["report", *root]) == 0
    assert "1 need review" in capsys.readouterr().out

    assert (
        main(["approve", name, "--yes", "--accept-low-confidence", "--reviewer", "alice", *root])
        == 0
    )
    capsys.readouterr()
    assert main(["report", *root]) == 0
    out = capsys.readouterr().out
    assert "1 approved" in out and "1 verified" in out
    assert "approved  " in out and "by alice" in out


def test_report_json_format_and_output_file(env, capsys):
    out_file = env["tmp"] / "out" / "summary.json"
    assert (
        main(
            [
                "report",
                "--format",
                "json",
                "--output",
                str(out_file),
                "--project-root",
                str(env["project"]),
            ]
        )
        == 0
    )
    data = json.loads(out_file.read_text())
    assert data["format"] == "replay.report"
    assert data["kind"] == "project_summary"
    assert data["snapshots"] == 1
    assert data["audit"]["intact"] is True


def test_report_json_stdout_is_pure_json(env, capsys):
    assert main(["report", "--format", "json", "--project-root", str(env["project"])]) == 0
    assert json.loads(capsys.readouterr().out)["kind"] == "project_summary"


def test_report_fails_when_audit_log_is_tampered(env, capsys):
    assert main(["generate", env["snap"], "--expect-status", "422"]) == 0
    root = ["--project-root", str(env["project"])]
    name = next(p.stem for p in (env["config"].storage.directory / "generated").glob("*.json"))
    main(["approve", name, "--yes", "--accept-low-confidence", *root])
    main(["reject", "test_replay_nonexistent", "--reason", "x"])  # no-op fail

    log = env["config"].storage.directory / "logs" / "audit.jsonl"
    entry = json.loads(log.read_text().splitlines()[0])
    entry["reviewer"] = "mallory"
    log.write_text(json.dumps(entry, sort_keys=True) + "\n" + json.dumps({"x": 1}) + "\n")
    capsys.readouterr()

    assert main(["report", *root]) == 1
    assert "FAILED VERIFICATION" in capsys.readouterr().out


def test_report_flags_modified_approved_test(env, capsys):
    approve_file(env["project"], "test_replay_a_1.py", "def test_a(): pass\n")
    (env["project"] / APPROVED / "test_replay_a_1.py").write_text("# changed\n")
    assert main(["report", "--project-root", str(env["project"])]) == 0
    out = capsys.readouterr().out
    assert "[modified] test_replay_a_1.py" in out
    assert "0 verified" in out


# ---------- run --json-report --------------------------------------------


def test_run_json_report_contents(env, capsys):
    approve_file(env["project"], "test_replay_a_1.py", "def test_ok():\n    assert True\n")
    approve_file(
        env["project"],
        "test_replay_b_2.py",
        "def test_bad():\n    print('SECRET-OUTPUT')\n    assert False, 'broke'\n",
    )
    path = env["tmp"] / "report.json"
    code = main(["run", "--project-root", str(env["project"]), "--json-report", str(path)])
    assert code == 1

    text = path.read_text()
    data = json.loads(text)
    assert data["kind"] == "test_run"
    assert data["status"] == "failed" and data["exit_code"] == 1
    assert data["counts"] == {"passed": 1, "failed": 1, "skipped": 0}
    assert {t["outcome"] for t in data["tests"]} == {"passed", "failed"}
    assert "SECRET-OUTPUT" not in text, "raw test output must not be exported"


def test_run_json_report_records_integrity_failure(env):
    approve_file(env["project"], "test_replay_a_1.py", "def test_a(): pass\n")
    (env["project"] / APPROVED / "test_replay_a_1.py").write_text("x = 1\n")
    path = env["tmp"] / "report.json"
    assert main(["run", "--project-root", str(env["project"]), "--json-report", str(path)]) == 3
    data = json.loads(path.read_text())
    assert data["status"] == "blocked" and data["exit_code"] == 3
    assert data["issues"][0]["kind"] == "modified"


def test_json_report_writer_refuses_symlink_and_directory(tmp_path):
    summary = ProjectSummary(generated_at="t", snapshots=0)
    target = tmp_path / "real.json"
    target.write_text("keep")
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(StorageError):
        write_json_report(link, summary)
    assert target.read_text() == "keep"
    with pytest.raises(StorageError):
        write_json_report(tmp_path, summary)


def test_report_to_dict_rejects_unknown_type():
    with pytest.raises(TypeError):
        report_to_dict(object())


# ---------- reproduce --execute -------------------------------------------


def reproduce(env, *, backend, **overrides):
    args = dict(
        snapshot_id=env["snap"],
        execute=True,
        workspace=env["project"],
        sandbox_command=["--", "python", "-c", "print(1)"],
    )
    args.update(overrides)
    return reproduce_execute(Namespace(**args), config=env["config"], backend=backend)


def test_execute_runs_command_in_sandbox_and_reports(env, capsys):
    backend = FakeDocker(exit_code=0, stdout=b"hello\n")
    assert reproduce(env, backend=backend) == 0
    out = capsys.readouterr().out
    assert "finished successfully" in out
    assert "python -c print(1)" in out and "hello" in out
    assert "\x1b" not in out

    ((command, policy, mount),) = backend.calls
    assert command == ("python", "-c", "print(1)")  # a leading -- is dropped
    assert policy.allow_network is False
    assert mount.read_only is True


def test_execute_nonzero_exit_is_failure(env, capsys):
    assert reproduce(env, backend=FakeDocker(exit_code=3)) == 1
    assert "FAILED" in capsys.readouterr().out


def test_execute_blocked_when_docker_unavailable(env, capsys):
    backend = FakeDocker(available=False)
    assert reproduce(env, backend=backend) == 1
    out = capsys.readouterr().out
    assert "BLOCKED" in out and "SANDBOX_UNAVAILABLE" in out
    assert backend.calls == []


def test_execute_requires_workspace_and_command(env, capsys):
    backend = FakeDocker()
    assert reproduce(env, backend=backend, workspace=None) == 2
    assert reproduce(env, backend=backend, sandbox_command=None) == 2
    assert backend.calls == []


def test_workspace_or_command_without_execute_is_refused(env, capsys):
    backend = FakeDocker()
    assert reproduce(env, backend=backend, execute=False) == 2
    assert "Nothing was executed" in capsys.readouterr().err
    assert backend.calls == []


def test_execute_refuses_bad_workspace(env, capsys):
    backend = FakeDocker()
    assert reproduce(env, backend=backend, workspace=env["tmp"] / "does-not-exist") == 2
    assert backend.calls == []


def test_execute_unknown_snapshot_never_reaches_sandbox(env):
    backend = FakeDocker()
    assert reproduce(env, backend=backend, snapshot_id="nope") == 1
    assert backend.calls == []


def test_reproduce_without_execute_still_preflight_only(env, capsys):
    assert main(["reproduce", env["snap"]]) == 0
    out = capsys.readouterr().out
    assert "No application code was executed" in out
    assert "--execute" in out


def test_parser_accepts_report_and_run_report_flags():
    p = build_parser()
    assert p.parse_args(["report", "--format", "json"]).format == "json"
    assert p.parse_args(["run", "--json-report", "r.json"]).json_report == "r.json"
    args = p.parse_args(
        ["reproduce", "s", "--execute", "--workspace", ".", "--command", "python", "-c", "print(1)"]
    )
    assert args.sandbox_command == ["python", "-c", "print(1)"]


# ---------- rendering -------------------------------------------------------


def test_render_reproduction_neutralizes_control_characters():
    report = ReproductionReport(
        generated_at="t",
        snapshot_id="s\x1b[0m",
        status="failed",
        command=("echo", "\x1b[31mx"),
        exit_code=1,
        duration_seconds=0.1,
        diagnostics=(ReplayDiagnostic("X", "bad\x1b[1m"),),
        stdout="out\x1b[2J",
        stderr="",
    )
    assert "\x1b" not in render_reproduction(report)


def test_render_summary_neutralizes_control_characters():
    summary = ProjectSummary(
        generated_at="t",
        snapshots=1,
        audit_intact=False,
        audit_problem="bad\x1b[31m",
        recent_events=(
            {"event": "candidate_approved", "test_name": "t\x1b[0m", "time": "2026-12-05T00:00:00"},
        ),
    )
    text = render_summary(summary)
    assert "\x1b" not in text and "FAILED VERIFICATION" in text


def test_json_report_contains_no_raw_output():
    report = ReproductionReport(
        generated_at="t",
        snapshot_id="s",
        status="failed",
        command=("x",),
        exit_code=1,
        duration_seconds=0.1,
        stdout="TOPSECRET",
        stderr="TOPSECRET",
    )
    assert "TOPSECRET" not in report_to_json(report)
