"""Tests for the generate command and candidate store."""

from __future__ import annotations

import json
import os

import pytest

from replay.capture.recorder import SnapshotRecorder
from replay.cli.main import build_parser, main
from replay.config.models import ReplayConfig, StorageConfig
from replay.exceptions import GenerationError, ReplayError
from replay.generators import GeneratorOptions, PytestGenerator
from replay.generators.store import CandidateStore
from replay.sdk.configure import configure, reset_config
from replay.snapshots.storage import SnapshotStore


@pytest.fixture
def env(tmp_path):
    config = ReplayConfig(storage=StorageConfig(directory=tmp_path / ".replay"))
    configure(config)
    recorder = SnapshotRecorder(SnapshotStore(config.storage))
    snapshot = recorder(
        {
            "capture_version": 1,
            "request_id": "r1",
            "request": {
                "method": "POST",
                "url": "https://example.test/orders?source=api",
                "headers": {"content-type": "application/json"},
                "body": {"item": "book"},
                "body_started": True,
            },
            "response": {"status_code": 500, "headers": {}, "body": None, "started": True},
            "exception": None,
        }
    )
    yield config, snapshot.snapshot_id
    reset_config()


def test_parser_accepts_generate_options():
    args = build_parser().parse_args(["generate", "abc", "--app", "m.x:app", "--force", "--stdout"])
    assert args.command == "generate"
    assert (args.snapshot_id, args.app, args.force, args.stdout) == (
        "abc",
        "m.x:app",
        True,
        True,
    )


def test_generate_saves_candidate_and_metadata(env, capsys):
    config, snapshot_id = env

    assert main(["generate", snapshot_id, "--app", "m.x:app", "--expect-status", "422"]) == 0
    out = capsys.readouterr()
    assert "Candidate ID: cand_" in out.out
    assert "Nothing was added to your test suite" in out.err

    generated = config.storage.directory / "generated"
    files = sorted(p.name for p in generated.iterdir())
    assert len(files) == 2 and files[0].endswith(".json")

    metadata = json.loads((generated / files[0]).read_text())
    assert metadata["status"] == "needs_review"
    assert metadata["complete"] is True
    assert metadata["expected_behavior"] == {
        "status_code": 422,
        "json_keys": [],
    }
    assert [h["state"] for h in metadata["history"]] == [
        "generated",
        "needs_review",
    ]
    assert metadata["snapshot_id"] == snapshot_id
    assert metadata["confidence"]["level"] in {"low", "medium", "high"}
    assert metadata["assumptions"]

    if os.name == "posix":
        assert (generated.stat().st_mode & 0o077) == 0
        assert ((generated / files[1]).stat().st_mode & 0o077) == 0


def test_generate_is_idempotent(env, capsys):
    _, snapshot_id = env
    assert main(["generate", snapshot_id]) == 0
    capsys.readouterr()
    assert main(["generate", snapshot_id]) == 0
    assert "already exists" in capsys.readouterr().out


def test_different_pending_candidate_needs_force(env, capsys):
    config, snapshot_id = env
    assert main(["generate", snapshot_id]) == 0
    capsys.readouterr()

    assert main(["generate", snapshot_id, "--app", "m.x:app"]) == 1
    assert "--force" in capsys.readouterr().err

    assert main(["generate", snapshot_id, "--app", "m.x:app", "--force"]) == 0


def test_reviewed_candidate_is_never_overwritten(env, capsys):
    config, snapshot_id = env
    assert main(["generate", snapshot_id]) == 0
    capsys.readouterr()

    meta_path = next((config.storage.directory / "generated").glob("*.json"))
    meta = json.loads(meta_path.read_text())
    meta["status"] = "approved"
    meta_path.write_text(json.dumps(meta))

    assert main(["generate", snapshot_id, "--app", "m.x:app", "--force"]) == 1
    assert "already been reviewed" in capsys.readouterr().err


def test_stdout_mode_writes_nothing(env, capsys):
    config, snapshot_id = env
    assert main(["generate", snapshot_id, "--stdout"]) == 0
    assert "def test_replay_" in capsys.readouterr().out
    assert not (config.storage.directory / "generated").exists() or not list(
        (config.storage.directory / "generated").iterdir()
    )


def test_unknown_snapshot_and_bad_app(env, capsys):
    _, snapshot_id = env
    assert main(["generate", "missing-id"]) == 1
    assert "not found" in capsys.readouterr().err
    assert main(["generate", snapshot_id, "--app", "bad target"]) == 2


def test_invalid_snapshot_id_is_rejected(env, capsys):
    assert main(["generate", "../../etc/passwd"]) == 1


def test_store_refuses_symlinked_directory(tmp_path):
    base = tmp_path / ".replay"
    base.mkdir()
    target = tmp_path / "elsewhere"
    target.mkdir()
    (base / "generated").symlink_to(target)
    with pytest.raises(ReplayError):
        CandidateStore(StorageConfig(directory=base))


def test_store_refuses_symlinked_source_file(env):
    config, snapshot_id = env
    snapshot = SnapshotStore(config.storage).load(snapshot_id)
    candidate = PytestGenerator().generate(snapshot, GeneratorOptions())
    store = CandidateStore(config.storage)

    victim = config.storage.directory / "victim.txt"
    victim.write_text("keep")
    (store.directory / candidate.filename).symlink_to(victim)

    with pytest.raises(ReplayError):
        store.save(candidate, force=True)
    assert victim.read_text() == "keep"


def test_store_rejects_unsafe_test_name(env):
    config, _ = env
    store = CandidateStore(config.storage)
    with pytest.raises(GenerationError):
        store.load_metadata("../../evil")
