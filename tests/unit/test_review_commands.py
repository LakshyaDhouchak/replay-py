"""Tests for the review, approve and reject commands."""

from __future__ import annotations

import json

import pytest

from replay.capture.recorder import SnapshotRecorder
from replay.cli.main import build_parser, main
from replay.cli.output import prompts
from replay.config.models import ReplayConfig, StorageConfig
from replay.sdk.configure import configure, reset_config
from replay.snapshots.storage import SnapshotStore


def record(recorder, path="/orders", body=None):
    return recorder(
        {
            "capture_version": 1,
            "request_id": "r",
            "request": {
                "method": "POST",
                "url": f"https://example.test{path}",
                "headers": {"content-type": "application/json"},
                "body": body if body is not None else {"kind": "json", "value": {"item": "book"}},
                "body_started": True,
            },
            "response": {"status_code": 500, "headers": {}, "body": None, "started": True},
            "exception": None,
        }
    ).snapshot_id


@pytest.fixture
def env(tmp_path):
    config = ReplayConfig(storage=StorageConfig(directory=tmp_path / ".replay"))
    configure(config)
    project = tmp_path / "project"
    project.mkdir()
    recorder = SnapshotRecorder(SnapshotStore(config.storage))
    snap = record(recorder)
    assert main(["generate", snap, "--app", "m.x:app", "--expect-status", "422"]) == 0
    name = next(p.stem for p in (config.storage.directory / "generated").glob("*.json"))
    yield {"config": config, "project": project, "name": name, "recorder": recorder, "snap": snap}
    reset_config()


def approve_args(env, *extra):
    return [
        "approve",
        env["name"],
        "--project-root",
        str(env["project"]),
        "--reviewer",
        "alice",
        *extra,
    ]


def test_parser_accepts_new_commands():
    p = build_parser()
    assert p.parse_args(["review"]).command == "review"
    assert p.parse_args(["approve", "x", "-y"]).yes is True
    args = p.parse_args(["reject", "x", "--reason", "no"])
    assert (args.command, args.reason) == ("reject", "no")
    with pytest.raises(SystemExit):
        p.parse_args(["reject", "x"])  # reason is required


def test_review_lists_and_shows(env, capsys):
    capsys.readouterr()
    assert main(["review"]) == 0
    out = capsys.readouterr().out
    assert env["name"] in out and "needs_review" in out

    assert main(["review", env["name"]]) == 0
    out = capsys.readouterr().out
    assert "Assumptions to confirm:" in out
    assert "--- test source ---" in out
    assert f"replay approve {env['name']}" in out


def test_review_filters_by_status(env, capsys):
    capsys.readouterr()
    assert main(["review", "--status", "approved"]) == 0
    assert "No candidates found." in capsys.readouterr().out
    assert main(["review", "--all"]) == 0
    assert env["name"] in capsys.readouterr().out


def test_review_flags_modified_candidate(env, capsys):
    path = env["config"].storage.directory / "generated" / f"{env['name']}.py"
    path.write_text(path.read_text() + "\n# edited\n")
    capsys.readouterr()
    assert main(["review", env["name"]]) == 0
    out = capsys.readouterr().out
    assert "modified after generation" in out
    assert "To approve" not in out


def test_review_neutralizes_terminal_escapes(env, capsys):
    meta_path = env["config"].storage.directory / "generated" / f"{env['name']}.json"
    meta = json.loads(meta_path.read_text())
    meta["assumptions"][0]["message"] = "\x1b[31mRED\x1b[0m"
    meta_path.write_text(json.dumps(meta))
    capsys.readouterr()
    assert main(["review", env["name"]]) == 0
    assert "\x1b" not in capsys.readouterr().out


def test_approve_non_interactive_without_yes_refuses(env, capsys):
    capsys.readouterr()
    assert main(approve_args(env)) == 2
    assert "not interactive" in capsys.readouterr().err
    assert not (env["project"] / "tests").exists()


def test_approve_with_yes_adds_test(env, capsys):
    capsys.readouterr()
    assert main(approve_args(env, "--yes")) == 0
    assert "Approved" in capsys.readouterr().out
    assert (env["project"] / "tests" / "replay" / f"{env['name']}.py").is_file()

    assert main(approve_args(env, "--yes")) == 1  # already approved


