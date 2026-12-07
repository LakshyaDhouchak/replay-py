"""Pytest regression test generator."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from replay.exceptions import GenerationError, ReplayError
from replay.generators.assumptions import derive_assumptions
from replay.generators.base import (
    GENERATOR_VERSION,
    GeneratorOptions,
    RegressionGenerator,
)
from replay.generators.boundaries import derive_boundary_cases
from replay.generators.candidate import RegressionCandidate
from replay.generators.confidence import assess_confidence
from replay.generators.evidence import collect_evidence
from replay.generators.templates import render_pytest_source
from replay.generators.validation import validate_generated_source
from replay.replay_engine.request_builder import build_replay_request

_NON_IDENTIFIER = re.compile(r"[^a-z0-9]+")


def _test_name(snapshot_id: str) -> str:
    """Unique, valid identifier derived from the snapshot ID."""
    cleaned = _NON_IDENTIFIER.sub("_", snapshot_id.lower()).strip("_")[:48]
    digest = hashlib.sha256(snapshot_id.encode("utf-8")).hexdigest()[:8]
    return f"test_replay_{cleaned}_{digest}" if cleaned else (f"test_replay_{digest}")


def _request_path(url: str) -> str:
    path = urlsplit(url).path or "/"
    return path if path.startswith("/") else "/" + path


def _fingerprint(
    method: str,
    path: str,
    query: Any,
    headers: Any,
    body_kind: str,
    body: Any,
) -> str:
    """Hash of what the test sends; equal requests give equal values."""
    canonical = json.dumps(
        [
            method,
            path,
            [list(p) for p in query],
            sorted([list(p) for p in headers]),
            body_kind,
            body,
        ],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PytestGenerator(RegressionGenerator):
    """Generate a Starlette/FastAPI-style pytest regression test."""

    name = "pytest"

    def generate(
        self,
        snapshot: Mapping[str, Any],
        options: GeneratorOptions | None = None,
    ) -> RegressionCandidate:
        opts = options or GeneratorOptions()

        try:
            request = build_replay_request(snapshot)
        except (ReplayError, ValueError, TypeError) as exc:
            raise GenerationError(
                "snapshot could not be safely reconstructed for generation"
            ) from exc

        snapshot_id = snapshot["snapshot_id"]
        status = snapshot["response"]["status_code"]

        # Headers carrying the redaction marker are dropped, not replayed.
        headers = tuple(
            (name, value) for name, value in request.headers if opts.redact_replacement not in value
        )
        redacted_header_count = len(request.headers) - len(headers)

        test_name = _test_name(snapshot_id)

        expected = opts.expected
        boundary_cases = (
            derive_boundary_cases(request) if opts.boundary_cases and expected is not None else ()
        )

        source = render_pytest_source(
            snapshot_id=snapshot_id,
            test_name=test_name,
            method=request.method,
            path=_request_path(request.url),
            query=request.query,
            headers=headers,
            body_kind=request.body_kind,
            body=request.body if request.body_replayable else None,
            captured_status=status,
            app_target=opts.app_target,
            expected_status=expected.status_code if expected else None,
            expected_json_keys=expected.json_keys if expected else (),
            boundary_values=tuple((case.field, case.value) for case in boundary_cases),
        )

        validate_generated_source(
            source,
            max_bytes=opts.max_source_bytes,
            require_expectation=expected is not None,
        )

        assumptions = derive_assumptions(
            snapshot,
            request,
            opts,
            redacted_header_count=redacted_header_count,
            boundary_cases=boundary_cases,
        )
        evidence = collect_evidence(snapshot, request, boundary_cases)
        confidence = assess_confidence(
            assumptions,
            status_code=status,
            has_traceback=bool(snapshot["failure"].get("traceback")),
            app_target_known=opts.app_target is not None,
            expectation_confirmed=expected is not None,
        )

        return RegressionCandidate(
            snapshot_id=snapshot_id,
            test_name=test_name,
            filename=f"{test_name}.py",
            source=source,
            confidence=confidence,
            assumptions=assumptions,
            evidence=evidence,
            generator=self.name,
            generator_version=GENERATOR_VERSION,
            request_fingerprint=_fingerprint(
                request.method,
                _request_path(request.url),
                request.query,
                headers,
                request.body_kind,
                request.body if request.body_replayable else None,
            ),
            expected=expected,
            boundary_cases=boundary_cases,
        )
