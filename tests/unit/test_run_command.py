"""Tests for the run command."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from replay.cli.main import build_parser, main
from replay.review.manifest import add_manifest_entry

APPROVED = Path("tests/replay")
PASSING = "def test_ok():\n    assert True\n"
FAILING = "def test_bad():\n    assert 1 == 2, 'regression is back'\n"

CI_VARIABLES = (
    "CI",
    "GITHUB_ACTIONS",
    "GITLAB_CI",
    "CIRCLECI",
    "BUILDKITE",
    "TF_BUILD",
    "JENKINS_URL",
)


def approve_file(project: Path, name: str, source: str) -> Path:
    directory = project / APPROVED
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(source)
    add_manifest_entry(
        project,
        APPROVED,
        filename=name,
        sha256=hashlib.sha256(source.encode()).hexdigest(),
        candidate_id="cand_" + "0" * 16,
        snapshot_id="snap",
    )
    return path


@pytest.fixture
def project(tmp_path, monkeypatch):
    for name in CI_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "proj"
    root.mkdir()
    return root


def run(project, *extra):
    return main(["run", "--project-root", str(project), *extra])


def test_parser_accepts_run_options():
    args = build_parser().parse_args(
        [
            "run",
            "test_replay_a",
            "--timeout",
            "5",
            "--no-strict",
            "--pass-env",
            "A",
            "--pass-env",
            "B",
            "--fail-on-no-tests",
        ]
    )
    assert args.command == "run"
    assert args.tests == ["test_replay_a"]
    assert (args.timeout, args.strict, args.pass_env) == (5.0, False, ["A", "B"])
    assert build_parser().parse_args(["run"]).strict is None


def test_passing_run_exits_zero(project, capsys):
    approve_file(project, "test_replay_a_1.py", PASSING)
    assert run(project) == 0
    out = capsys.readouterr().out
    assert "All approved regression tests passed." in out
    assert "1 passed, 0 failed" in out
    assert "Regression suite is green." in out


def test_failing_run_exits_one_and_shows_why(project, capsys):
    approve_file(project, "test_replay_a_1.py", FAILING)
    assert run(project) == 1
    out = capsys.readouterr().out
    assert "Regression tests FAILED." in out
    assert "regression is back" in out
    assert "pytest output" in out


def test_tampered_test_exits_three_and_runs_nothing(project, tmp_path, capsys):
    marker = tmp_path / "ran.txt"
    path = approve_file(
        project,
        "test_replay_a_1.py",
        f"from pathlib import Path\ndef test_m():\n    Path({str(marker)!r}).write_text('x')\n",
    )
    path.write_text(path.read_text() + "\n# edited\n")

    assert run(project) == 3
    out = capsys.readouterr().out
    assert "BLOCKED" in out and "[modified]" in out
    assert not marker.exists()


def test_no_tests_default_and_flag(project, capsys):
    assert run(project) == 0
    assert "No approved regression tests" in capsys.readouterr().out
    assert run(project, "--fail-on-no-tests") == 6


def test_untracked_file_strict_off_then_on(project, capsys):
    approve_file(project, "test_replay_a_1.py", PASSING)
    (project / APPROVED / "test_replay_x_9.py").write_text(PASSING)

    assert run(project) == 0
    assert "[untracked]" in capsys.readouterr().out

    assert run(project, "--strict") == 3
    assert "Strict mode" in capsys.readouterr().err


def test_ci_turns_on_strict_and_github_annotations(project, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    approve_file(project, "test_replay_a_1.py", PASSING)
    (project / APPROVED / "test_replay_x_9.py").write_text(PASSING)

    assert run(project) == 3
    out = capsys.readouterr().out
    assert "::warning file=tests/replay/test_replay_x_9.py" in out

    assert run(project, "--no-strict") == 0  # explicit override wins


def test_ci_flag_forces_strict_without_a_ci_environment(project, capsys):
    approve_file(project, "test_replay_a_1.py", PASSING)
    (project / APPROVED / "test_replay_x_9.py").write_text(PASSING)

    assert run(project) == 0  # not CI, not strict
    assert run(project, "--ci") == 3
    assert "Strict mode" in capsys.readouterr().err
    assert run(project, "--ci", "--no-strict") == 0  # explicit override wins


def test_ci_flag_runs_clean_projects_normally(project):
    approve_file(project, "test_replay_a_1.py", PASSING)

    assert run(project, "--ci") == 0


def test_select_tests_and_unknown_name(project, capsys):
    approve_file(project, "test_replay_a_1.py", PASSING)
    approve_file(project, "test_replay_b_2.py", FAILING)

    assert run(project, "test_replay_a_1") == 0
    capsys.readouterr()
    assert run(project, "test_replay_nope") == 5
    assert "Not an approved test" in capsys.readouterr().out


def test_timeout_flag_and_validation(project, capsys):
    approve_file(
        project,
        "test_replay_slow_1.py",
        "import time\ndef test_s():\n    time.sleep(30)\n",
    )
    assert run(project, "--timeout", "2") == 4
    assert "TIMED OUT" in capsys.readouterr().out

    for bad in ("0", "-5"):
        assert run(project, "--timeout", bad) == 2
    assert "timeout_seconds" in capsys.readouterr().err


def test_env_secret_handling_flags(project, monkeypatch):
    monkeypatch.setenv("SERVICE_TOKEN", "abc")
    approve_file(
        project,
        "test_replay_a_1.py",
        "import os\ndef test_e():\n    assert 'SERVICE_TOKEN' not in os.environ\n",
    )
    assert run(project) == 0
    assert run(project, "--pass-env", "SERVICE_TOKEN") == 1
    assert run(project, "--keep-env-secrets") == 1
    assert run(project, "--pass-env", "bad name") == 2


def test_show_output_flag(project, capsys):
    approve_file(project, "test_replay_a_1.py", PASSING)
    run(project)
    assert "pytest output" not in capsys.readouterr().out
    run(project, "--show-output")
    assert "pytest output" in capsys.readouterr().out


def test_terminal_escapes_in_failure_message_are_neutralized(project, capsys):
    approve_file(
        project,
        "test_replay_a_1.py",
        "def test_x():\n    assert False, '\\x1b[31mRED'\n",
    )
    assert run(project) == 1
    assert "\x1b" not in capsys.readouterr().out


def test_end_to_end_generate_approve_run(tmp_path, monkeypatch, capsys):
    """Full flow without httpx: generate -> approve -> run sees the test."""
    from replay.capture.recorder import SnapshotRecorder
    from replay.config.models import ReplayConfig, StorageConfig
    from replay.sdk.configure import configure, reset_config
    from replay.snapshots.storage import SnapshotStore

    for name in CI_VARIABLES:
        monkeypatch.delenv(name, raising=False)

    config = ReplayConfig(storage=StorageConfig(directory=tmp_path / ".replay"))
    configure(config)
    try:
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

        # A stand-in app/client so the generated test needs no httpx.
        (project / APPROVED).mkdir(parents=True)
        (project / APPROVED / "conftest.py").write_text(
            "import pytest\n"
            "class R:\n    status_code = 200\n"
            "class C:\n    def request(self, *a, **k):\n        return R()\n"
            "@pytest.fixture\ndef client():\n    return C()\n"
        )

        # The stand-in client answers 200, so that is the confirmed behaviour.
        assert main(["generate", snap, "--expect-status", "200"]) == 0
        name = next(p.stem for p in (config.storage.directory / "generated").glob("*.json"))
        assert (
            main(
                [
                    "approve",
                    name,
                    "--project-root",
                    str(project),
                    "--yes",
                    "--accept-low-confidence",
                ]
            )
            == 0
        )
        capsys.readouterr()

        assert run(project) == 0
        out = capsys.readouterr().out
        assert "1 passed" in out
        assert f"{name}: approved -> executed" in out
    finally:
        reset_config()
