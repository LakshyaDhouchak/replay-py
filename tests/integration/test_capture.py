"""Integration tests for Replay's pure ASGI capture middleware."""

from __future__ import annotations

import asyncio
from typing import Any

from replay.capture.capture_limits import CaptureLimits
from replay.capture.capture_policy import CapturePolicy
from replay.capture.middleware import ReplayCaptureMiddleware


class TestRedactor:
    """Small deterministic redactor for middleware tests."""

    def headers(self, headers: dict[str, str]) -> dict[str, str]:
        return dict(headers)

    def query(self, query: str) -> str:
        return query

    def body(self, value: Any) -> Any:
        return value

    def secrets(self, value: str) -> str:
        return value


def make_scope() -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/orders",
        "raw_path": b"/orders",
        "query_string": b"item=123",
        "headers": [
            (b"host", b"example.test"),
            (b"content-type", b"text/plain"),
        ],
        "server": ("example.test", 80),
        "client": ("127.0.0.1", 12345),
    }


def test_middleware_forwards_request_and_response_unchanged() -> None:
    request_message = {
        "type": "http.request",
        "body": b"abcdef",
        "more_body": False,
    }

    received_by_app: list[dict[str, Any]] = []
    sent_by_app: list[dict[str, Any]] = []
    captured: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return request_message

    async def send(message: dict[str, Any]) -> None:
        sent_by_app.append(message)

    async def app(
        scope: dict[str, Any],
        app_receive: Any,
        app_send: Any,
    ) -> None:
        received = await app_receive()
        received_by_app.append(received)

        start = {
            "type": "http.response.start",
            "status": 500,
            "headers": [(b"content-type", b"text/plain")],
        }
        body = {
            "type": "http.response.body",
            "body": b"failure",
            "more_body": False,
        }

        sent_by_app.extend([start, body])
        await app_send(start)
        await app_send(body)

    middleware = ReplayCaptureMiddleware(
        app,
        captured.append,
        redactor=TestRedactor(),
        policy=CapturePolicy(capture_server_errors=True),
        limits=CaptureLimits(max_body_bytes=4),
    )

    asyncio.run(middleware(make_scope(), receive, send))

    # The app received the exact original request message.
    assert received_by_app == [request_message]
    assert received_by_app[0] is request_message

    # The response messages were forwarded without modification.
    assert sent_by_app[0] == {
        "type": "http.response.start",
        "status": 500,
        "headers": [(b"content-type", b"text/plain")],
    }
    assert sent_by_app[1] == {
        "type": "http.response.body",
        "body": b"failure",
        "more_body": False,
    }

    # A 500 response was captured.
    assert len(captured) == 1
    record = captured[0]

    assert record["response"]["status_code"] == 500
    assert record["request"]["body"]["value"] == "abcd"
    assert record["request"]["body"]["truncated"] is True
    assert record["response"]["body"]["value"] == "fail"
    assert record["response"]["body"]["truncated"] is True


def test_middleware_does_not_capture_success_by_default() -> None:
    captured: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {
            "type": "http.request",
            "body": b"",
            "more_body": False,
        }

    async def send(message: dict[str, Any]) -> None:
        pass

    async def app(
        scope: dict[str, Any],
        app_receive: Any,
        app_send: Any,
    ) -> None:
        await app_receive()
        await app_send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [],
            }
        )
        await app_send(
            {
                "type": "http.response.body",
                "body": b"ok",
                "more_body": False,
            }
        )

    middleware = ReplayCaptureMiddleware(
        app,
        captured.append,
        redactor=TestRedactor(),
    )

    asyncio.run(middleware(make_scope(), receive, send))

    assert captured == []


def test_middleware_records_exception_and_reraises_it() -> None:
    captured: list[dict[str, Any]] = []
    expected = RuntimeError("test failure")

    async def receive() -> dict[str, Any]:
        return {
            "type": "http.request",
            "body": b"",
            "more_body": False,
        }

    async def send(message: dict[str, Any]) -> None:
        pass

    async def app(
        scope: dict[str, Any],
        app_receive: Any,
        app_send: Any,
    ) -> None:
        await app_receive()
        raise expected

    middleware = ReplayCaptureMiddleware(
        app,
        captured.append,
        redactor=TestRedactor(),
    )

    async def run_and_check() -> None:
        try:
            await middleware(make_scope(), receive, send)
        except RuntimeError as exc:
            assert exc is expected
        else:
            raise AssertionError("Middleware should re-raise app exception")

    asyncio.run(run_and_check())

    assert len(captured) == 1
    assert captured[0]["exception"]["type"] == "RuntimeError"
    assert captured[0]["exception"]["message"] == "test failure"


def test_recorder_failure_does_not_break_application() -> None:
    async def receive() -> dict[str, Any]:
        return {
            "type": "http.request",
            "body": b"",
            "more_body": False,
        }

    async def send(message: dict[str, Any]) -> None:
        pass

    async def app(
        scope: dict[str, Any],
        app_receive: Any,
        app_send: Any,
    ) -> None:
        await app_receive()
        await app_send(
            {
                "type": "http.response.start",
                "status": 500,
                "headers": [],
            }
        )
        await app_send(
            {
                "type": "http.response.body",
                "body": b"error",
                "more_body": False,
            }
        )

    def broken_recorder(record: dict[str, Any]) -> None:
        raise OSError("simulated storage failure")

    middleware = ReplayCaptureMiddleware(
        app,
        broken_recorder,
        redactor=TestRedactor(),
    )

    # Recorder failure is logged, but does not escape middleware.
    asyncio.run(middleware(make_scope(), receive, send))
