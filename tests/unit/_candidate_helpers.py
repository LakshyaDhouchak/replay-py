"""Shared builders for the candidate lifecycle tests (no pytest plugins)."""

from __future__ import annotations

from typing import Any

from replay.config.models import StorageConfig
from replay.generators import GeneratorOptions, PytestGenerator
from replay.generators.expectation import ExpectedBehavior
from replay.generators.store import CandidateStore
from replay.review.approval import approve_candidate
from replay.review.audit import AuditLog


def snapshot(
    snapshot_id: str = "snap-1",
    path: str = "/orders",
    status: int = 500,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "format": "replay.snapshot",
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "captured_at": "2026-12-05T10:00:00+00:00",
        "request": {
            "method": "POST",
            "url": f"https://example.test{path}",
            "headers": [["content-type", "application/json"]],
            "query": [],
            "body": body or {"kind": "json", "value": {"item": "book"}},
        },
        "response": {"status_code": status, "headers": [], "body": None},
        "failure": {"type": "X", "message": "m", "traceback": "tb"},
        "metadata": {},
    }


def json_body(value: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "json", "value": value}


_DEFAULT_EXPECTED = ExpectedBehavior(422)


class Workspace:
    """Stores, audit log and project root under one temporary directory."""

    def __init__(self, tmp_path: Any) -> None:
        self.storage = StorageConfig(directory=tmp_path / ".replay")
        self.store = CandidateStore(self.storage)
        self.audit = AuditLog(self.storage)
        self.project = tmp_path / "project"
        self.project.mkdir()

    def add(
        self,
        snap: dict[str, Any] | None = None,
        *,
        expected: ExpectedBehavior | None = _DEFAULT_EXPECTED,
        boundary: bool = False,
        app: str = "m.x:app",
    ):
        candidate = PytestGenerator().generate(
            snap or snapshot(),
            GeneratorOptions(app_target=app, expected=expected, boundary_cases=boundary),
        )
        self.store.save(candidate)
        return candidate

    def approve(self, candidate: Any, **kwargs: Any):
        return approve_candidate(
            self.store,
            candidate.test_name,
            reviewer="alice",
            project_root=self.project,
            audit=self.audit,
            **kwargs,
        )
