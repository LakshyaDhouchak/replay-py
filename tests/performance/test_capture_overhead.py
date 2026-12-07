"""Capture must stay cheap on the happy path. Thresholds are generous
so slow CI machines do not flake; they catch order-of-magnitude regressions."""

from __future__ import annotations

import time

import asgi_helpers as h
from replay.integrations.asgi import instrument_asgi


async def _ok_app(scope, receive, send):
    if scope["type"] != "http":
        return
    await receive()
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/plain")],
        }
    )
    await send({"type": "http.response.body", "body": b"ok"})


def _time_requests(app, count):
    start = time.perf_counter()
    for _ in range(count):
        status, _, _ = h.call_app(app, "GET", "/", headers=[("x-a", "1")])
        assert status == 200
    return time.perf_counter() - start


def test_successful_requests_add_little_overhead(tmp_path):
    config = h.make_config(tmp_path)
    count = 300

    bare = _time_requests(_ok_app, count)
    wrapped = _time_requests(instrument_asgi(_ok_app, config=config), count)

    overhead_ms = (wrapped - bare) / count * 1000
    assert overhead_ms < 5, f"{overhead_ms:.2f} ms/request overhead"


def test_successful_requests_store_nothing(tmp_path):
    config = h.make_config(tmp_path)
    _time_requests(instrument_asgi(_ok_app, config=config), 20)

    directory = config.storage.directory
    assert not directory.exists() or not list(directory.rglob("*.json"))


def test_large_request_body_does_not_blow_up(tmp_path):
    config = h.make_config(tmp_path)
    app = instrument_asgi(_ok_app, config=config)
    start = time.perf_counter()
    status, _, _ = h.call_app(app, "POST", "/", body=b"x" * (5 * 1024 * 1024))
    elapsed = time.perf_counter() - start

    assert status == 200
    assert elapsed < 5