def test_approve_interactive_yes_and_no(env, monkeypatch, capsys):
    monkeypatch.setattr(prompts, "_is_interactive", lambda: True)

    monkeypatch.setattr(prompts, "_read_line", lambda _: "n")
    assert main(approve_args(env)) == 1
    assert not (env["project"] / "tests").exists()

    monkeypatch.setattr(prompts, "_read_line", lambda _: "")  # default = no
    assert main(approve_args(env)) == 1

    monkeypatch.setattr(prompts, "_read_line", lambda _: "yes")
    assert main(approve_args(env)) == 0
    assert (env["project"] / "tests" / "replay" / f"{env['name']}.py").is_file()


def test_approve_custom_dir_cannot_escape_project(env, capsys):
    capsys.readouterr()
    assert main(approve_args(env, "--yes", "--approved-dir", "../escape")) == 1
    assert "inside the project" in capsys.readouterr().err
    assert not (env["project"].parent / "escape").exists()


def test_low_confidence_needs_explicit_flag(env, capsys):
    snap = record(
        env["recorder"],
        "/low",
        body={"kind": "json", "value": {"a": 1}, "truncated": True},
    )
    assert main(["generate", snap, "--app", "m.x:app", "--expect-status", "422"]) == 0
    name = next(
        p.stem
        for p in (env["config"].storage.directory / "generated").glob("*.json")
        if json.loads(p.read_text())["snapshot_id"] == snap
    )
    capsys.readouterr()

    args = ["approve", name, "--project-root", str(env["project"]), "--yes"]
    assert main(args) == 1
    assert "--accept-low-confidence" in capsys.readouterr().err
    assert main([*args, "--accept-low-confidence"]) == 0


def test_low_confidence_interactive_asks_twice(env, monkeypatch, capsys):
    snap = record(
        env["recorder"],
        "/low",
        body={"kind": "json", "value": {"a": 1}, "truncated": True},
    )
    main(["generate", snap, "--app", "m.x:app", "--expect-status", "422"])
    name = next(
        p.stem
        for p in (env["config"].storage.directory / "generated").glob("*.json")
        if json.loads(p.read_text())["snapshot_id"] == snap
    )
    answers = iter(["y", "n"])
    monkeypatch.setattr(prompts, "_is_interactive", lambda: True)
    monkeypatch.setattr(prompts, "_read_line", lambda _: next(answers))
    assert main(["approve", name, "--project-root", str(env["project"])]) == 1
    assert not (env["project"] / "tests").exists()


def test_duplicate_hint_and_override(env, capsys):
    assert main(approve_args(env, "--yes")) == 0
    snap2 = record(env["recorder"])  # same request again
    main(["generate", snap2, "--app", "m.x:app", "--expect-status", "422"])
    name2 = next(
        p.stem
        for p in (env["config"].storage.directory / "generated").glob("*.json")
        if json.loads(p.read_text())["snapshot_id"] == snap2
    )
    capsys.readouterr()
    args = ["approve", name2, "--project-root", str(env["project"]), "--yes"]
    assert main(args) == 1
    assert "--allow-duplicate" in capsys.readouterr().out
    assert main([*args, "--allow-duplicate"]) == 0


def test_reject_records_reason_and_blocks_approval(env, capsys):
    capsys.readouterr()
    assert main(["reject", env["name"], "--reason", "not a real bug", "--reviewer", "bob"]) == 0
    assert "Rejected" in capsys.readouterr().out
    assert main(approve_args(env, "--yes")) == 1
    assert main(["review", env["name"]]) == 0
    assert "not a real bug" in capsys.readouterr().out
    assert not (env["project"] / "tests").exists()


def test_reject_blank_reason_fails(env, capsys):
    assert main(["reject", env["name"], "--reason", "   "]) == 1


def test_unknown_candidate_fails_cleanly(env, capsys):
    assert main(["approve", "test_replay_nope", "--yes"]) == 1
    assert main(["reject", "../../x", "--reason", "r"]) == 1
    assert main(["review", "bad id"]) == 1


def test_list_command_shows_failure_type(env, capsys):
    capsys.readouterr()
    assert main(["list"]) == 0
    assert "HTTPFailure" in capsys.readouterr().out
