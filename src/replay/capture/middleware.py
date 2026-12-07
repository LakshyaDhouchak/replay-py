"""Pure ASGI middleware for bounded failure capture."""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
import traceback
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

from replay.capture.capture_limits import CaptureLimits
from replay.capture.capture_policy import CapturePolicy
from replay.capture.request_capture import (
    capture_request_body,
    capture_request_headers,
    capture_request_url,
)
from replay.capture.response_capture import (
    capture_response_body,
    capture_response_headers,
)
from replay.capture.stats import record_outcome
from replay.config.models import ReplayConfig
from replay.exceptions import PrivacyViolationError
from replay.privacy.redactor import Redactor
from replay.sdk.configure import get_config
from replay.sdk.context import current_request_id, is_capture_enabled

Recorder = Callable[[dict[str, Any]], Any]

_LOGGER = logging.getLogger("replay.capture")


def _headers_to_dict(value: Any) -> dict[str, str]:
    """Normalize captured headers into a string dictionary."""
    if isinstance(value, Mapping):
        return {str(key).lower(): str(item) for key, item in value.items()}

    result: dict[str, str] = {}

    if isinstance(value, (list, tuple)):
        for pair in value:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                continue

            name, item = pair

            if isinstance(name, bytes):
                name = name.decode("latin-1", errors="replace")

            if isinstance(item, bytes):
                item = item.decode("latin-1", errors="replace")

            result[str(name).lower()] = str(item)

    return result


def _host_from_server(scope: dict[str, Any]) -> str:
    """Host[:port] from the ASGI ``server`` entry, for requests that sent
    no Host header (such as HTTP/1.0). Empty when unavailable."""
    server = scope.get("server")

    if not isinstance(server, (list, tuple)) or len(server) != 2:
        return ""

    host, port = server

    # A unix-socket server is (path, None); a path is not a hostname.
    if not isinstance(host, str) or not host or host.startswith("/"):
        return ""

    default_ports = {"http": 80, "https": 443, "ws": 80, "wss": 443}
    scheme = str(scope.get("scheme", "http"))

    if isinstance(port, int) and not isinstance(port, bool) and port != default_ports.get(scheme):
        return f"{host}:{port}"

    return host


_OWN_DIRECTORY = Path(__file__).resolve().parent


def _display_path(filename: str, root: Path) -> str:
    """Shorten a source path so absolute directories are not stored."""
    try:
        path = Path(filename)
        if path.is_absolute():
            try:
                return path.relative_to(root).as_posix()
            except ValueError:
                parts = path.parts[-3:]
                return ".../" + "/".join(parts)
        return filename
    except (ValueError, OSError):
        return "<unknown>"


def _route_template(scope: dict[str, Any]) -> str | None:
    """The route pattern (``/orders/{id}``), if the framework recorded one."""
    route = scope.get("route")
    for attribute in ("path_format", "path"):
        value = getattr(route, attribute, None)
        if isinstance(value, str) and value:
            return value[:200]
    return None


