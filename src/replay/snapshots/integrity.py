"""Snapshot content integrity helpers."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from typing import Any

from replay.exceptions import SnapshotIntegrityError

INTEGRITY_ALGORITHM = "sha256"


def canonical_json_bytes(data: Mapping[str, Any]) -> bytes:
    """Serialize data deterministically for integrity hashing."""
    try:
        return json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise SnapshotIntegrityError(
            "snapshot cannot be serialized for integrity verification"
        ) from exc


def calculate_integrity(data: Mapping[str, Any]) -> str:
    """Calculate the SHA-256 digest, excluding any existing integrity field."""
    payload = dict(data)
    payload.pop("integrity", None)

    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def add_integrity(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a copy of snapshot data with its integrity record added."""
    result = dict(data)
    result.pop("integrity", None)

    result["integrity"] = {
        "algorithm": INTEGRITY_ALGORITHM,
        "digest": calculate_integrity(result),
    }

    return result


def verify_integrity(data: Mapping[str, Any]) -> bool:
    """Verify a snapshot's integrity record."""
    integrity = data.get("integrity")

    if not isinstance(integrity, Mapping):
        raise SnapshotIntegrityError("snapshot has no integrity record")

    algorithm = integrity.get("algorithm")
    digest = integrity.get("digest")

    if algorithm != INTEGRITY_ALGORITHM:
        raise SnapshotIntegrityError(f"unsupported integrity algorithm: {algorithm!r}")

    if not isinstance(digest, str) or len(digest) != 64:
        raise SnapshotIntegrityError("invalid integrity digest")

    expected = calculate_integrity(data)

    if not hmac.compare_digest(digest, expected):
        raise SnapshotIntegrityError("snapshot integrity check failed")

    return True
