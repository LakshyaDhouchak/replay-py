"""Snapshot validation: hostile or damaged files are rejected, never trusted."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from replay.exceptions import (
    ReplayError,
    SnapshotIntegrityError,
    SnapshotLimitError,
    SnapshotValidationError,
)
from replay.snapshots.integrity import add_integrity
from replay.snapshots.models import (
    Snapshot,
    SnapshotFailure,
    SnapshotRequest,
    SnapshotResponse,
)
from replay.snapshots.reader import read_snapshot
from replay.snapshots.schema import (
    MAX_COLLECTION_ITEMS,
    MAX_NESTING_DEPTH,
    MAX_STRING_LENGTH,
    REQUIRED_TOP_LEVEL_FIELDS,
)
from replay.snapshots.validator import validate_snapshot_dict
from replay.snapshots.writer import serialize_snapshot


def base() -> dict:
    snapshot = Snapshot(
        snapshot_id="s1",
        captured_at="2026-12-05T10:00:00+00:00",
        request=SnapshotRequest(method="GET", url="https://x.test/a"),
        response=SnapshotResponse(status_code=500),
        failure=SnapshotFailure(type="E", message="m"),
    )
    return json.loads(serialize_snapshot(snapshot))


def put(tmp_path: Path, data, *, raw: bytes | None = None) -> Path:
    path = tmp_path / "s1.json"
    path.write_bytes(raw if raw is not None else json.dumps(data).encode())
    return path


def sealed(data: dict) -> dict:
    """Recompute the integrity digest so only structure is under test."""
    data = {k: v for k, v in data.items() if k != "integrity"}
    return add_integrity(data)


def test_a_valid_snapshot_round_trips(tmp_path):
    data = base()
    assert read_snapshot(put(tmp_path, data))["snapshot_id"] == "s1"


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"   ",
        b"{",
        b"[]",
        b"null",
        b'"text"',
        b"123",
        b'{"a": 1, "a": 2}',  # duplicate keys
        b'{"x": NaN}',
        b'{"x": Infinity}',
        b'{"x": -Infinity}',
        b"\xff\xfe\x00bad",
        b'{"x": "\xc3\x28"}',  # invalid UTF-8
    ],
)
def test_malformed_files_are_rejected(tmp_path, raw):
    with pytest.raises(ReplayError):
        read_snapshot(put(tmp_path, None, raw=raw))


def test_duplicate_keys_cannot_smuggle_a_second_value(tmp_path):
    text = json.dumps(base())
    smuggled = text[:-1] + ', "snapshot_id": "other"}'
    with pytest.raises(SnapshotValidationError, match="duplicate"):
        read_snapshot(put(tmp_path, None, raw=smuggled.encode()))


def test_symlinks_are_refused(tmp_path):
    real = tmp_path / "real.json"
    real.write_text(json.dumps(base()))
    link = tmp_path / "link.json"
    link.symlink_to(real)
    with pytest.raises(SnapshotValidationError, match="symbolic"):
        read_snapshot(link)


def test_oversized_files_are_rejected_before_parsing(tmp_path):
    path = put(tmp_path, None, raw=b"{" + b" " * 5000 + b"}")
    with pytest.raises(SnapshotLimitError):
        read_snapshot(path, max_bytes=1000)
    for bad in (0, -1, True, "5"):
        with pytest.raises(SnapshotLimitError):
            read_snapshot(path, max_bytes=bad)


def test_unknown_top_level_fields_are_rejected(tmp_path):
    data = base()
    data["command"] = ["rm", "-rf", "/"]
    with pytest.raises(SnapshotValidationError, match="unknown"):
        validate_snapshot_dict(sealed(data))


@pytest.mark.parametrize("field", sorted(REQUIRED_TOP_LEVEL_FIELDS - {"integrity"}))
def test_each_required_top_level_field_is_required(field):
    data = base()
    del data[field]
    with pytest.raises(SnapshotValidationError):
        validate_snapshot_dict(sealed(data))


@pytest.mark.parametrize(
    "section,field",
    [
        ("request", "method"),
        ("request", "url"),
        ("request", "headers"),
        ("response", "status_code"),
        ("failure", "type"),
        ("failure", "message"),
    ],
)
def test_nested_required_fields_are_required(section, field):
    data = base()
    data[section].pop(field, None)
    with pytest.raises(SnapshotValidationError):
        validate_snapshot_dict(sealed(data))


@pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None, [1]])
def test_schema_version_must_be_exactly_one(version):
    data = base()
    data["schema_version"] = version
    with pytest.raises(SnapshotValidationError):
        validate_snapshot_dict(sealed(data))


@pytest.mark.parametrize("fmt", ["", "snapshot", "REPLAY.SNAPSHOT", None, 1])
def test_format_must_match(fmt):
    data = base()
    data["format"] = fmt
    with pytest.raises(SnapshotValidationError):
        validate_snapshot_dict(sealed(data))


@pytest.mark.parametrize("field", ["snapshot_id", "captured_at"])
@pytest.mark.parametrize("value", ["", "   ", None, 5, [], {}])
def test_identity_fields_must_be_nonempty_strings(field, value):
    data = base()
    data[field] = value
    with pytest.raises(SnapshotValidationError):
        validate_snapshot_dict(sealed(data))


def test_deeply_nested_data_is_rejected():
    data = base()
    nested: object = "leaf"
    for _ in range(MAX_NESTING_DEPTH + 5):
        nested = {"k": nested}
    data["metadata"] = {"deep": nested}
    with pytest.raises(SnapshotValidationError, match="nesting"):
        validate_snapshot_dict(sealed(data))


def test_oversized_strings_and_collections_are_rejected():
    data = base()
    data["metadata"] = {"big": "x" * (MAX_STRING_LENGTH + 1)}
    with pytest.raises(SnapshotValidationError):
        validate_snapshot_dict(sealed(data))

    data = base()
    data["metadata"] = {"many": [0] * (MAX_COLLECTION_ITEMS + 1)}
    with pytest.raises(SnapshotValidationError):
        validate_snapshot_dict(sealed(data))


@pytest.mark.parametrize("value", [object(), {1, 2}, b"bytes", 1 + 2j])
def test_non_json_types_are_rejected(value):
    data = base()
    data["metadata"] = {"x": value}
    # Such values cannot even be hashed, so validate the structure directly.
    with pytest.raises(SnapshotValidationError):
        validate_snapshot_dict(data)


def test_tampering_with_any_content_breaks_integrity(tmp_path):
    for mutate in (
        lambda d: d["failure"].__setitem__("message", "edited"),
        lambda d: d["request"].__setitem__("url", "https://evil.test/"),
        lambda d: d["response"].__setitem__("status_code", 200),
        lambda d: d.__setitem__("captured_at", "2000-01-01T00:00:00+00:00"),
    ):
        data = base()
        mutate(data)
        with pytest.raises(SnapshotIntegrityError):
            read_snapshot(put(tmp_path, data))


def test_a_forged_digest_is_rejected(tmp_path):
    data = base()
    data["integrity"]["digest"] = "0" * 64
    with pytest.raises(SnapshotIntegrityError):
        read_snapshot(put(tmp_path, data))


def test_missing_integrity_block_is_rejected(tmp_path):
    data = base()
    del data["integrity"]
    with pytest.raises(ReplayError):
        read_snapshot(put(tmp_path, data))


def test_verify_false_skips_the_digest_but_not_the_structure(tmp_path):
    tampered = base()
    tampered["failure"]["message"] = "edited"
    assert read_snapshot(put(tmp_path, tampered), verify=False)

    broken = base()
    del broken["request"]
    with pytest.raises(SnapshotValidationError):
        read_snapshot(put(tmp_path, broken), verify=False)
