"""The documented one-line interface: configure(...), ReplayMiddleware, CLI flags."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import replay
from replay.cli.main import main
from replay.config.models import StorageConfig
from replay.sdk.configure import configure, reset_config
from replay.snapshots.storage import SnapshotStore


@pytest.fixture(autouse=True)
def _clean_config():
    reset_config()
    yield
    reset_config()


def test_top_level_exports() -> None:
    assert replay.configure is configure
    assert replay.ReplayMiddleware.__name__ == "ReplayMiddleware"
    assert {"configure", "ReplayMiddleware"} <= set(replay.__all__)


def test_configure_keywords(tmp_path: Path) -> None:
    config = configure(
        storage=tmp_path / "snaps", environment=" staging ", redact=["ssn", "X-Card"]
    )

    assert config.storage.directory == tmp_path / "snaps"
    assert config.app.environment == "staging"
    assert "ssn" in config.privacy.redact_body_fields
    assert "X-Card" in config.privacy.redact_headers
    assert "authorization" in config.privacy.redact_headers  # built-ins stay


def test_configure_accepts_storage_config_and_keeps_old_call_style(tmp_path: Path) -> None:
    from replay.config.models import ReplayConfig

    assert configure(storage=StorageConfig(directory=tmp_path)).storage.directory == tmp_path
    base = ReplayConfig()
    assert configure(base) is base


def test_configure_redact_does_not_duplicate_builtins() -> None:
    config = configure(redact=["Authorization", "password"])

    assert config.privacy.redact_headers.count("authorization") == 1
    assert [h.lower() for h in config.privacy.redact_headers].count("authorization") == 1


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"redact": "password"}, TypeError),
        ({"redact": [""]}, ValueError),
        ({"redact": [1]}, ValueError),
        ({"environment": ""}, ValueError),
        ({"storage": 5}, TypeError),
        ({"storage": " "}, ValueError),
    ],
)
def test_configure_rejects_bad_values(kwargs, error) -> None:
    with pytest.raises(error):
        configure(**kwargs)


def _drive(app, path: str = "/boom") -> int:
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b'{"ssn": "123-45-6789"}', "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("1.2.3.4", 5),
        "headers": [(b"content-type", b"application/json")],
    }
    asyncio.run(app(scope, receive, send))
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


async def _failing_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 500, "headers": []})
    await send({"type": "http.response.body", "body": b"{}"})
    raise RuntimeError("boom")


def test_replay_middleware_captures_and_redacts_with_configure(tmp_path: Path) -> None:
    config = configure(storage=tmp_path / "snaps", environment="test", redact=["ssn"])
    app = replay.ReplayMiddleware(_failing_app)

    with pytest.raises(RuntimeError):
        _drive(app)

    store = SnapshotStore(config.storage)
    ids = [p.stem for p in (tmp_path / "snaps" / "snapshots").glob("*.json")]
    assert len(ids) == 1
    raw = (tmp_path / "snaps" / "snapshots" / f"{ids[0]}.json").read_text()
    assert "123-45-6789" not in raw
    assert json.loads(raw)["snapshot_id"] == ids[0]
    assert "test" in raw  # the configured environment label
    assert store.load(ids[0])["snapshot_id"] == ids[0]


def test_replay_middleware_is_pass_through_during_replay_run(tmp_path: Path, monkeypatch) -> None:
    configure(storage=tmp_path / "snaps")
    monkeypatch.setenv("REPLAY_RUN", "1")

    with pytest.raises(RuntimeError):
        _drive(replay.ReplayMiddleware(_failing_app))

    assert not list((tmp_path / "snaps").glob("**/*.json"))


# --- CLI ---------------------------------------------------------------------


def test_snapshot_flag_equals_positional(capsys) -> None:
    code_a = main(["show", "snap_missing"])
    code_b = main(["show", "--snapshot", "snap_missing"])

    assert code_a == code_b


def test_snapshot_given_twice_or_not_at_all_is_a_usage_error() -> None:
    for argv in (["show"], ["show", "a", "--snapshot", "b"], ["reproduce"], ["generate"]):
        with pytest.raises(SystemExit) as exc:
            main(argv)
        assert exc.value.code == 2


def test_snapshot_flag_accepts_matching_duplicate() -> None:
    assert main(["show", "x", "--snapshot", "x"]) == main(["show", "x"])


def test_clean_dry_run_lists_without_deleting(tmp_path: Path, capsys) -> None:
    configure(storage=tmp_path / "snaps")

    assert main(["clean", "--dry-run", "--older-than-days", "0"]) == 0
    assert "Nothing to clean" in capsys.readouterr().out


def test_clean_dry_run_with_delete_is_refused(tmp_path: Path, capsys) -> None:
    configure(storage=tmp_path / "snaps")

    assert main(["clean", "--dry-run", "--delete", "-y"]) == 2
    assert "contradict" in capsys.readouterr().err
