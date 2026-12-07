"""Tests for Replay's request-scoped SDK context."""

from __future__ import annotations

from replay.sdk.context import (
    current_context,
    current_request_id,
    is_capture_enabled,
    request_context,
    suppress_capture,
)


def test_no_context_by_default() -> None:
    assert current_context() is None
    assert current_request_id() is None
    assert is_capture_enabled()


def test_request_context_creates_request_id() -> None:
    with request_context() as context:
        assert current_context() is context
        assert current_request_id() == context.request_id
        assert context.request_id
        assert is_capture_enabled()

    assert current_context() is None
    assert current_request_id() is None


def test_request_context_accepts_custom_request_id() -> None:
    with request_context("test-request-123") as context:
        assert context.request_id == "test-request-123"
        assert current_request_id() == "test-request-123"


def test_capture_can_be_disabled_for_context() -> None:
    with request_context(capture_enabled=False):
        assert not is_capture_enabled()


def test_suppress_capture_only_affects_current_context() -> None:
    with request_context():
        assert is_capture_enabled()

        with suppress_capture():
            assert not is_capture_enabled()

        assert is_capture_enabled()


def test_nested_suppression_restores_outer_state() -> None:
    with request_context():
        with suppress_capture():
            assert not is_capture_enabled()

            with suppress_capture():
                assert not is_capture_enabled()

            assert not is_capture_enabled()

        assert is_capture_enabled()


def test_request_contexts_have_distinct_ids() -> None:
    with request_context() as first:
        first_id = first.request_id

    with request_context() as second:
        second_id = second.request_id

    assert first_id != second_id


def test_request_context_resets_after_exit() -> None:
    with request_context():
        assert current_context() is not None

    assert current_context() is None
    assert current_request_id() is None


def test_suppress_capture_only_applies_inside_context() -> None:
    assert is_capture_enabled()

    with suppress_capture():
        assert not is_capture_enabled()

    assert is_capture_enabled()


def test_suppression_resets_after_exception() -> None:
    try:
        with suppress_capture():
            assert not is_capture_enabled()
            raise RuntimeError("test exception")
    except RuntimeError:
        pass

    assert is_capture_enabled()


def test_capture_disabled_in_request_context() -> None:
    with request_context(capture_enabled=False):
        assert not is_capture_enabled()
