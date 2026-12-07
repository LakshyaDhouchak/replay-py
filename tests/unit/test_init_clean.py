"""Tests for `replay init` and `replay clean`."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from replay.cli.main import main
from replay.cli.output import prompts
from replay.config.loader import load_config
from replay.config.models import ReplayConfig, StorageConfig
from replay.review.audit import AuditLog
from replay.sdk.configure import reset_config
from replay.snapshots.models import (
    Snapshot,
    SnapshotFailure,
    SnapshotRequest,
    SnapshotResponse,
)
from replay.snapshots.storage import SnapshotStore


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    for name in list(os.environ):
        if name.startswith("REPLAY_"):
            monkeypatch.delenv(name)
    reset_config()
    yield
    reset_config()


def init(root, *extra):
    return main(["init", "--project-root", str(root), *extra])


# ----------------------------------------------------------------- init


def test_init_creates_everything(tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    assert init(tmp_path) == 0
    out = capsys.readouterr()

    config = load_config(tmp_path / "replay.toml", environ={})
    assert config == ReplayConfig()
    assert (tmp_path / ".replay").is_dir()
    assert ".replay/" in (tmp_path / ".gitignore").read_text().splitlines()
    assert "commit tests/replay/" in out.err
    assert "Next steps" in out.out
    if os.name == "posix":
        assert ((tmp_path / ".replay").stat().st_mode & 0o077) == 0


def test_init_is_idempotent(tmp_path, capsys):
    (tmp_path / ".git").mkdir()
    assert init(tmp_path) == 0
    before = (tmp_path / "replay.toml").read_text()
    gitignore = (tmp_path / ".gitignore").read_text()
    capsys.readouterr()

    assert init(tmp_path) == 0
    assert "already set up" in capsys.readouterr().out
    assert (tmp_path / "replay.toml").read_text() == before
    assert (tmp_path / ".gitignore").read_text() == gitignore


def test_init_refuses_different_existing_config_without_force(tmp_path, capsys):
    (tmp_path / "replay.toml").write_text("[storage]\nretention_days = 7\n")
    assert init(tmp_path) == 1
    assert "--force" in capsys.readouterr().err
    assert "retention_days = 7" in (tmp_path / "replay.toml").read_text()

    assert init(tmp_path, "--force") == 0
    assert load_config(tmp_path / "replay.toml", environ={}).storage.retention_days == 30


def test_init_custom_storage_dir(tmp_path):
    assert init(tmp_path, "--storage-dir", "data/replay-store") == 0
    config = load_config(tmp_path / "replay.toml", environ={})
    assert config.storage.directory == Path("data/replay-store")
    assert (tmp_path / "data" / "replay-store").is_dir()


@pytest.mark.parametrize("bad", ["/abs/path", "../outside", "a/../../b", ".", ""])
def test_init_rejects_unsafe_storage_dir(tmp_path, bad, capsys):
    assert init(tmp_path, "--storage-dir", bad) == 2
    assert not (tmp_path / "replay.toml").exists()


def test_init_refuses_symlinks(tmp_path, capsys):
    real = tmp_path / "real.toml"
    real.write_text("keep")
    (tmp_path / "replay.toml").symlink_to(real)
    assert init(tmp_path, "--force") == 1
    assert real.read_text() == "keep"

    other = tmp_path / "p2"
    other.mkdir()
    target = tmp_path / "elsewhere"
    target.mkdir()
    (other / ".replay").symlink_to(target)
    assert init(other) == 1
    assert list(target.iterdir()) == []


def test_init_gitignore_handling(tmp_path, capsys):
    # existing file without trailing newline: appended safely, no duplicates
    (tmp_path / ".gitignore").write_text("node_modules")
    assert init(tmp_path) == 0
    assert (tmp_path / ".gitignore").read_text().splitlines()[0] == "node_modules"
    assert init(tmp_path) == 0
    assert (tmp_path / ".gitignore").read_text().count(".replay/") == 1

    # already ignored under another accepted spelling
    other = tmp_path / "p2"
    other.mkdir()
    (other / ".gitignore").write_text("/.replay\n")
    assert init(other) == 0
    assert (other / ".gitignore").read_text() == "/.replay\n"

    # not a git project: nothing created
    plain = tmp_path / "plain"
    plain.mkdir()
    assert init(plain) == 0
    assert not (plain / ".gitignore").exists()
    assert "not a git project" in capsys.readouterr().out


def test_init_skips_symlinked_gitignore(tmp_path):
    real = tmp_path / "real_ignore"
    real.write_text("x\n")
    (tmp_path / ".gitignore").symlink_to(real)
    assert init(tmp_path) == 0
    assert real.read_text() == "x\n"


# ---------------------------------------------------------------- clean


def make_store(tmp_path):
    config = ReplayConfig(storage=StorageConfig(directory=tmp_path / ".replay"))
    return config, SnapshotStore(config.storage)


def snap(snapshot_id, days_old):
    when = datetime.now(UTC) - timedelta(days=days_old)
    return Snapshot(
        snapshot_id=snapshot_id,
        captured_at=when.isoformat(),
        request=SnapshotRequest(method="GET", url="https://x.test/a"),
        response=SnapshotResponse(status_code=500),
        failure=SnapshotFailure(type="RuntimeError", message="boom"),
    )


@pytest.fixture
def cleanenv(tmp_path, monkeypatch):
    config, store = make_store(tmp_path)
    store.save(snap("old-1", 90))
    store.save(snap("old-2", 45))
    store.save(snap("fresh", 1))
    from replay.sdk.configure import configure

    configure(config)
    return config, store


def test_clean_defaults_to_dry_run(cleanenv, capsys):
    _, store = cleanenv
    assert main(["clean"]) == 0
    out = capsys.readouterr().out
    assert "2 snapshot(s) older than 30 day(s)" in out
    assert "old-1" in out and "old-2" in out and "fresh" not in out
    assert "Dry run" in out
    assert sorted(store.list_ids()) == ["fresh", "old-1", "old-2"]


def test_clean_delete_requires_confirmation(cleanenv, capsys):
    _, store = cleanenv
    assert main(["clean", "--delete"]) == 2  # not interactive, no --yes
    assert "not interactive" in capsys.readouterr().err
    assert len(store.list_ids()) == 3


def test_clean_delete_with_yes_removes_only_expired_and_audits(cleanenv, capsys):
    config, store = cleanenv
    assert main(["clean", "--delete", "--yes"]) == 0
    assert store.list_ids() == ["fresh"]

    (event,) = AuditLog(config.storage).entries()
    assert event["event"] == "snapshots_deleted"
    assert event["count"] == 2
    assert sorted(event["snapshot_ids"]) == ["old-1", "old-2"]
    assert AuditLog(config.storage).verify() is None


def test_clean_interactive_decline_and_accept(cleanenv, monkeypatch, capsys):
    _, store = cleanenv
    monkeypatch.setattr(prompts, "_is_interactive", lambda: True)

    monkeypatch.setattr(prompts, "_read_line", lambda _: "n")
    assert main(["clean", "--delete"]) == 1
    assert len(store.list_ids()) == 3

    monkeypatch.setattr(prompts, "_read_line", lambda _: "y")
    assert main(["clean", "--delete"]) == 0
    assert store.list_ids() == ["fresh"]


def test_clean_older_than_override_and_validation(cleanenv, capsys):
    _, store = cleanenv
    assert main(["clean", "--older-than-days", "60"]) == 0
    out = capsys.readouterr().out
    assert "1 snapshot(s) older than 60 day(s)" in out and "old-1" in out

    assert main(["clean", "--older-than-days", "-1"]) == 2
    assert main(["clean", "--older-than-days", "1000"]) == 0
    assert "Nothing to clean" in capsys.readouterr().out


def test_clean_uses_retention_from_replay_toml(tmp_path, monkeypatch, capsys):
    store_dir = tmp_path / "s"
    SnapshotStore(StorageConfig(directory=store_dir)).save(snap("mid", 10))
    (tmp_path / "replay.toml").write_text(
        f'[storage]\ndirectory = "{store_dir}"\nretention_days = 5\n'
    )
    monkeypatch.chdir(tmp_path)
    assert main(["clean"]) == 0
    assert "older than 5 day(s)" in capsys.readouterr().out


def test_clean_never_deletes_corrupt_snapshots(cleanenv, capsys):
    config, store = cleanenv
    path = store.path_for("old-1")
    data = json.loads(path.read_text())
    data["failure"]["message"] = "tampered"
    path.write_text(json.dumps(data))

    assert main(["clean", "--delete", "--yes"]) == 0
    assert "old-1" in store.list_ids()
    assert "old-2" not in store.list_ids()
