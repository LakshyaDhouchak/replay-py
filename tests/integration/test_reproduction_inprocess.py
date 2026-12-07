"""`replay reproduce --app` against snapshots captured by the real pipeline."""

from __future__ import annotations

import json
import stat
import sys

import pytest

import asgi_helpers as h
from replay.cli.main import main
from replay.sdk.configure import configure, reset_config


@pytest.fixture
def world(tmp_path, monkeypatch):
    config = h.make_config(tmp_path)
    configure(config)
    project = tmp_path / "project"
    h.write_project(project)
    snapshot_id = h.capture_failure(project, config)
    monkeypatch.delitem(sys.modules, "shop_app", raising=False)
    yield {"config": config, "id": snapshot_id, "project": project, "tmp": tmp_path}
    sys.modules.pop("shop_app", None)
    reset_config()


def reproduce(world, *extra):
    return main(
        [
            "reproduce",
            world["id"],
            "--app",
            "shop_app:app",
            "--project-root",
            str(world["project"]),
            *extra,
        ]
    )


def test_buggy_app_reproduces_the_captured_failure(world, capsys):
    code = reproduce(world)
    out = capsys.readouterr().out

    assert code == 0
    assert "Result: REPRODUCED" in out
    assert "ZeroDivisionError" in out
    assert "shop_app.py" in out  # where the replayed exception came from
    assert "Comparison:" in out


def test_fixed_app_is_not_reproduced_and_exit_is_nonzero(world, capsys):
    (world["project"] / "shop_app.py").write_text(h.FIXED_APP_SOURCE)

    code = reproduce(world)
    out = capsys.readouterr().out

    assert code == 1
    assert "Result: NOT REPRODUCED" in out
    assert "may be fixed" in out


def test_no_secret_reaches_the_terminal_or_the_report(world, capsys):
    report = world["tmp"] / "report.json"

    reproduce(world, "--report", str(report))
    out = capsys.readouterr().out
    text = report.read_text()

    for secret in h.ALL_SECRETS:
        assert secret not in out
        assert secret not in text
    assert stat.S_IMODE(report.stat().st_mode) == 0o600
    data = json.loads(text)
    assert data["status"] == "REPRODUCED"
    assert "body.password" in data["redacted_fields"]
    assert "authorization" in data["unreplayed_headers"]


def test_json_format_prints_only_json(world, capsys):
    code = reproduce(world, "--format", "json")
    data = json.loads(capsys.readouterr().out)

    assert code == 0
    assert data["format"] == "replay.reproduction"
    assert data["request"] == "POST /orders"


def test_replaying_adds_no_new_snapshot_and_changes_nothing(world):
    from replay.snapshots.storage import SnapshotStore

    store = SnapshotStore(world["config"].storage)
    path = store.path_for(world["id"])
    before = path.read_bytes()

    reproduce(world)

    assert store.list_ids() == [world["id"]]
    assert path.read_bytes() == before


def test_an_instrumented_app_does_not_capture_its_own_replay(world):
    from replay.integrations import instrument_starlette
    from replay.replay_engine.reproducer import Reproducer
    from replay.snapshots.storage import SnapshotStore

    store = SnapshotStore(world["config"].storage)
    app = instrument_starlette(h.load_app(world["project"]), config=world["config"])

    result = Reproducer(store, world["config"]).reproduce(world["id"], app=app)

    assert result.status.value == "REPRODUCED"
    assert len(store.list_ids()) == 1


def test_missing_app_module_exits_3(world, capsys):
    code = main(
        [
            "reproduce",
            world["id"],
            "--app",
            "no_such_module:app",
            "--project-root",
            str(world["project"]),
        ]
    )

    assert code == 3
    assert "ENVIRONMENT MISMATCH" in capsys.readouterr().out


def test_timeout_exits_4(world, capsys):
    (world["project"] / "shop_app.py").write_text(
        "import asyncio\nasync def app(scope, receive, send):\n    await asyncio.sleep(30)\n"
    )

    code = reproduce(world, "--timeout", "0.3")

    assert code == 4
    assert "timed out" in capsys.readouterr().out


def test_nonpositive_timeout_is_a_usage_error(world, capsys):
    assert reproduce(world, "--timeout", "0") == 2
    assert "greater than zero" in capsys.readouterr().err


def test_app_cannot_be_combined_with_execute(world, capsys):
    code = reproduce(world, "--execute")

    assert code == 2
    assert "cannot be combined" in capsys.readouterr().err


def test_timeout_without_app_is_refused(world, capsys):
    assert main(["reproduce", world["id"], "--timeout", "3"]) == 2
    assert "only applies together with --app" in capsys.readouterr().err


def test_tampered_snapshot_is_refused(world):
    path = world["config"].storage.directory / "snapshots" / f"{world['id']}.json"
    path.write_text(path.read_text().replace("ZeroDivisionError", "Harmless"))

    assert reproduce(world) == 1


def test_report_is_not_written_through_a_symlink(world, capsys):
    target = world["tmp"] / "elsewhere.json"
    target.write_text("keep")
    link = world["tmp"] / "link.json"
    link.symlink_to(target)

    code = reproduce(world, "--report", str(link))

    assert code == 1
    assert target.read_text() == "keep"
