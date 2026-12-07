"""Shared helpers for tests that drive real ASGI apps.

Imported as ``import asgi_helpers`` (tests/ is on sys.path because the
test tree has no __init__.py files).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from replay.config.models import ReplayConfig, StorageConfig
from replay.integrations import instrument_starlette
from replay.snapshots.storage import SnapshotStore

# Secrets planted in the failing request. None may reach disk.
SECRET_TOKEN = "SECRET-BEARER-TOKEN-123"
SECRET_PASSWORD = "hunter2-PASSWORD"
SECRET_QUERY = "QUERY-SECRET-456"
SECRET_COOKIE = "SESSION-COOKIE-789"
ALL_SECRETS = (SECRET_TOKEN, SECRET_PASSWORD, SECRET_QUERY, SECRET_COOKIE)

BUGGY_APP_SOURCE = """\
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route


async def create_order(request):
    payload = await request.json()
    # BUG: a quantity of 0 raises ZeroDivisionError -> HTTP 500.
    unit_price = payload["total"] / payload["quantity"]
    return JSONResponse({"unit_price": unit_price})


app = Starlette(routes=[Route("/orders", create_order, methods=["POST"])])
"""

FIXED_APP_SOURCE = """\
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route


async def create_order(request):
    payload = await request.json()
    if payload["quantity"] <= 0:
        return JSONResponse({"error": "quantity must be positive"}, status_code=422)
    unit_price = payload["total"] / payload["quantity"]
    return JSONResponse({"unit_price": unit_price})


app = Starlette(routes=[Route("/orders", create_order, methods=["POST"])])
"""

# A tiny ASGI test client so the generated tests need no httpx.
CLIENT_CONFTEST_SOURCE = """\
import asyncio
import importlib
import json as jsonlib
import sys
from pathlib import Path
from urllib.parse import urlencode

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


class Response:
    def __init__(self, status_code, content):
        self.status_code = status_code
        self.content = content


class Client:
    def __init__(self, app):
        self.app = app

    def request(self, method, path, params=None, headers=None,
                json=None, content=None):
        body = b""
        header_list = [(k.lower().encode(), v.encode()) for k, v in (headers or [])]
        if json is not None:
            body = jsonlib.dumps(json).encode()
        elif isinstance(content, str):
            body = content.encode()
        return asyncio.run(self._call(
            method, path, urlencode(params or []).encode(), header_list, body))

    async def _call(self, method, path, query, headers, body):
        sent = []
        queue = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive():
            return queue.pop(0) if queue else {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        scope = {"type": "http", "asgi": {"version": "3.0"},
                 "http_version": "1.1", "method": method, "scheme": "http",
                 "path": path, "raw_path": path.encode(),
                 "query_string": query, "headers": headers,
                 "server": ("test", 80), "client": ("127.0.0.1", 1)}
        try:
            await self.app(scope, receive, send)
        except Exception:
            pass  # like raise_server_exceptions=False: an unhandled error is a 500
        status = next((m["status"] for m in sent
                       if m["type"] == "http.response.start"), 500)
        return Response(status, b"".join(
            m.get("body", b"") for m in sent if m["type"] == "http.response.body"))


@pytest.fixture
def client():
    return Client(importlib.import_module("shop_app").app)
"""


async def _call(app, method, path, query, headers, body):
    sent: list[dict[str, Any]] = []
    queue = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive() -> dict[str, Any]:
        return queue.pop(0) if queue else {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "headers": [(b"host", b"example.test")]
        + [(k.lower().encode(), v.encode()) for k, v in headers],
        "server": ("example.test", 80),
        "client": ("127.0.0.1", 12345),
    }
    error = None
    try:
        await app(scope, receive, send)
    except Exception as exc:  # noqa: BLE001 - the app is allowed to fail
        error = exc
    status = next((m["status"] for m in sent if m["type"] == "http.response.start"), None)
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, payload, error


def call_app(app, method="GET", path="/", *, query=b"", headers=(), body=b""):
    """Drive one HTTP request through an ASGI app: (status, body, error)."""
    return asyncio.run(_call(app, method, path, query, list(headers), body))


def write_project(project: Path, app_source: str = BUGGY_APP_SOURCE) -> None:
    """A throwaway project: the app module plus the test client fixture."""
    project.mkdir(parents=True, exist_ok=True)
    (project / "shop_app.py").write_text(app_source)
    tests = project / "tests" / "replay"
    tests.mkdir(parents=True, exist_ok=True)
    (tests / "conftest.py").write_text(CLIENT_CONFTEST_SOURCE)


def load_app(project: Path):
    """Import the project's shop_app fresh and return the ASGI app."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("shop_app_under_test", project / "shop_app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app


def capture_failure(project: Path, config: ReplayConfig) -> str:
    """Send the failing request through an instrumented app; return the
    ID of the snapshot Replay stored for it."""
    app = instrument_starlette(load_app(project), config=config)
    status, _, _ = call_app(
        app,
        "POST",
        "/orders",
        query=f"token={SECRET_QUERY}&page=1".encode(),
        headers=[
            ("content-type", "application/json"),
            ("authorization", f"Bearer {SECRET_TOKEN}"),
            ("cookie", f"session={SECRET_COOKIE}"),
        ],
        body=(
            b'{"item": "book", "quantity": 0, "total": 10, '
            b'"password": "' + SECRET_PASSWORD.encode() + b'"}'
        ),
    )
    assert status == 500, "the buggy app should fail with a 500"
    ids = SnapshotStore(config.storage).list_ids()
    assert len(ids) == 1, f"expected one captured snapshot, got {ids}"
    return ids[0]


def make_config(tmp_path: Path) -> ReplayConfig:
    return ReplayConfig(storage=StorageConfig(directory=tmp_path / ".replay"))
