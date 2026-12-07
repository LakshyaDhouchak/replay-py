"""Instrumentation must be invisible to the framework underneath."""

from __future__ import annotations

import asyncio

import pytest

import asgi_helpers as h
from replay.integrations import instrument_starlette
from replay.integrations.asgi import instrument_asgi


def _drive(app, scope, incoming=()):
    sent = []
    queue = list(incoming)

    async def receive():
        return queue.pop(0) if queue else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent


def test_lifespan_scope_passes_through(tmp_path):
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])
        await receive()
        await send({"type": "lifespan.startup.complete"})

    wrapped = instrument_asgi(app, config=h.make_config(tmp_path))
    sent = _drive(wrapped, {"type": "lifespan"}, [{"type": "lifespan.startup"}])

    assert seen == ["lifespan"]
    assert sent == [{"type": "lifespan.startup.complete"}]


def test_websocket_scope_passes_through(tmp_path):
    async def app(scope, receive, send):
        await receive()
        await send({"type": "websocket.accept"})

    wrapped = instrument_asgi(app, config=h.make_config(tmp_path))
    sent = _drive(wrapped, {"type": "websocket"}, [{"type": "websocket.connect"}])

    assert sent == [{"type": "websocket.accept"}]


def test_app_exception_is_not_replaced(tmp_path):
    class Boom(RuntimeError):
        pass

    async def app(scope, receive, send):
        raise Boom("original")

    wrapped = instrument_asgi(app, config=h.make_config(tmp_path))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "query_string": b"",
        "headers": [],
        "scheme": "http",
        "server": ("example.test", 80),
    }

    with pytest.raises(Boom, match="original"):
        _drive(wrapped, scope)


def test_non_failing_responses_are_unchanged(tmp_path):
    async def app(scope, receive, send):
        await receive()
        await send({"type": "http.response.start", "status": 404, "headers": [(b"x-test", b"1")]})
        await send({"type": "http.response.body", "body": b"nope"})

    wrapped = instrument_asgi(app, config=h.make_config(tmp_path))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "query_string": b"",
        "headers": [],
        "scheme": "http",
        "server": ("example.test", 80),
    }
    sent = _drive(wrapped, scope, [{"type": "http.request", "body": b""}])

    assert sent[0]["status"] == 404 and sent[0]["headers"] == [(b"x-test", b"1")]
    assert sent[1]["body"] == b"nope"


def test_starlette_app_keeps_its_own_error_response(tmp_path):
    project = tmp_path / "project"
    h.write_project(project)
    config = h.make_config(tmp_path)
    app = instrument_starlette(h.load_app(project), config=config)

    status, body, _ = h.call_app(
        app,
        "POST",
        "/orders",
        headers=[("content-type", "application/json")],
        body=b'{"item": "book", "quantity": 0, "total": 10}',
    )
    assert status == 500


def test_fastapi_integration():
    pytest.importorskip("fastapi")
    from fastapi import FastAPI

    from replay.integrations import instrument_fastapi

    app = FastAPI()
    assert instrument_fastapi(app) is not None


def test_sdk_configuration_is_used_when_no_config_is_passed(tmp_path):
    from replay.sdk.configure import configure

    config = h.make_config(tmp_path)
    configure(config)
    project = tmp_path / "project"
    h.write_project(project)
    app = instrument_starlette(h.load_app(project))  # no config argument

    h.call_app(
        app,
        "POST",
        "/orders",
        headers=[("content-type", "application/json")],
        body=b'{"item": "book", "quantity": 0, "total": 10}',
    )

    stored = list(config.storage.directory.glob("snapshots/*.json"))
    assert stored, "snapshot not stored in configured dir"


def test_app_is_not_wrapped_while_replay_run_is_active(tmp_path, monkeypatch):
    monkeypatch.setenv("REPLAY_RUN", "1")
    project = tmp_path / "project"
    h.write_project(project)
    original = h.load_app(project)

    assert instrument_starlette(original, config=h.make_config(tmp_path)) is original
