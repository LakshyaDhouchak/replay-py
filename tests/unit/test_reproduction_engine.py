"""Unit tests for the in-process reproduction engine."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import time

import pytest

from replay.config.models import ReplayConfig, ReplayExecutionConfig, StorageConfig
from replay.replay_engine.app_loader import AppImportError, load_app, parse_target
from replay.replay_engine.asgi_runner import AsgiRequest, run_request, to_asgi_request
from replay.replay_engine.guards import GuardRecorder, replay_guards
from replay.replay_engine.reproducer import Reproducer
from replay.replay_engine.reproduction import ReproductionStatus as S
from replay.replay_engine.request_builder import ReplayRequest
from replay.snapshots.models import (
    Snapshot,
    SnapshotFailure,
    SnapshotRequest,
    SnapshotResponse,
)
from replay.snapshots.storage import SnapshotStore


def make_config(tmp_path, **execution):
    return ReplayConfig(
        storage=StorageConfig(directory=tmp_path / ".replay"),
        execution=ReplayExecutionConfig(**execution),
    )


def save(
    store,
    *,
    request=None,
    status=500,
    failure_type="ZeroDivisionError",
    message="division by zero",
    metadata=None,
    sid="11111111-1111-4111-8111-111111111111",
):
    store.save(
        Snapshot(
            snapshot_id=sid,
            captured_at="2026-12-05T10:00:00+00:00",
            request=request
            or SnapshotRequest(
                method="POST",
                url="http://example.test/orders",
                headers=(("content-type", "application/json"),),
                body={"kind": "json", "truncated": False, "value": {"quantity": 0}},
            ),
            response=SnapshotResponse(status_code=status),
            failure=SnapshotFailure(type=failure_type, message=message),
            metadata=metadata or {"capture_status": "complete", "route": "/orders"},
        )
    )
    return sid


def asgi_app(handler):
    """Wrap ``async def handler(scope, receive, send)`` as an ASGI app."""
    return handler


async def respond(send, status=200, body=b"ok"):
    await send({"type": "http.response.start", "status": status, "headers": []})
    await send({"type": "http.response.body", "body": body})


@pytest.fixture
def world(tmp_path):
    config = make_config(tmp_path, timeout_seconds=5.0)
    store = SnapshotStore(config.storage)
    return config, store, Reproducer(store, config)


def reproduce(world, app, **snapshot_kwargs):
    config, store, reproducer = world
    sid = save(store, **snapshot_kwargs)
    return reproducer.reproduce(sid, app=app, app_target="test:app")


# --- classification ---------------------------------------------------------


async def raises_zero_division(scope, receive, send):
    raise ZeroDivisionError("division by zero")


def test_reproduced_needs_matching_status_and_exception_type(world):
    result = reproduce(world, raises_zero_division)

    assert result.status is S.REPRODUCED
    assert result.replayed_status == 500
    assert result.replayed_exception_type == "ZeroDivisionError"
    assert [c.matched for c in result.checks] == [True, True, True]


async def returns_422(scope, receive, send):
    await respond(send, 422, b"nope")


def test_not_reproduced_when_the_app_no_longer_fails(world):
    result = reproduce(world, returns_422)

    assert result.status is S.NOT_REPRODUCED
    assert any(d.code == "FAILURE_ABSENT" for d in result.diagnostics)


async def handles_error_itself(scope, receive, send):
    await respond(send, 500, b"handled")


def test_status_only_match_is_partial(world):
    result = reproduce(world, handles_error_itself)

    assert result.status is S.PARTIALLY_REPRODUCED
    assert any(d.code == "STATUS_ONLY_MATCH" for d in result.diagnostics)


async def fails_after_starting_ok(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    raise ZeroDivisionError("division by zero")


def test_same_exception_with_different_status_is_partial(world):
    result = reproduce(world, fails_after_starting_ok)

    assert result.status is S.PARTIALLY_REPRODUCED
    assert any(d.code == "STATUS_DIFFERS" for d in result.diagnostics)


async def raises_other(scope, receive, send):
    raise KeyError("quantity")


def test_a_different_exception_is_not_the_same_failure(world):
    result = reproduce(world, raises_other)

    assert result.status is S.PARTIALLY_REPRODUCED  # same 500, other cause
    assert any(d.code == "DIFFERENT_EXCEPTION" for d in result.diagnostics)


def test_message_difference_is_noted_but_does_not_downgrade(world):
    async def app(scope, receive, send):
        raise ZeroDivisionError("float division by zero")

    result = reproduce(world, app)

    assert result.status is S.REPRODUCED
    assert any(d.code == "MESSAGE_DIFFERS" for d in result.diagnostics)


def test_status_only_capture_reproduces_on_same_status_without_exception(world):
    result = reproduce(
        world,
        handles_error_itself,
        failure_type="HTTPFailure",
        message="HTTP response returned status 500",
    )

    assert result.status is S.REPRODUCED


def test_missing_route_is_an_environment_mismatch(world):
    async def not_found(scope, receive, send):
        await respond(send, 404, b"Not Found")

    result = reproduce(world, not_found)

    assert result.status is S.ENVIRONMENT_MISMATCH
    assert any(d.code == "ROUTE_NOT_FOUND" for d in result.diagnostics)


def test_missing_dependency_is_an_environment_mismatch(world):
    async def app(scope, receive, send):
        raise ModuleNotFoundError("No module named 'orjson'")

    result = reproduce(world, app)

    assert result.status is S.ENVIRONMENT_MISMATCH
    assert any(d.code == "DEPENDENCY_MISSING" for d in result.diagnostics)


def test_app_that_cannot_be_imported_is_an_environment_mismatch(world, tmp_path):
    config, store, _ = world
    reproducer = Reproducer(store, config, project_root=tmp_path)
    sid = save(store)

    result = reproducer.reproduce(sid, app_target="no_such_module_xyz:app")

    assert result.status is S.ENVIRONMENT_MISMATCH
    assert result.diagnostics[0].code == "APP_IMPORT_FAILED"


def test_network_use_is_an_unavailable_dependency_and_never_connects(world):
    async def app(scope, receive, send):
        # 192.0.2.1 is reserved for documentation; a real connect would hang.
        socket.create_connection(("192.0.2.1", 9), timeout=30)

    start = time.monotonic()
    result = reproduce(world, app)

    assert result.status is S.EXTERNAL_DEPENDENCY_UNAVAILABLE
    assert time.monotonic() - start < 5
    assert any(d.code == "NETWORK_BLOCKED" for d in result.diagnostics)


def test_network_block_is_reported_even_if_the_app_swallows_the_error(world):
    async def app(scope, receive, send):
        try:
            socket.getaddrinfo("example.invalid", 80)
        except OSError:
            pass
        await respond(send, 200)

    assert reproduce(world, app).status is S.EXTERNAL_DEPENDENCY_UNAVAILABLE


def test_connection_error_from_a_client_library_is_external(world):
    async def app(scope, receive, send):
        raise ConnectionRefusedError("db down")

    assert reproduce(world, app).status is S.EXTERNAL_DEPENDENCY_UNAVAILABLE


def test_subprocess_use_is_a_security_restriction_and_nothing_runs(world, tmp_path):
    marker = tmp_path / "ran"

    async def app(scope, receive, send):
        subprocess.run(["touch", str(marker)], check=False)
        os.system(f"touch {marker}")
        await respond(send, 200)

    result = reproduce(world, app)

    assert result.status is S.SECURITY_RESTRICTION
    assert not marker.exists()


def test_authentication_wall_is_a_security_restriction(world):
    async def app(scope, receive, send):
        await respond(send, 401, b"unauthorized")

    result = reproduce(
        world,
        app,
        request=SnapshotRequest(
            method="GET",
            url="http://example.test/me",
            headers=(("authorization", "[REDACTED]"),),
        ),
    )

    assert result.status is S.SECURITY_RESTRICTION
    assert "authorization" in result.unreplayed_headers


def test_a_request_url_with_credentials_is_refused(world):
    result = reproduce(
        world,
        raises_zero_division,
        request=SnapshotRequest(method="GET", url="http://user:pw@example.test/x"),
    )

    assert result.status is S.SECURITY_RESTRICTION
    assert result.diagnostics[0].code == "REQUEST_REFUSED"


def test_unreplayable_body_is_insufficient_and_the_app_is_not_called(world):
    called = []

    async def app(scope, receive, send):
        called.append(1)

    result = reproduce(
        world,
        app,
        request=SnapshotRequest(
            method="POST",
            url="http://example.test/upload",
            body={"kind": "omitted", "truncated": False, "value": None},
        ),
    )

    assert result.status is S.INSUFFICIENT_INFORMATION
    assert result.diagnostics[0].code == "BODY_NOT_REPLAYABLE"
    assert called == []


def test_truncated_body_is_insufficient(world):
    result = reproduce(
        world,
        raises_zero_division,
        request=SnapshotRequest(
            method="POST",
            url="http://example.test/x",
            body={"kind": "text", "truncated": True, "value": "abc"},
        ),
    )

    assert result.status is S.INSUFFICIENT_INFORMATION


def test_no_app_is_insufficient(world):
    config, store, reproducer = world
    sid = save(store)

    result = reproducer.reproduce(sid)

    assert result.status is S.INSUFFICIENT_INFORMATION
    assert result.diagnostics[0].code == "NO_APP"


def test_timeout_is_reported_and_bounded(world):
    async def hangs(scope, receive, send):
        await asyncio.sleep(30)

    config, store, reproducer = world
    sid = save(store)
    start = time.monotonic()

    result = reproducer.reproduce(sid, app=hangs, app_target="t:a", timeout_seconds=0.3)

    assert time.monotonic() - start < 4
    assert result.status is S.INSUFFICIENT_INFORMATION
    assert result.timed_out
    assert any(d.code == "REPLAY_TIMED_OUT" for d in result.diagnostics)


def test_redacted_values_are_reported_and_credentials_withheld(world):
    seen = {}

    async def app(scope, receive, send):
        seen["headers"] = dict(scope["headers"])
        await respond(send, 200)

    result = reproduce(
        world,
        app,
        request=SnapshotRequest(
            method="POST",
            url="http://example.test/login",
            headers=(
                ("content-type", "application/json"),
                ("authorization", "[REDACTED]"),
                ("cookie", "[REDACTED]"),
                ("x-api-key", "[REDACTED]"),
            ),
            query=(("token", "[REDACTED]"),),
            body={
                "kind": "json",
                "truncated": False,
                "value": {"user": "a", "password": "[REDACTED]"},
            },
        ),
    )

    assert "body.password" in result.redacted_fields
    assert "query.token" in result.redacted_fields
    assert set(result.unreplayed_headers) >= {"authorization", "cookie", "x-api-key"}
    for name in (b"authorization", b"cookie", b"x-api-key"):
        assert name not in seen["headers"]


def test_replayed_exception_messages_are_scrubbed(world):
    async def app(scope, receive, send):
        raise ZeroDivisionError("failed with password=hunter2-PLAIN")

    result = reproduce(world, app)
    dumped = json.dumps(result.to_dict())

    assert "hunter2-PLAIN" not in dumped


def test_environment_differences_are_noted(tmp_path):
    from replay.config.models import AppConfig

    config = ReplayConfig(
        storage=StorageConfig(directory=tmp_path / ".replay"),
        app=AppConfig(environment="ci", version="2.0", git_revision="b" * 40),
    )
    store = SnapshotStore(config.storage)
    sid = save(
        store,
        metadata={
            "capture_status": "complete",
            "environment": "prod",
            "app_version": "1.0",
            "git_revision": "a" * 40,
        },
    )

    result = Reproducer(store, config).reproduce(sid, app=returns_422, app_target="t:a")
    codes = {d.code for d in result.diagnostics}

    assert {"ENVIRONMENT_DIFFERS", "APP_VERSION_DIFFERS", "CODE_REVISION_DIFFERS"} <= codes


def test_a_tampered_snapshot_is_refused_not_classified(world):
    from replay.exceptions import ReplayError

    config, store, reproducer = world
    sid = save(store)
    path = store.path_for(sid)
    path.write_text(path.read_text().replace("ZeroDivisionError", "Harmless"))

    with pytest.raises(ReplayError):
        reproducer.reproduce(sid, app=returns_422)


def test_report_dict_has_no_request_or_response_bodies(world):
    result = reproduce(world, raises_zero_division)
    data = result.to_dict()

    assert data["format"] == "replay.reproduction"
    assert data["status"] == "REPRODUCED"
    assert "body" not in json.dumps(data).lower().replace("redacted", "")


# --- runner, guards, loader ----------------------------------------------------


def _request(method="GET", path="/", body=b"", headers=()):
    return AsgiRequest(
        method=method,
        path=path,
        raw_path=path.encode(),
        query_string=b"",
        headers=tuple(headers),
        body=body,
        host="example.test",
        scheme="http",
        port=80,
    )


def test_request_conversion_derives_host_and_length_itself():
    req = ReplayRequest(
        method="POST",
        url="https://shop.example:8443/a%20b/c",
        headers=(("x-trace", "1"),),
        query=(("q", "a b"), ("q", "c")),
        body={"n": 1},
        body_kind="json",
    )

    out = to_asgi_request(req)

    assert out.path == "/a b/c"
    assert out.query_string == b"q=a+b&q=c"
    assert out.body == b'{"n":1}'
    hdrs = dict(out.headers)
    assert hdrs[b"host"] == b"shop.example:8443"
    assert hdrs[b"content-length"] == b"7"
    assert hdrs[b"content-type"] == b"application/json"
    assert out.scheme == "https" and out.port == 8443


def test_streaming_responses_are_not_cut_off():
    from starlette.responses import StreamingResponse

    async def gen():
        for part in (b"a", b"b", b"c"):
            await asyncio.sleep(0.01)
            yield part

    async def app(scope, receive, send):
        await StreamingResponse(gen())(scope, receive, send)

    obs = run_request(app, _request(), timeout_seconds=3, max_response_bytes=100)

    assert obs.completed and obs.response_body == b"abc"


def test_response_bodies_are_capped():
    async def app(scope, receive, send):
        await respond(send, 200, b"x" * 5000)

    obs = run_request(app, _request(), timeout_seconds=3, max_response_bytes=100)

    assert len(obs.response_body) == 100 and obs.response_truncated


def test_run_works_inside_a_running_event_loop():
    async def main():
        return run_request(returns_422, _request(), timeout_seconds=3, max_response_bytes=100)

    assert asyncio.run(main()).status_code == 422


def test_guards_and_environment_are_restored_afterwards():
    connect, popen_init, system = socket.socket.connect, subprocess.Popen.__init__, os.system
    os.environ.pop("REPLAY_RUN", None)

    run_request(returns_422, _request(), timeout_seconds=3, max_response_bytes=10)

    assert socket.socket.connect is connect
    assert subprocess.Popen.__init__ is popen_init
    assert os.system is system
    assert "REPLAY_RUN" not in os.environ


def test_replay_run_is_set_while_the_app_runs():
    seen = {}

    async def app(scope, receive, send):
        seen["run"] = os.environ.get("REPLAY_RUN")
        await respond(send, 200)

    run_request(app, _request(), timeout_seconds=3, max_response_bytes=10)

    assert seen["run"] == "1"


def test_guards_can_be_lifted_explicitly():
    recorder = GuardRecorder()
    with replay_guards(allow_network=True, allow_subprocesses=True, recorder=recorder):
        assert subprocess.run(["true"], check=False).returncode == 0
    assert recorder.violations == ()


@pytest.mark.parametrize("target", ["", "app", "a.b", "a:b c", "../x:y", "a:b;c", "1a:b"])
def test_bad_targets_are_rejected(target):
    from replay.exceptions import ReplayExecutionError

    with pytest.raises(ReplayExecutionError):
        parse_target(target)


def test_loader_imports_from_the_project_root_without_leaving_it_on_sys_path(tmp_path):
    import sys

    (tmp_path / "loader_probe_app.py").write_text("async def app(s, r, send):\n    pass\n")

    app = load_app("loader_probe_app:app", project_root=tmp_path)

    assert callable(app)
    assert str(tmp_path.resolve()) not in sys.path
    sys.modules.pop("loader_probe_app", None)


def test_loader_reports_missing_attribute_and_non_callable(tmp_path):
    (tmp_path / "loader_probe_two.py").write_text("value = 3\n")

    with pytest.raises(AppImportError, match="no attribute"):
        load_app("loader_probe_two:missing", project_root=tmp_path)
    with pytest.raises(AppImportError, match="not callable"):
        load_app("loader_probe_two:value", project_root=tmp_path)
    sys.modules.pop("loader_probe_two", None)


import sys  # noqa: E402  (used by the loader tests above)
