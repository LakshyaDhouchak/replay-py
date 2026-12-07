"""Reproduce a captured failure by replaying its request in-process."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from replay.config.models import ReplayConfig
from replay.constants import __version__
from replay.exceptions import ReplayError
from replay.privacy.redactor import Redactor
from replay.replay_engine.app_loader import AppImportError, load_app
from replay.replay_engine.asgi_runner import AsgiRequest, run_request, to_asgi_request
from replay.replay_engine.diagnostics import DiagnosticSeverity, ReplayDiagnostic
from replay.replay_engine.reproduction import (
    ComparisonCheck,
    ReproductionResult,
    ReproductionStatus,
)
from replay.replay_engine.reproduction_classifier import (
    CapturedFacts,
    RequestFacts,
    classify,
)
from replay.replay_engine.request_builder import ReplayRequest, build_replay_request
from replay.snapshots.storage import SnapshotStore
from replay.utils.git import read_git_revision
from replay.utils.text import safe_text

# Headers Replay never sends back: credentials are not stored in the clear,
# and replaying them would be unsafe.
_CREDENTIAL_HEADERS = ("authorization", "proxy-authorization", "cookie")

# Hard ceiling for one replay, whatever the configuration says.
MAX_TIMEOUT_SECONDS = 300.0


def _find_redactions(value: Any, marker: str, path: str, found: list[str]) -> None:
    if isinstance(value, str):
        if value == marker:
            found.append(path)
    elif isinstance(value, dict):
        for key, item in value.items():
            _find_redactions(item, marker, f"{path}.{key}", found)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _find_redactions(item, marker, f"{path}[{index}]", found)


def _blocked(
    snapshot_id: str,
    status: ReproductionStatus,
    code: str,
    message: str,
    *,
    request_line: str = "",
    severity: DiagnosticSeverity = DiagnosticSeverity.ERROR,
    app_target: str = "",
    environment: dict[str, str] | None = None,
    captured: CapturedFacts | None = None,
    limitations: tuple[str, ...] = (),
) -> ReproductionResult:
    """A result for a replay that was stopped before the app ran."""
    return ReproductionResult(
        snapshot_id=snapshot_id,
        status=status,
        started_at=datetime.now(UTC).isoformat(),
        duration_seconds=0.0,
        app_target=app_target,
        request_line=request_line,
        captured_status=captured.status if captured else None,
        captured_failure_type=captured.failure_type if captured else "",
        captured_failure_message=captured.failure_message if captured else "",
        diagnostics=(ReplayDiagnostic(code=code, message=message, severity=severity),),
        limitations=limitations,
        environment=environment or {},
    )


class Reproducer:
    """Replays a snapshot's request against an ASGI app and classifies it."""

    def __init__(
        self,
        store: SnapshotStore,
        config: ReplayConfig,
        *,
        project_root: Path | None = None,
        app_loader: Callable[..., Any] = load_app,
    ) -> None:
        self._store = store
        self._config = config
        self._root = project_root
        self._load_app = app_loader

    # -- helpers ---------------------------------------------------------

    def _environment(self, metadata: dict[str, Any]) -> dict[str, str]:
        app = self._config.app
        return {
            "python": ".".join(str(p) for p in sys.version_info[:3]),
            "replay": __version__,
            "captured_environment": str(metadata.get("environment", "")),
            "captured_app_version": str(metadata.get("app_version", "")),
            "captured_git_revision": str(metadata.get("git_revision", ""))[:40],
            "current_environment": app.environment,
            "current_app_version": app.version,
            "current_git_revision": (app.git_revision or read_git_revision() or "")[:40],
        }

    @staticmethod
    def _environment_notes(env: dict[str, str]) -> list[ReplayDiagnostic]:
        notes: list[ReplayDiagnostic] = []
        pairs = (
            ("environment", "captured_environment", "current_environment", "ENVIRONMENT_DIFFERS"),
            ("app version", "captured_app_version", "current_app_version", "APP_VERSION_DIFFERS"),
            (
                "git revision",
                "captured_git_revision",
                "current_git_revision",
                "CODE_REVISION_DIFFERS",
            ),
        )
        for label, then, now, code in pairs:
            if env[then] and env[now] and env[then] != env[now]:
                notes.append(
                    ReplayDiagnostic(
                        code=code,
                        message=f"The {label} was {env[then]!r} when captured and "
                        f"is {env[now]!r} now.",
                        severity=DiagnosticSeverity.INFO,
                    )
                )
        return notes

    def _request_facts(self, snapshot: dict[str, Any], request: ReplayRequest) -> RequestFacts:
        """Record what could not be sent as captured: redacted values and
        withheld credentials."""
        marker = self._config.privacy.redact_replacement
        raw = snapshot["request"]
        redacted: list[str] = []

        body = raw.get("body")
        if isinstance(body, dict) and body.get("kind") == "json":
            _find_redactions(body.get("value"), marker, "body", redacted)
        for name, value in raw["query"]:
            if value == marker:
                redacted.append(f"query.{name}")

        withheld: list[str] = []
        for name, value in raw["headers"]:
            lowered = name.lower()
            if lowered in _CREDENTIAL_HEADERS:
                withheld.append(lowered)
            elif value == marker:
                withheld.append(lowered)
                redacted.append(f"header.{lowered}")

        return RequestFacts(
            redacted_fields=tuple(redacted),
            unreplayed_headers=tuple(dict.fromkeys(withheld)),
            limitations=request.limitations,
        )

    @staticmethod
    def _drop_placeholder_headers(request: AsgiRequest, marker: str) -> AsgiRequest:
        kept = tuple((n, v) for n, v in request.headers if v.decode("latin-1") != marker)
        if len(kept) == len(request.headers):
            return request
        return AsgiRequest(
            method=request.method,
            path=request.path,
            raw_path=request.raw_path,
            query_string=request.query_string,
            headers=kept,
            body=request.body,
            host=request.host,
            scheme=request.scheme,
            port=request.port,
        )

    # -- main entry point ---------------------------------------------------

    def reproduce(
        self,
        snapshot_id: str,
        *,
        app: Any = None,
        app_target: str = "",
        timeout_seconds: float | None = None,
    ) -> ReproductionResult:
        """Replay a stored snapshot and classify what happened.

        Raises ``ReplayError`` only when the snapshot itself cannot be
        trusted (missing, corrupt, tampered). Every other situation is a
        classified result.
        """
        snapshot: dict[str, Any] = dict(self._store.load(snapshot_id))
        if snapshot.get("snapshot_id") != snapshot_id:
            raise ReplayError("snapshot identity does not match the requested ID")

        metadata = snapshot.get("metadata") or {}
        failure = snapshot["failure"]
        response = snapshot["response"]
        captured = CapturedFacts(
            status=int(response["status_code"]),
            failure_type=str(failure["type"]),
            failure_message=safe_text(failure["message"])[:2000],
            route=str(metadata.get("route", "")),
            capture_status=str(metadata.get("capture_status", "complete")),
        )
        env = self._environment(metadata)
        notes = self._environment_notes(env)

        def stop(
            status: ReproductionStatus, code: str, message: str, **kw: Any
        ) -> ReproductionResult:
            result = _blocked(
                snapshot_id,
                status,
                code,
                message,
                app_target=app_target,
                environment=env,
                captured=captured,
                **kw,
            )
            return _with_notes(result, notes)

        # Rebuild the request. A request that fails validation is unsafe to send.
        try:
            request = build_replay_request(snapshot)
        except ValueError as exc:
            return stop(
                ReproductionStatus.SECURITY_RESTRICTION,
                "REQUEST_REFUSED",
                f"The captured request was refused: {safe_text(exc)}",
            )

        path = urlsplit(request.url).path or "/"
        request_line = f"{request.method} {path}"

        if request.body_kind != "empty" and not request.body_replayable:
            return stop(
                ReproductionStatus.INSUFFICIENT_INFORMATION,
                "BODY_NOT_REPLAYABLE",
                "The request body cannot be rebuilt ("
                + "; ".join(request.limitations)
                + "). Replaying without it would not be the same request.",
                request_line=request_line,
                limitations=request.limitations,
            )

        # Load the application.
        if app is None:
            if not app_target:
                return stop(
                    ReproductionStatus.INSUFFICIENT_INFORMATION,
                    "NO_APP",
                    "No application to replay against. Pass --app MODULE:ATTRIBUTE.",
                    request_line=request_line,
                )
            try:
                app = self._load_app(app_target, project_root=self._root)
            except AppImportError as exc:
                return stop(
                    ReproductionStatus.ENVIRONMENT_MISMATCH,
                    "APP_IMPORT_FAILED",
                    safe_text(exc),
                    request_line=request_line,
                )
            except ReplayError as exc:
                return stop(
                    ReproductionStatus.INSUFFICIENT_INFORMATION,
                    "APP_TARGET_INVALID",
                    safe_text(exc),
                    request_line=request_line,
                )

        facts = self._request_facts(snapshot, request)
        asgi_request = self._drop_placeholder_headers(
            to_asgi_request(request), self._config.privacy.redact_replacement
        )

        execution = self._config.execution
        timeout = min(
            timeout_seconds if timeout_seconds is not None else execution.timeout_seconds,
            MAX_TIMEOUT_SECONDS,
        )
        if timeout <= 0:
            raise ReplayError("timeout must be positive")

        observation = run_request(
            app,
            asgi_request,
            timeout_seconds=timeout,
            max_response_bytes=execution.max_output_bytes,
            allow_network=execution.allow_network,
            allow_subprocesses=execution.allow_subprocesses,
        )
        if observation.exception is not None:
            # The app's own error text can carry secrets; scrub it before it
            # reaches a report or the terminal.
            redactor = Redactor(self._config.privacy)
            observation = replace(
                observation,
                exception=replace(
                    observation.exception,
                    message=redactor.secrets(observation.exception.message),
                ),
            )
        outcome = classify(captured, facts, observation)

        diagnostics = list(outcome.diagnostics) + notes
        if facts.limitations:
            diagnostics.append(
                ReplayDiagnostic(
                    code="REQUEST_LIMITATIONS",
                    message="; ".join(facts.limitations),
                    severity=DiagnosticSeverity.WARNING,
                )
            )
        if captured.capture_status != "complete":
            diagnostics.append(
                ReplayDiagnostic(
                    code="CAPTURE_INCOMPLETE",
                    message=f"The capture status was {captured.capture_status!r}, "
                    "so some captured evidence may be missing.",
                    severity=DiagnosticSeverity.WARNING,
                )
            )

        seen = observation.exception
        return ReproductionResult(
            snapshot_id=snapshot_id,
            status=outcome.status,
            started_at=datetime.now(UTC).isoformat(),
            duration_seconds=observation.duration_seconds,
            app_target=app_target,
            request_line=request_line,
            captured_status=captured.status,
            captured_failure_type=captured.failure_type,
            captured_failure_message=captured.failure_message,
            replayed_status=observation.status_code
            if observation.status_code is not None
            else (500 if seen is not None else None),
            replayed_exception_type=seen.type if seen else "",
            replayed_exception_message=seen.message if seen else "",
            replayed_exception_origin=seen.origin if seen else "",
            timed_out=observation.timed_out,
            checks=outcome.checks,
            diagnostics=tuple(diagnostics),
            redacted_fields=facts.redacted_fields,
            unreplayed_headers=facts.unreplayed_headers,
            limitations=facts.limitations,
            environment=env,
        )


def _with_notes(result: ReproductionResult, notes: list[ReplayDiagnostic]) -> ReproductionResult:
    if not notes:
        return result
    return replace(result, diagnostics=result.diagnostics + tuple(notes))


__all__ = ["ComparisonCheck", "Reproducer"]
