"""Tests for CLI configuration discovery and loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from replay.cli.main import main
from replay.config.discovery import find_config_file, resolve_cli_config
from replay.config.loader import load_config
from replay.config.models import ReplayConfig, StorageConfig
from replay.config.template import render_config_toml
from replay.exceptions import ConfigurationError
from replay.sdk.configure import (
    configure,
    get_config,
    is_configured,
    reset_config,
    use_config,
)
from replay.snapshots.models import (
    Snapshot,
    SnapshotFailure,
    SnapshotRequest,
    SnapshotResponse,
)
from replay.snapshots.storage import SnapshotStore


def make_snapshot(snapshot_id, captured_at="2026-12-05T10:00:00+00:00"):
    return Snapshot(
        snapshot_id=snapshot_id,
        captured_at=captured_at,
        request=SnapshotRequest(method="GET", url="https://x.test/a"),
        response=SnapshotResponse(status_code=500),
        failure=SnapshotFailure(type="RuntimeError", message="boom"),
    )


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    for name in list(__import__("os").environ):
        if name.startswith("REPLAY_"):
            monkeypatch.delenv(name)
    reset_config()
    yield
    reset_config()


def toml_for(directory: Path) -> str:
    return render_config_toml(ReplayConfig(storage=StorageConfig(directory=directory)))


def test_template_round_trips_defaults_and_custom(tmp_path):
    path = tmp_path / "replay.toml"
    path.write_text(render_config_toml(ReplayConfig()))
    assert load_config(path, environ={}) == ReplayConfig()

    custom = ReplayConfig(storage=StorageConfig(directory=Path("data/rp")))
    path.write_text(render_config_toml(custom))
    assert load_config(path, environ={}).storage.directory == Path("data/rp")


def test_replay_toml_in_cwd_is_used(tmp_path, monkeypatch, capsys):
    store_dir = tmp_path / "custom-store"
    (tmp_path / "replay.toml").write_text(toml_for(store_dir))
    SnapshotStore(StorageConfig(directory=store_dir)).save(make_snapshot("in-custom"))
    monkeypatch.chdir(tmp_path)

    assert main(["list"]) == 0
    assert "in-custom" in capsys.readouterr().out
    assert not is_configured(), "global config must be restored afterwards"


def test_without_toml_defaults_are_used(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["list"]) == 0
    assert (tmp_path / ".replay").is_dir()


def test_explicit_config_beats_cwd_file_and_configure(tmp_path, monkeypatch, capsys):
    cwd_store, explicit_store = tmp_path / "a", tmp_path / "b"
    (tmp_path / "replay.toml").write_text(toml_for(cwd_store))
    explicit = tmp_path / "other.toml"
    explicit.write_text(toml_for(explicit_store))
    SnapshotStore(StorageConfig(directory=explicit_store)).save(make_snapshot("in-b"))
    configure(ReplayConfig(storage=StorageConfig(directory=tmp_path / "c")))
    monkeypatch.chdir(tmp_path)

    assert main(["--config", str(explicit), "list"]) == 0
    assert "in-b" in capsys.readouterr().out


def test_preconfigured_sdk_config_is_respected(tmp_path, monkeypatch, capsys):
    (tmp_path / "replay.toml").write_text(toml_for(tmp_path / "from-file"))
    sdk_store = tmp_path / "from-sdk"
    SnapshotStore(StorageConfig(directory=sdk_store)).save(make_snapshot("in-sdk"))
    configure(ReplayConfig(storage=StorageConfig(directory=sdk_store)))
    monkeypatch.chdir(tmp_path)

    assert main(["list"]) == 0
    assert "in-sdk" in capsys.readouterr().out


def test_environment_overrides_file(tmp_path, monkeypatch):
    (tmp_path / "replay.toml").write_text(toml_for(tmp_path / "file-dir"))
    monkeypatch.setenv("REPLAY_STORAGE_DIRECTORY", str(tmp_path / "env-dir"))
    config = resolve_cli_config(directory=tmp_path)
    assert config.storage.directory == tmp_path / "env-dir"


def test_parent_directory_config_is_never_used(tmp_path, monkeypatch):
    (tmp_path / "replay.toml").write_text(toml_for(tmp_path / "parent-store"))
    child = tmp_path / "child"
    child.mkdir()
    assert find_config_file(child) is None


def test_symlinked_config_is_refused(tmp_path, monkeypatch, capsys):
    real = tmp_path / "real.toml"
    real.write_text(toml_for(tmp_path / "x"))
    work = tmp_path / "work"
    work.mkdir()
    (work / "replay.toml").symlink_to(real)
    monkeypatch.chdir(work)

    with pytest.raises(ConfigurationError):
        find_config_file(work)
    assert main(["list"]) == 2
    assert "symlink" in capsys.readouterr().err


def test_bad_config_exits_two_with_message(tmp_path, monkeypatch, capsys):
    (tmp_path / "replay.toml").write_text("[storage]\nretention_days = 'soon'\n")
    monkeypatch.chdir(tmp_path)
    assert main(["list"]) == 2
    assert "Configuration problem" in capsys.readouterr().err

    (tmp_path / "replay.toml").write_text("[nonsense]\nx = 1\n")
    assert main(["list"]) == 2

    assert main(["--config", str(tmp_path / "missing.toml"), "list"]) == 2


def test_run_and_init_do_not_need_a_valid_config(tmp_path, monkeypatch, capsys):
    (tmp_path / "replay.toml").write_text("{ not toml")
    monkeypatch.chdir(tmp_path)
    assert main(["run", "--project-root", str(tmp_path)]) == 0  # no approved tests
    assert main(["init", "--project-root", str(tmp_path), "--force"]) == 0


def test_use_config_restores_previous_state():
    first = ReplayConfig()
    configure(first)
    with use_config(ReplayConfig(storage=StorageConfig(directory=Path("x")))):
        assert get_config().storage.directory == Path("x")
    assert get_config() is first

    reset_config()
    with use_config(ReplayConfig()):
        assert is_configured()
    assert not is_configured()