class ReplayCaptureMiddleware:
    """Capture eligible ASGI failures without changing app messages."""

    def __init__(
        self,
        app: Any,
        recorder: Recorder,
        *,
        redactor: Any | None = None,
        policy: CapturePolicy | None = None,
        limits: CaptureLimits | None = None,
        capture_timeout: float = 5.0,
    ) -> None:
        self.app = app
        self.capture_timeout = capture_timeout
        self.recorder = recorder
        self.redactor = redactor if redactor is not None else Redactor()
        self.policy = policy if policy is not None else CapturePolicy()
        self.limits = limits if limits is not None else CaptureLimits()

        self.capture_request_body = True
        self.capture_response_body = True

    @classmethod
    def from_config(
        cls,
        app: Any,
        recorder: Recorder,
        *,
        config: ReplayConfig | None = None,
        redactor: Any | None = None,
    ) -> ReplayCaptureMiddleware:
        """Build middleware using Replay's active or supplied configuration."""
        selected = config if config is not None else get_config()
        capture_config = selected.capture

        policy = CapturePolicy(
            enabled=capture_config.enabled,
        )

        body_limit = min(
            capture_config.max_request_body_bytes,
            capture_config.max_response_body_bytes,
        )

        limits = CaptureLimits(
            max_body_bytes=body_limit,
            max_headers=capture_config.max_headers,
        )

        middleware = cls(
            app,
            recorder,
            # Use the configured [privacy] rules, not just the defaults.
            redactor=(redactor if redactor is not None else Redactor(selected.privacy)),
            policy=policy,
            limits=limits,
            capture_timeout=capture_config.capture_timeout_seconds,
        )

        middleware.capture_request_body = capture_config.capture_request_body
        middleware.capture_response_body = capture_config.capture_response_body

        return middleware

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        if (
            scope.get("type") != "http"
            or not self.policy.enabled
            or not is_capture_enabled()
            # Checked per request, not only when the app is wrapped: an app
            # that instruments itself at import time must still not record
            # a replay (`replay reproduce`, `replay run`) as a new failure.
            or os.environ.get("REPLAY_RUN") == "1"
        ):
            await self.app(scope, receive, send)
            return

        request_chunks = bytearray()
        request_truncated = False

        response_chunks = bytearray()
        response_truncated = False

        request_started = False
        response_status: int | None = None
        response_headers: list[tuple[bytes, bytes]] = []
        response_started = False

        async def wrapped_receive() -> dict[str, Any]:
            nonlocal request_truncated
            nonlocal request_started

            message = await receive()

            if message.get("type") == "http.request":
                request_started = True
                body = message.get("body", b"")

                if self.capture_request_body and isinstance(body, bytes) and body:
                    remaining = self.limits.max_body_bytes - len(request_chunks)

                    if remaining > 0:
                        request_chunks.extend(body[:remaining])

                    if len(body) > max(remaining, 0):
                        request_truncated = True

            return message

        async def wrapped_send(message: dict[str, Any]) -> None:
            nonlocal response_status
            nonlocal response_headers
            nonlocal response_started
            nonlocal response_truncated

            message_type = message.get("type")

            if message_type == "http.response.start":
                response_started = True
                response_status = message.get("status")

                raw_headers = message.get("headers", [])

                if isinstance(raw_headers, (list, tuple)):
                    response_headers = list(raw_headers)

            elif message_type == "http.response.body":
                body = message.get("body", b"")

                if self.capture_response_body and isinstance(body, bytes) and body:
                    remaining = self.limits.max_body_bytes - len(response_chunks)

                    if remaining > 0:
                        response_chunks.extend(body[:remaining])

                    if len(body) > max(remaining, 0):
                        response_truncated = True

            await send(message)

        try:
            await self.app(scope, wrapped_receive, wrapped_send)

        except Exception as exc:
            if self.policy.should_capture_exception():
                # Capture must never replace the application's own error.
                try:
                    record = self._make_record(
                        scope=scope,
                        request_chunks=bytes(request_chunks),
                        request_truncated=request_truncated,
                        response_chunks=bytes(response_chunks),
                        response_truncated=response_truncated,
                        response_status=response_status,
                        response_headers=response_headers,
                        exception=exc,
                        request_started=request_started,
                        response_started=response_started,
                    )
                    await self._record_safely(record)
                except Exception:
                    _LOGGER.exception("Replay could not build a capture record")

            raise

        if response_status is not None and self.policy.should_capture_status(response_status):
            try:
                record = self._make_record(
                    scope=scope,
                    request_chunks=bytes(request_chunks),
                    request_truncated=request_truncated,
                    response_chunks=bytes(response_chunks),
                    response_truncated=response_truncated,
                    response_status=response_status,
                    response_headers=response_headers,
                    exception=None,
                    request_started=request_started,
                    response_started=response_started,
                )
                await self._record_safely(record)
            except Exception:
                _LOGGER.exception("Replay could not build a capture record")

    def _make_record(
        self,
        *,
        scope: dict[str, Any],
        request_chunks: bytes,
        request_truncated: bool,
        response_chunks: bytes,
        response_truncated: bool,
        response_status: int | None,
        response_headers: list[tuple[bytes, bytes]],
        exception: Exception | None,
        request_started: bool,
        response_started: bool,
    ) -> dict[str, Any]:
        raw_request_headers = scope.get("headers", [])

        if not isinstance(raw_request_headers, (list, tuple)):
            raw_request_headers = []

        captured_request_headers = capture_request_headers(
            raw_request_headers,
            limits=self.limits,
            redactor=self.redactor,
        )

        request_headers = _headers_to_dict(captured_request_headers)

        raw_path = scope.get("raw_path", b"/")

        if isinstance(raw_path, str):
            raw_path = raw_path.encode("utf-8", errors="replace")

        if not isinstance(raw_path, bytes):
            raw_path = b"/"

        query_string = scope.get("query_string", b"")

        if isinstance(query_string, str):
            query_string = query_string.encode("utf-8", errors="replace")

        if not isinstance(query_string, bytes):
            query_string = b""

        url_headers = request_headers
        if not request_headers.get("host"):
            fallback_host = _host_from_server(scope)
            if fallback_host:
                url_headers = {**request_headers, "host": fallback_host}

        url = capture_request_url(
            str(scope.get("scheme", "http")),
            raw_path,
            query_string,
            url_headers,
            limits=self.limits,
            redactor=self.redactor,
        )

        request_content_type = request_headers.get("content-type", "")

        captured_response_headers = capture_response_headers(
            response_headers,
            limits=self.limits,
            redactor=self.redactor,
        )

        response_safe_headers = _headers_to_dict(captured_response_headers)

        response_content_type = response_safe_headers.get(
            "content-type",
            "",
        )

        exception_data: dict[str, str] | None = None

        if exception is not None:
            message = self.redactor.secrets(str(exception)[: self.limits.max_exception_chars])
            exception_data = {
                "type": type(exception).__name__[:200],
                "message": message,
                "traceback": self._format_traceback(exception, message),
            }

        if request_truncated or response_truncated:
            capture_status = "truncated"
        elif exception is not None and not response_started:
            capture_status = "partial"
        else:
            capture_status = "complete"

        return {
            "capture_version": 1,
            "capture_status": capture_status,
            "route": _route_template(scope),
            "request_id": current_request_id(),
            "request": {
                "method": str(scope.get("method", "GET"))[:32],
                "url": url,
                "headers": request_headers,
                "body": capture_request_body(
                    request_chunks,
                    content_type=request_content_type,
                    truncated=request_truncated,
                    redactor=self.redactor,
                ),
                "body_started": request_started,
            },
            "response": {
                "status_code": response_status,
                "headers": response_safe_headers,
                "body": capture_response_body(
                    response_chunks,
                    content_type=response_content_type,
                    truncated=response_truncated,
                    redactor=self.redactor,
                ),
                "started": response_started,
            },
            "exception": exception_data,
        }

    def _format_traceback(self, exception: BaseException, message: str) -> str:
        """Frames and the redacted message; no source lines or local paths.

        Source lines are left out on purpose: they can contain literals
        such as keys and add nothing the file and line do not.
        """
        root = Path.cwd()
        lines = ["Traceback (most recent call last):"]

        for frame in traceback.extract_tb(exception.__traceback__):
            # Replay's own wrapper frame says nothing about the failure.
            if Path(frame.filename).parent == _OWN_DIRECTORY:
                continue
            lines.append(
                f'  File "{_display_path(frame.filename, root)}", '
                f"line {frame.lineno}, in {frame.name}"
            )

        cause = exception.__cause__ or exception.__context__
        if cause is not None:
            lines.append(f"(raised while handling {type(cause).__name__})")

        lines.append(f"{type(exception).__name__}: {message}")
        text = self.redactor.secrets("\n".join(lines))

        limit = self.limits.max_traceback_chars
        if len(text) > limit:
            text = "[... truncated ...]\n" + text[-limit:]

        return text

    async def _record_safely(
        self,
        record: dict[str, Any],
    ) -> None:
        """Hand the record to the recorder without ever affecting the app.

        The recorder runs in a worker thread so file I/O does not block the
        event loop, and the wait is bounded by ``capture_timeout``. On a
        timeout the request carries on; the write is atomic, so a late
        finish leaves a complete snapshot or none. Every outcome is
        counted (see ``replay.sdk.get_capture_stats``).
        """
        timeout = self.capture_timeout

        try:
            if inspect.iscoroutinefunction(self.recorder):
                result = await asyncio.wait_for(self.recorder(record), timeout)
            else:
                result = await asyncio.wait_for(asyncio.to_thread(self.recorder, record), timeout)
                if inspect.isawaitable(result):
                    result = await asyncio.wait_for(result, timeout)

        except TimeoutError:
            record_outcome("timed_out")
            _LOGGER.warning(
                "Replay capture did not finish within %.2f s; the request was not delayed",
                timeout,
            )
        except PrivacyViolationError as exc:
            record_outcome("privacy_rejected")
            _LOGGER.warning("Replay refused to store a snapshot: %s", exc)
        except Exception:
            record_outcome("failed")
            _LOGGER.exception("Replay capture recorder failed")
        else:
            record_outcome("saved")
            snapshot_id = getattr(result, "snapshot_id", None)
            if isinstance(snapshot_id, str):
                _LOGGER.info("Replay saved snapshot %s", snapshot_id)
