"""Timeouts, observable outcomes and the final privacy check."""

from __future__ import annotations

import asyncio
import time

import pytest

from replay.capture.middleware import ReplayCaptureMiddleware
from replay.capture.recorder import SnapshotRecorder
from replay.capture.stats import get_capture_stats, reset_capture_stats
from replay.config.models import PrivacyConfig, StorageConfig
from replay.exceptions import PrivacyViolationError
from replay.snapshots.storage import SnapshotStore

SCOPE = {
    "type": "http",
    "method": "GET",
    "path": "/",
    "query_string": b"",
    "headers": [],
    "scheme": "http",
    "server": ("example.test", 80),
}


@pytest.fixture(autouse=True)
def _fresh_stats():
    reset_capture_stats()
    yield
    reset_capture_stats()


async def _failing_app(scope, receive, send):
    raise ValueError("boom")


def _drive(middleware):
    """Run one failing request; return (seconds the request took, the error)."""

    async def run():
        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            pass

        started = time.perf_counter()
        error = None
        try:
            await middleware(dict(SCOPE), receive, send)
        except ValueError as exc:
            error = exc
        return time.perf_counter() - started, error

    return asyncio.run(run())


def test_slow_recorder_does_not_delay_the_request():
    def slow(record):
        time.sleep(0.6)

    middleware = ReplayCaptureMiddleware(_failing_app, slow, capture_timeout=0.05)

    elapsed, error = _drive(middleware)

    assert isinstance(error, ValueError) and str(error) == "boom"
    assert elapsed < 0.4, f"request waited {elapsed:.2f}s for capture"
    assert get_capture_stats().timed_out == 1
    assert get_capture_stats().saved == 0


def test_saved_is_counted_only_after_the_recorder_succeeds():
    stored = []
    middleware = ReplayCaptureMiddleware(_failing_app, stored.append)

    _, error = _drive(middleware)

    assert isinstance(error, ValueError)
    assert len(stored) == 1
    assert get_capture_stats().saved == 1


def test_failing_recorder_is_counted_and_never_reported_as_saved():
    def broken(record):
        raise OSError("disk full")

    _, error = _drive(ReplayCaptureMiddleware(_failing_app, broken))

    assert isinstance(error, ValueError)
    stats = get_capture_stats()
    assert (stats.saved, stats.failed) == (0, 1)


def test_privacy_rejection_is_counted_separately():
    def rejecting(record):
        raise PrivacyViolationError("nope")

    _drive(ReplayCaptureMiddleware(_failing_app, rejecting))

    stats = get_capture_stats()
    assert (stats.saved, stats.privacy_rejected, stats.failed) == (0, 1, 0)


def test_async_recorder_is_supported():
    stored = []

    async def recorder(record):
        stored.append(record)

    _drive(ReplayCaptureMiddleware(_failing_app, recorder))

    assert len(stored) == 1 and get_capture_stats().saved == 1


def _recorder(tmp_path, privacy=None):
    store = SnapshotStore(StorageConfig(directory=tmp_path / ".replay"))
    return SnapshotRecorder(store, privacy=privacy), store


def _record(body):
    return {
        "request": {
            "method": "POST",
            "url": "http://x.test/a",
            "headers": {},
            "body": {"kind": "json", "truncated": False, "value": body},
        },
        "response": {"status_code": 500, "headers": {}, "body": None},
        "exception": {"type": "ValueError", "message": "boom", "traceback": None},
    }


def test_snapshot_with_an_unredacted_secret_field_is_refused_and_not_written(tmp_path):
    recorder, store = _recorder(tmp_path)

    with pytest.raises(PrivacyViolationError) as caught:
        recorder(_record({"user": {"password": "hunter2"}}))

    assert "hunter2" not in str(caught.value), "the secret must not be echoed"
    assert "request.body.value.user.password" in str(caught.value)
    assert store.list_ids() == []


def test_redacted_secret_field_is_accepted(tmp_path):
    recorder, store = _recorder(tmp_path)

    recorder(_record({"password": "[REDACTED]", "item": "book"}))

    assert len(store.list_ids()) == 1


def test_secret_patterns_in_free_text_are_redacted_before_storage(tmp_path):
    recorder, store = _recorder(tmp_path)
    record = _record({"note": "please use password=hunter2 today"})

    recorder(record)
    stored = store.load(store.list_ids()[0])

    assert "hunter2" not in str(stored)
    assert "password=[REDACTED]" in stored["request"]["body"]["value"]["note"]


def test_custom_replacement_with_spaces_is_not_a_false_positive(tmp_path):
    privacy = PrivacyConfig(redact_replacement="[removed by replay]")
    recorder, store = _recorder(tmp_path, privacy)

    recorder(_record({"note": "password=hunter2"}))

    assert "hunter2" not in str(store.load(store.list_ids()[0]))


def test_cookie_and_token_headers_that_slipped_through_are_refused(tmp_path):
    recorder, store = _recorder(tmp_path)
    record = _record({})
    record["request"]["headers"] = {"x-auth-token": "abc123"}

    with pytest.raises(PrivacyViolationError):
        recorder(record)

    assert store.list_ids() == []
