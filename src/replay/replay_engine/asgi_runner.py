"""Send one reconstructed request to an ASGI app, in this process."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import threading
import time
import traceback
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlencode, urlsplit

from replay.replay_engine.guards import GuardRecorder, replay_guards
from replay.replay_engine.reproduction import ObservedException, ReplayObservation
from replay.replay_engine.request_builder import ReplayRequest
from replay.utils.text import safe_text

_MAX_MESSAGE_CHARS = 500
# Extra time, beyond the replay timeout, to let a cancelled worker unwind.
_JOIN_GRACE_SECONDS = 2.0


@dataclass(frozen=True, slots=True)
class AsgiRequest:
    """The pieces of an ASGI HTTP scope plus the request body."""

    method: str
    path: str
    raw_path: bytes
    query_string: bytes
    headers: tuple[tuple[bytes, bytes], ...]
    body: bytes
    host: str
    scheme: str
    port: int


def to_asgi_request(request: ReplayRequest) -> AsgiRequest:
    """Turn the validated request model into ASGI scope data.

    Host and Content-Length are derived here, never copied from the
    snapshot, so a replay always sends a self-consistent request.
    """
    parts = urlsplit(request.url)
    host = parts.hostname or "localhost"
    scheme = parts.scheme.lower()
    port = parts.port or (443 if scheme == "https" else 80)
    path = unquote(parts.path) or "/"

    query_pairs = list(request.query)
    query_string = (
        urlencode(query_pairs, doseq=False).encode("ascii")
        if query_pairs
        else parts.query.encode("ascii", "ignore")
    )

    headers = [(n.lower(), v) for n, v in request.headers]

    body = b""
    if request.body_kind == "json":
        body = json.dumps(request.body, separators=(",", ":")).encode("utf-8")
        if not any(n == "content-type" for n, _ in headers):
            headers.append(("content-type", "application/json"))
    elif request.body_kind == "text" and isinstance(request.body, str):
        body = request.body.encode("utf-8")

    netloc = host if port in (80, 443) else f"{host}:{port}"
    final_headers: list[tuple[bytes, bytes]] = [(b"host", netloc.encode("latin-1"))]
    final_headers += [
        (n.encode("latin-1", "ignore"), v.encode("latin-1", "ignore")) for n, v in headers
    ]
    if body or request.method in {"POST", "PUT", "PATCH"}:
        final_headers.append((b"content-length", str(len(body)).encode()))

    return AsgiRequest(
        method=request.method,
        path=path,
        raw_path=parts.path.encode("ascii", "ignore") or b"/",
        query_string=query_string,
        headers=tuple(final_headers),
        body=body,
        host=host,
        scheme=scheme,
        port=port,
    )


def _origin(exc: BaseException) -> str:
    """Innermost frame as ``file.py:line in function`` (no paths, no source)."""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return ""
    frame = frames[-1]
    return f"{os.path.basename(frame.filename)}:{frame.lineno} in {frame.name}"


def observe_exception(exc: BaseException) -> ObservedException:
    cls = type(exc)
    return ObservedException(
        type=cls.__name__[:200],
        qualified_type=f"{cls.__module__}.{cls.__qualname__}"[:300],
        message=safe_text(str(exc))[:_MAX_MESSAGE_CHARS],
        origin=_origin(exc),
    )


async def _drive(
    app: Any,
    request: AsgiRequest,
    max_response_bytes: int,
    state: dict[str, Any],
) -> None:
    done = asyncio.Event()
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": request.body, "more_body": False}
        # Streaming responses wait on disconnect; only report it once the
        # response is finished, as a real server would.
        await done.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "http.response.start":
            state["status"] = int(message["status"])
            state["headers"] = tuple(
                (k.decode("latin-1"), v.decode("latin-1")) for k, v in message.get("headers", [])
            )
        elif kind == "http.response.body":
            chunk = bytes(message.get("body", b""))
            room = max_response_bytes - len(state["body"])
            if len(chunk) > room:
                state["truncated"] = True
                chunk = chunk[: max(room, 0)]
            state["body"] += chunk
            if not message.get("more_body", False):
                done.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": request.method,
        "scheme": request.scheme,
        "path": request.path,
        "raw_path": request.raw_path,
        "root_path": "",
        "query_string": request.query_string,
        "headers": list(request.headers),
        "server": (request.host, request.port),
        "client": ("127.0.0.1", 50000),
        "state": {},
    }
    try:
        await app(scope, receive, send)
    finally:
        done.set()


def run_request(
    app: Any,
    request: AsgiRequest,
    *,
    timeout_seconds: float,
    max_response_bytes: int,
    allow_network: bool = False,
    allow_subprocesses: bool = False,
) -> ReplayObservation:
    """Run ``request`` against ``app`` with a hard time limit.

    The app runs on its own event loop in a worker thread so that a replay
    started from inside a running loop still works and a hang cannot freeze
    the caller. Network and subprocess guards are active meanwhile, and
    ``REPLAY_RUN=1`` is set so an instrumented app does not capture the
    replay itself as a new failure.
    """
    state: dict[str, Any] = {"status": None, "headers": (), "body": b"", "truncated": False}
    outcome: dict[str, Any] = {"exception": None, "timed_out": False}
    recorder = GuardRecorder()

    def worker() -> None:
        loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(
                asyncio.wait_for(
                    _drive(app, request, max_response_bytes, state),
                    timeout=timeout_seconds,
                )
            )
        except TimeoutError:
            outcome["timed_out"] = True
        except asyncio.CancelledError:
            outcome["timed_out"] = True
        except BaseException as exc:  # the app is allowed to fail
            outcome["exception"] = observe_exception(exc)
        finally:
            with contextlib.suppress(Exception):
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            with contextlib.suppress(Exception):
                loop.close()
            asyncio.set_event_loop(None)

    previous_run = os.environ.get("REPLAY_RUN")
    os.environ["REPLAY_RUN"] = "1"
    started = time.perf_counter()
    thread = threading.Thread(target=worker, name="replay-reproduction", daemon=True)
    try:
        with replay_guards(
            allow_network=allow_network,
            allow_subprocesses=allow_subprocesses,
            recorder=recorder,
        ):
            thread.start()
            thread.join(timeout_seconds + _JOIN_GRACE_SECONDS)
    finally:
        if previous_run is None:
            os.environ.pop("REPLAY_RUN", None)
        else:
            os.environ["REPLAY_RUN"] = previous_run

    duration = time.perf_counter() - started
    still_running = thread.is_alive()

    return ReplayObservation(
        completed=not still_running and not outcome["timed_out"],
        timed_out=bool(outcome["timed_out"]) or still_running,
        duration_seconds=duration,
        status_code=state["status"],
        response_headers=state["headers"],
        response_body=state["body"],
        response_truncated=bool(state["truncated"]),
        exception=outcome["exception"],
        violations=recorder.violations,
        worker_still_running=still_running,
    )
