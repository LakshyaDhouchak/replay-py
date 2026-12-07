"""ExpectedBehavior: what the developer confirms the fixed app should do."""

from __future__ import annotations

import pytest

from replay.generators.expectation import MAX_JSON_KEYS, ExpectedBehavior


@pytest.mark.parametrize("status", [200, 201, 204, 302, 400, 404, 422, 499])
def test_accepts_non_server_error_statuses(status):
    assert ExpectedBehavior(status).status_code == status


@pytest.mark.parametrize("status", [500, 502, 503, 599])
def test_refuses_server_error_expectations(status):
    with pytest.raises(ValueError, match="below 500"):
        ExpectedBehavior(status)


@pytest.mark.parametrize("status", [0, 99, 100, 199, -1])
def test_refuses_statuses_below_200(status):
    with pytest.raises(ValueError, match="between 200 and 499"):
        ExpectedBehavior(status)


@pytest.mark.parametrize("status", [True, False, 422.0, "422", None])
def test_status_must_be_a_real_integer(status):
    with pytest.raises(ValueError, match="integer"):
        ExpectedBehavior(status)  # type: ignore[arg-type]


def test_json_keys_are_kept_as_a_tuple_in_order():
    expected = ExpectedBehavior(422, ["detail", "error-code", "_x"])  # type: ignore[arg-type]
    assert expected.json_keys == ("detail", "error-code", "_x")
    assert isinstance(expected.json_keys, tuple)


@pytest.mark.parametrize(
    "key",
    ["", "1abc", "has space", "a.b", "a;b", "x" * 65, "é", "a\nb", "__import__('os')"],
)
def test_unsafe_json_keys_are_refused(key):
    with pytest.raises(ValueError, match="JSON keys"):
        ExpectedBehavior(422, (key,))


def test_json_keys_must_be_strings():
    with pytest.raises(ValueError, match="JSON keys"):
        ExpectedBehavior(422, (1,))  # type: ignore[arg-type]


def test_duplicate_json_keys_are_refused():
    with pytest.raises(ValueError, match="unique"):
        ExpectedBehavior(422, ("detail", "detail"))


def test_json_key_count_is_limited():
    ExpectedBehavior(422, tuple(f"k{i}" for i in range(MAX_JSON_KEYS)))
    with pytest.raises(ValueError, match="at most"):
        ExpectedBehavior(422, tuple(f"k{i}" for i in range(MAX_JSON_KEYS + 1)))


def test_metadata_round_trip_shape():
    assert ExpectedBehavior(422, ("detail",)).to_metadata() == {
        "status_code": 422,
        "json_keys": ["detail"],
    }
    assert ExpectedBehavior(200).to_metadata() == {
        "status_code": 200,
        "json_keys": [],
    }


def test_is_immutable():
    expected = ExpectedBehavior(422)
    with pytest.raises(AttributeError):
        expected.status_code = 200  # type: ignore[misc]
