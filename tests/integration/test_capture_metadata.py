"""What a captured snapshot now contains: traceback, route, app facts."""

from __future__ import annotations

import dataclasses
import uuid

import pytest

import asgi_helpers as h
from replay.config.models import AppConfig
from replay.snapshots.storage import SnapshotStore


def _capture(tmp_path, config=None):
    config = config or h.make_config(tmp_path)
    project = tmp_path / "project"
    h.write_project(project)
    snapshot_id = h.capture_failure(project, config)
    return config, snapshot_id, SnapshotStore(config.storage).load(snapshot_id)


def test_snapshot_id_is_a_uuid_and_file_is_in_snapshots_directory(tmp_path):
    config, snapshot_id, _ = _capture(tmp_path)

    assert str(uuid.UUID(snapshot_id)) == snapshot_id
    assert (config.storage.directory / "snapshots" / f"{snapshot_id}.json").is_file()
    assert not list(config.storage.directory.glob("*.json"))


def test_traceback_is_stored_without_source_lines_or_absolute_paths(tmp_path):
    _, _, snapshot = _capture(tmp_path)
    text = snapshot["failure"]["traceback"]

    assert text.startswith("Traceback (most recent call last):")
    assert 'File "' in text and "in create_order" in text
    assert text.rstrip().endswith("ZeroDivisionError: division by zero")
    assert "payload[" not in text and "/ " not in text.split("ZeroDivisionError")[0]
    assert str(tmp_path) not in text, "absolute project path leaked"


def test_traceback_message_is_redacted(tmp_path):
    from replay.capture.middleware import ReplayCaptureMiddleware

    seen = []

    async def app(scope, receive, send):
        raise RuntimeError("login failed, password=hunter2 for bob")

    middleware = ReplayCaptureMiddleware(app, seen.append)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "query_string": b"",
        "headers": [],
        "scheme": "http",
        "server": ("example.test", 80),
    }
    import asyncio

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    async def run():
        with pytest.raises(RuntimeError):
            await middleware(scope, receive, send)

    asyncio.run(run())

    record = seen[0]["exception"]
    assert "hunter2" not in record["message"]
    assert "hunter2" not in record["traceback"]
    assert "[REDACTED]" in record["traceback"]


def test_route_template_is_recorded(tmp_path):
    _, _, snapshot = _capture(tmp_path)

    assert snapshot["metadata"]["route"] == "/orders"


def test_capture_status_and_app_facts_are_recorded(tmp_path):
    config = dataclasses.replace(
        h.make_config(tmp_path),
        app=AppConfig(environment="staging", version="1.2.3", git_revision="a" * 40),
    )
    _, _, snapshot = _capture(tmp_path, config)
    metadata = snapshot["metadata"]

    assert metadata["capture_status"] == "complete"
    assert metadata["environment"] == "staging"
    assert metadata["app_version"] == "1.2.3"
    assert metadata["git_revision"] == "a" * 40
    assert "request_id" in metadata


def test_unset_app_facts_are_left_out(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no git repository here
    _, _, snapshot = _capture(tmp_path)

    assert "environment" not in snapshot["metadata"]
    assert "app_version" not in snapshot["metadata"]


def test_git_revision_is_detected_from_the_working_directory(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".git" / "refs" / "heads").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (repo / ".git" / "refs" / "heads" / "main").write_text("b" * 40 + "\n")
    monkeypatch.chdir(repo)

    _, _, snapshot = _capture(tmp_path)

    assert snapshot["metadata"]["git_revision"] == "b" * 40


def test_truncated_body_marks_the_capture_status(tmp_path):
    from replay.config.models import CaptureConfig

    config = dataclasses.replace(
        h.make_config(tmp_path),
        capture=CaptureConfig(max_request_body_bytes=8, max_response_body_bytes=8),
    )
    project = tmp_path / "project"
    h.write_project(project)
    app = h.instrument_starlette(h.load_app(project), config=config)
    h.call_app(
        app,
        "POST",
        "/orders",
        headers=[("content-type", "application/json")],
        body=b'{"item": "book", "quantity": 0, "total": 10}',
    )

    store = SnapshotStore(config.storage)
    assert store.load(store.list_ids()[0])["metadata"]["capture_status"] == "truncated"


def test_traceback_raises_generated_confidence(tmp_path):
    from replay.generators.pytest_generator import PytestGenerator

    _, _, snapshot = _capture(tmp_path)
    with_traceback = PytestGenerator().generate(snapshot)

    stripped = dict(snapshot)
    stripped["failure"] = {**snapshot["failure"], "traceback": None}
    without = PytestGenerator().generate(stripped)

    assert with_traceback.confidence.score == without.confidence.score + 10


def test_configured_privacy_rules_reach_the_capture_path(tmp_path):
    from replay.config.models import PrivacyConfig

    base = h.make_config(tmp_path)
    config = dataclasses.replace(
        base,
        privacy=PrivacyConfig(redact_body_fields=("item",)),
    )
    _, _, snapshot = _capture(tmp_path, config)

    assert snapshot["request"]["body"]["value"]["item"] == "[REDACTED]"


def test_traceback_does_not_include_replays_own_frames(tmp_path):
    _, _, snapshot = _capture(tmp_path)

    assert "capture/middleware.py" not in snapshot["failure"]["traceback"]
