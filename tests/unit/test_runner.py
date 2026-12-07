"""Tests for the approved-test runner."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from replay.exceptions import ReviewError
from replay.review.manifest import (
    MANIFEST_FILENAME,
    add_manifest_entry,
    read_manifest,
)
from replay.runner.ci import (
    detect_ci,
    github_annotations,
    strict_policy,
)
from replay.runner.execution_policy import ExecutionPolicy, build_environment
from replay.runner.exit_codes import ExitCode, exit_code_for
from replay.runner.results import (
    IntegrityIssue,
    IssueKind,
    RunResult,
    RunStatus,
)
from replay.runner.runner import ReplayRunner

APPROVED = Path("tests/replay")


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
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    return root


def runner(project, **policy):
    return ReplayRunner(
        project,
        approved_directory=APPROVED,
        policy=ExecutionPolicy(**policy),
    )


PASSING = "def test_ok():\n    assert True\n"
FAILING = "def test_bad():\n    assert 1 == 2, 'regression is back'\n"


def marker_test(marker: Path) -> str:
    return (
        "from pathlib import Path\n"
        f"def test_marker():\n    Path({str(marker)!r}).write_text('ran')\n"
    )


def test_all_passing(project):
    approve_file(project, "test_replay_a_1.py", PASSING)
    approve_file(project, "test_replay_b_2.py", PASSING)
    result = runner(project).run()

    assert result.status is RunStatus.PASSED
    assert (result.passed, result.failed) == (2, 0)
    assert exit_code_for(result) is ExitCode.SUCCESS


def test_failure_is_reported_with_message(project):
    approve_file(project, "test_replay_a_1.py", PASSING)
    approve_file(project, "test_replay_b_2.py", FAILING)
    result = runner(project).run()

    assert result.status is RunStatus.FAILED
    assert (result.passed, result.failed) == (1, 1)
    bad = next(t for t in result.tests if t.outcome == "failed")
    assert "regression is back" in bad.message
    assert exit_code_for(result) is ExitCode.TESTS_FAILED


def test_modified_file_blocks_everything(project, tmp_path):
    marker = tmp_path / "ran.txt"
    approve_file(project, "test_replay_a_1.py", marker_test(marker))
    tampered = approve_file(project, "test_replay_b_2.py", PASSING)
    tampered.write_text(PASSING + "\nimport os\nos.system('echo hi')\n")

    result = runner(project).run()

    assert result.status is RunStatus.BLOCKED
    assert result.issues[0].kind is IssueKind.MODIFIED
    assert not marker.exists(), "no test may run when integrity fails"
    assert exit_code_for(result) is ExitCode.INTEGRITY


def test_missing_file_warns_but_other_tests_run(project):
    approve_file(project, "test_replay_a_1.py", PASSING)
    gone = approve_file(project, "test_replay_b_2.py", PASSING)
    gone.unlink()

    result = runner(project).run()

    assert result.status is RunStatus.PASSED
    assert [i.kind for i in result.issues] == [IssueKind.MISSING]
    assert exit_code_for(result) is ExitCode.SUCCESS


def test_untracked_file_is_not_run_and_strict_mode_fails(project, tmp_path):
    marker = tmp_path / "ran.txt"
    approve_file(project, "test_replay_a_1.py", PASSING)
    (project / APPROVED / "test_replay_sneaky_9.py").write_text(marker_test(marker))

    result = runner(project).run()

    assert result.status is RunStatus.PASSED
    assert not marker.exists()
    assert [i.kind for i in result.issues] == [IssueKind.UNTRACKED]
    assert exit_code_for(result) is ExitCode.SUCCESS
    assert exit_code_for(result, fail_on_untracked=True) is ExitCode.INTEGRITY


def test_symlinked_approved_file_blocks(project, tmp_path):
    path = approve_file(project, "test_replay_a_1.py", PASSING)
    real = tmp_path / "real.py"
    real.write_text(PASSING)
    path.unlink()
    path.symlink_to(real)

    result = runner(project).run()
    assert result.status is RunStatus.BLOCKED
    assert result.issues[0].kind is IssueKind.UNSAFE_PATH


def test_invalid_manifest_blocks(project):
    approve_file(project, "test_replay_a_1.py", PASSING)
    (project / APPROVED / MANIFEST_FILENAME).write_text("{not json")
    result = runner(project).run()
    assert result.status is RunStatus.BLOCKED
    assert result.issues[0].kind is IssueKind.MANIFEST_INVALID


def test_approved_directory_outside_project_blocks(project, tmp_path):
    result = ReplayRunner(project, approved_directory=tmp_path / "x").run()
    assert result.status is RunStatus.BLOCKED
    assert result.issues[0].kind is IssueKind.UNSAFE_PATH


def test_no_tests(project):
    result = runner(project).run()
    assert result.status is RunStatus.NO_TESTS
    assert exit_code_for(result) is ExitCode.SUCCESS
    assert exit_code_for(result, fail_on_no_tests=True) is ExitCode.NO_TESTS


def test_selecting_tests(project):
    approve_file(project, "test_replay_a_1.py", PASSING)
    approve_file(project, "test_replay_b_2.py", FAILING)

    result = runner(project).run(only=["test_replay_a_1"])
    assert result.status is RunStatus.PASSED and len(result.tests) == 1

    result = runner(project).run(only=["test_replay_a_1.py"])
    assert result.status is RunStatus.PASSED

    result = runner(project).run(only=["test_replay_zzz"])
    assert result.status is RunStatus.ERROR
    assert "Not an approved test" in result.message


def test_timeout_kills_the_process(project, tmp_path):
    marker = tmp_path / "after.txt"
    approve_file(
        project,
        "test_replay_slow_1.py",
        "import time\nfrom pathlib import Path\n"
        "def test_slow():\n    time.sleep(30)\n"
        f"    Path({str(marker)!r}).write_text('survived')\n",
    )
    result = runner(project, timeout_seconds=2).run()

    assert result.status is RunStatus.TIMED_OUT
    assert exit_code_for(result) is ExitCode.TIMEOUT
    assert result.duration_seconds < 15
    assert not marker.exists()


def test_output_is_bounded(project):
    approve_file(
        project,
        "test_replay_loud_1.py",
        "def test_loud():\n    print('x' * 200000)\n    assert False\n",
    )
    result = runner(project, max_output_bytes=2000).run()
    assert result.output_truncated
    assert len(result.stdout) + len(result.stderr) <= 2000


def test_crashing_pytest_is_a_runner_error(project):
    approve_file(project, "test_replay_a_1.py", "def test_x(:\n")  # syntax
    result = runner(project).run()
    assert result.status is RunStatus.ERROR
    assert exit_code_for(result) is ExitCode.RUNNER_ERROR


def test_project_addopts_cannot_change_the_run(project):
    (project / "pytest.ini").write_text("[pytest]\naddopts = --no-such-flag\n")
    approve_file(project, "test_replay_a_1.py", PASSING)
    assert runner(project).run().status is RunStatus.PASSED


def test_project_conftest_fixtures_still_work(project):
    (project / APPROVED).mkdir(parents=True)
    (project / APPROVED / "conftest.py").write_text(
        "import pytest\n@pytest.fixture\ndef client():\n    return 42\n"
    )
    approve_file(
        project,
        "test_replay_a_1.py",
        "def test_x(client):\n    assert client == 42\n",
    )
    assert runner(project).run().status is RunStatus.PASSED


def test_secrets_are_scrubbed_from_test_environment(project, monkeypatch):
    monkeypatch.setenv("MY_SERVICE_TOKEN", "t0ps3cret")
    monkeypatch.setenv("DB_PASSWORD", "pw")
    monkeypatch.setenv("APP_MODE", "test")
    approve_file(
        project,
        "test_replay_a_1.py",
        "import os\n"
        "def test_env():\n"
        "    assert 'MY_SERVICE_TOKEN' not in os.environ\n"
        "    assert 'DB_PASSWORD' in os.environ\n"
        "    assert os.environ['APP_MODE'] == 'test'\n"
        "    assert os.environ['REPLAY_RUN'] == '1'\n",
    )
    result = runner(project, pass_env=("DB_PASSWORD",)).run()
    assert result.status is RunStatus.PASSED, result.stdout


def test_build_environment_rules():
    base = {
        "PATH": "/bin",
        "PYTEST_ADDOPTS": "-x",
        "PYTEST_PLUGINS": "evil",
        "API_KEY": "k",
        "AWS_ACCESS_KEY_ID": "a",
        "HOME": "/h",
    }
    env = build_environment(ExecutionPolicy(), base)
    assert set(env) == {"PATH", "HOME", "PYTHONDONTWRITEBYTECODE", "REPLAY_RUN"}

    env = build_environment(ExecutionPolicy(scrub_secrets=False), base)
    assert "API_KEY" in env and "PYTEST_ADDOPTS" not in env

    with pytest.raises(ValueError):
        ExecutionPolicy(pass_env=("BAD NAME",))
    with pytest.raises(ValueError):
        ExecutionPolicy(timeout_seconds=0)


def test_skipped_tests_are_counted(project):
    approve_file(
        project,
        "test_replay_a_1.py",
        "import pytest\n@pytest.mark.skip(reason='later')\n"
        "def test_s():\n    pass\ndef test_p():\n    pass\n",
    )
    result = runner(project).run()
    assert (result.passed, result.skipped) == (1, 1)
    assert result.status is RunStatus.PASSED


def test_manifest_refuses_changed_hash_and_bad_entries(project):
    approve_file(project, "test_replay_a_1.py", PASSING)
    with pytest.raises(ReviewError):
        add_manifest_entry(
            project,
            APPROVED,
            filename="test_replay_a_1.py",
            sha256="1" * 64,
            candidate_id="c",
            snapshot_id="s",
        )
    with pytest.raises(ReviewError):
        add_manifest_entry(
            project,
            APPROVED,
            filename="../evil.py",
            sha256="1" * 64,
            candidate_id="c",
            snapshot_id="s",
        )
    assert list(read_manifest(project, APPROVED)) == ["test_replay_a_1.py"]


def test_manifest_is_valid_json_and_world_readable(project):
    approve_file(project, "test_replay_a_1.py", PASSING)
    path = project / APPROVED / MANIFEST_FILENAME
    data = json.loads(path.read_text())
    assert data["format"] == "replay.manifest"
    if os.name == "posix":
        assert path.stat().st_mode & 0o044


def test_exit_code_priority():
    blocked = RunResult(RunStatus.BLOCKED)
    assert exit_code_for(blocked) is ExitCode.INTEGRITY
    assert exit_code_for(RunResult(RunStatus.TIMED_OUT)) is ExitCode.TIMEOUT
    assert exit_code_for(RunResult(RunStatus.ERROR)) is ExitCode.RUNNER_ERROR
    # failing tests + untracked file in strict mode: integrity wins
    mixed = RunResult(
        RunStatus.FAILED,
        issues=(IntegrityIssue(IssueKind.UNTRACKED, "f.py", "x"),),
    )
    assert exit_code_for(mixed, fail_on_untracked=True) is ExitCode.INTEGRITY
    assert exit_code_for(mixed) is ExitCode.TESTS_FAILED


def test_ci_detection_and_strict_policy():
    assert detect_ci({"GITHUB_ACTIONS": "true"}).provider == "github"
    assert detect_ci({"CI": "true"}).provider == "generic"
    assert not detect_ci({}).is_ci
    assert strict_policy(ExecutionPolicy()).fail_on_untracked is True


def test_github_annotations_escape_injection():
    result = RunResult(
        RunStatus.BLOCKED,
        issues=(
            IntegrityIssue(IssueKind.MODIFIED, "test_replay_a_1.py", "bad\n::error::fake command"),
        ),
    )
    (line,) = github_annotations(result, "tests/replay")
    assert "\n" not in line
    assert line.startswith("::error file=tests/replay/test_replay_a_1.py")
    assert "%0A" in line


def test_marker_test_really_writes_when_run(project, tmp_path):
    """Guards the 'nothing ran' assertions above against a vacuous pass."""
    marker = tmp_path / "ran.txt"
    approve_file(project, "test_replay_a_1.py", marker_test(marker))
    assert runner(project).run().status is RunStatus.PASSED
    assert marker.read_text() == "ran"
