"""Decide which ReproductionStatus a replay earns, and why.

The rules are deliberately conservative: ``REPRODUCED`` needs the status
code *and* the failure type to agree; anything weaker is reported as
partial, and anything that stops Replay from observing the app is reported
as such instead of being guessed into "not reproduced".
"""

from __future__ import annotations

from dataclasses import dataclass, field

from replay.replay_engine.diagnostics import DiagnosticSeverity, ReplayDiagnostic
from replay.replay_engine.reproduction import (
    ComparisonCheck,
    ObservedException,
    ReplayObservation,
    ReproductionStatus,
)

# Failure types Replay assigns when the snapshot has no real exception name.
GENERIC_FAILURE_TYPES = frozenset({"HTTPFailure", "ApplicationException"})

_BUILTIN_EXTERNAL = frozenset(
    {
        "ConnectionError",
        "ConnectionRefusedError",
        "ConnectionResetError",
        "ConnectionAbortedError",
        "BrokenPipeError",
        "gaierror",
        "ReplayNetworkBlocked",
    }
)
_EXTERNAL_LIBRARIES = frozenset(
    {
        "httpx",
        "httpcore",
        "requests",
        "urllib3",
        "aiohttp",
        "redis",
        "psycopg",
        "psycopg2",
        "asyncpg",
        "pymongo",
        "sqlalchemy",
        "botocore",
        "grpc",
        "kafka",
        "pika",
        "aio_pika",
        "elasticsearch",
        "aiomysql",
        "pymysql",
        "motor",
    }
)
_EXTERNAL_NAME_HINTS = (
    "Connect",
    "Timeout",
    "OperationalError",
    "Unavailable",
    "NetworkError",
    "Disconnect",
)


@dataclass(frozen=True, slots=True)
class CapturedFacts:
    """What the snapshot says happened in production."""

    status: int
    failure_type: str
    failure_message: str
    route: str = ""
    capture_status: str = "complete"


@dataclass(frozen=True, slots=True)
class RequestFacts:
    """What Replay could not send exactly as captured."""

    redacted_fields: tuple[str, ...] = ()
    unreplayed_headers: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Classification:
    status: ReproductionStatus
    checks: tuple[ComparisonCheck, ...] = ()
    diagnostics: tuple[ReplayDiagnostic, ...] = field(default_factory=tuple)


def _diag(
    code: str,
    message: str,
    severity: DiagnosticSeverity = DiagnosticSeverity.INFO,
) -> ReplayDiagnostic:
    return ReplayDiagnostic(code=code, message=message, severity=severity)


def is_external_failure(exc: ObservedException) -> bool:
    """Whether an exception looks like an unreachable network service."""
    if exc.type in _BUILTIN_EXTERNAL:
        return True
    module = exc.qualified_type.split(".", 1)[0]
    return module in _EXTERNAL_LIBRARIES and any(hint in exc.type for hint in _EXTERNAL_NAME_HINTS)


def _effective_status(obs: ReplayObservation) -> int | None:
    """Status the client would see. An exception before any response
    was started is what a server would turn into a 500."""
    if obs.status_code is not None:
        return obs.status_code
    if obs.exception is not None:
        return 500
    return None


def classify(
    captured: CapturedFacts,
    request: RequestFacts,
    obs: ReplayObservation,
) -> Classification:
    """Classify a completed or aborted replay."""
    diags: list[ReplayDiagnostic] = []
    exc = obs.exception
    replay_status = _effective_status(obs)

    if request.redacted_fields:
        diags.append(
            _diag(
                "REDACTED_INPUT_REPLAYED",
                f"{len(request.redacted_fields)} redacted value(s) were sent as "
                "the placeholder text: " + ", ".join(request.redacted_fields[:8]),
                DiagnosticSeverity.WARNING,
            )
        )
    if request.unreplayed_headers:
        diags.append(
            _diag(
                "CREDENTIALS_NOT_REPLAYED",
                "Not sent (credentials are never stored or replayed): "
                + ", ".join(request.unreplayed_headers),
            )
        )

    checks: list[ComparisonCheck] = [
        ComparisonCheck(
            "status_code",
            None if replay_status is None else replay_status == captured.status,
            str(captured.status),
            "no response" if replay_status is None else str(replay_status),
        )
    ]
    generic = captured.failure_type in GENERIC_FAILURE_TYPES
    if generic:
        checks.append(
            ComparisonCheck(
                "failure_type",
                None if exc is None else False,
                "unknown (status-only capture)",
                exc.type if exc else "no exception",
            )
        )
        # With no captured exception, "no exception" is the matching case.
        if exc is None:
            checks[-1] = ComparisonCheck(
                "failure_type", True, "no exception (status-only capture)", "no exception"
            )
    else:
        checks.append(
            ComparisonCheck(
                "failure_type",
                exc.type == captured.failure_type if exc else False,
                captured.failure_type,
                exc.type if exc else "no exception",
            )
        )
        if exc is not None and exc.type == captured.failure_type:
            same = exc.message.strip() == captured.failure_message.strip()
            checks.append(
                ComparisonCheck(
                    "failure_message",
                    same,
                    captured.failure_message[:200],
                    exc.message[:200],
                )
            )
            if not same:
                diags.append(
                    _diag(
                        "MESSAGE_DIFFERS",
                        "The exception type matches but its message differs. "
                        "Messages often hold ids or timestamps, so this alone "
                        "does not change the status.",
                    )
                )

    # 1. Guards: Replay itself stopped something.
    kinds = {v.kind for v in obs.violations}
    if "subprocess" in kinds:
        diags.append(
            _diag(
                "SUBPROCESS_BLOCKED",
                "The app tried to start a process, which is blocked during "
                "replay (execution.allow_subprocesses = false).",
                DiagnosticSeverity.ERROR,
            )
        )
        return Classification(ReproductionStatus.SECURITY_RESTRICTION, tuple(checks), tuple(diags))
    if "network" in kinds:
        first = next(v for v in obs.violations if v.kind == "network")
        diags.append(
            _diag(
                "NETWORK_BLOCKED",
                f"The app tried to use the network ({first.detail}). Network "
                "access is off during replay (execution.allow_network = false).",
                DiagnosticSeverity.ERROR,
            )
        )
        return Classification(
            ReproductionStatus.EXTERNAL_DEPENDENCY_UNAVAILABLE, tuple(checks), tuple(diags)
        )

    # 2. The replay did not finish.
    if obs.timed_out:
        diags.append(
            _diag(
                "REPLAY_TIMED_OUT",
                f"The app did not finish within {obs.duration_seconds:.1f}s. "
                "No conclusion can be drawn.",
                DiagnosticSeverity.ERROR,
            )
        )
        if obs.worker_still_running:
            diags.append(
                _diag(
                    "WORKER_STILL_RUNNING",
                    "The request handler is still running in a background "
                    "thread (blocking code cannot be interrupted). Treat this "
                    "process as tainted and start a new one.",
                    DiagnosticSeverity.WARNING,
                )
            )
        return Classification(
            ReproductionStatus.INSUFFICIENT_INFORMATION, tuple(checks), tuple(diags)
        )

    same_type = exc is not None and exc.type == captured.failure_type

    # 3. Environment: the app here is not the app that failed.
    if (
        exc is not None
        and not same_type
        and exc.type
        in {
            "ImportError",
            "ModuleNotFoundError",
        }
    ):
        diags.append(
            _diag(
                "DEPENDENCY_MISSING",
                f"The app raised {exc.type}: {exc.message}. A package it "
                "needs is not installed in this environment.",
                DiagnosticSeverity.ERROR,
            )
        )
        return Classification(ReproductionStatus.ENVIRONMENT_MISMATCH, tuple(checks), tuple(diags))

    if replay_status in (404, 405) and captured.status not in (404, 405):
        diags.append(
            _diag(
                "ROUTE_NOT_FOUND",
                f"The app answered {replay_status} for a request that was "
                f"served by route {captured.route or 'unknown'!r} when captured. "
                "Check that --app points at the same application and version.",
                DiagnosticSeverity.ERROR,
            )
        )
        return Classification(ReproductionStatus.ENVIRONMENT_MISMATCH, tuple(checks), tuple(diags))

    # 4. Credentials were withheld and the app now refuses the request.
    if (
        replay_status in (401, 403)
        and captured.status not in (401, 403)
        and (request.unreplayed_headers or request.redacted_fields)
    ):
        diags.append(
            _diag(
                "AUTHENTICATION_REQUIRED",
                f"The app answered {replay_status}. The captured request was "
                "authenticated, but credentials are never stored or replayed, "
                "so this request cannot be reproduced as is.",
                DiagnosticSeverity.ERROR,
            )
        )
        return Classification(ReproductionStatus.SECURITY_RESTRICTION, tuple(checks), tuple(diags))

    # 5. A different external failure.
    if exc is not None and not same_type and is_external_failure(exc):
        diags.append(
            _diag(
                "EXTERNAL_DEPENDENCY_FAILED",
                f"The app raised {exc.type}: {exc.message}. It looks like a "
                "service the app depends on is not reachable from here.",
                DiagnosticSeverity.ERROR,
            )
        )
        return Classification(
            ReproductionStatus.EXTERNAL_DEPENDENCY_UNAVAILABLE, tuple(checks), tuple(diags)
        )

    if replay_status is None:
        diags.append(
            _diag(
                "NO_RESPONSE",
                "The app returned without sending a response or raising.",
                DiagnosticSeverity.ERROR,
            )
        )
        return Classification(
            ReproductionStatus.INSUFFICIENT_INFORMATION, tuple(checks), tuple(diags)
        )

    status_match = replay_status == captured.status

    # 6. Compare behaviour.
    if generic:
        if status_match and exc is None:
            result = ReproductionStatus.REPRODUCED
        elif status_match or (exc is not None and replay_status >= 500):
            result = ReproductionStatus.PARTIALLY_REPRODUCED
        else:
            result = ReproductionStatus.NOT_REPRODUCED
    elif same_type and status_match:
        result = ReproductionStatus.REPRODUCED
    elif same_type:
        diags.append(
            _diag(
                "STATUS_DIFFERS",
                f"The same exception was raised, but the status was "
                f"{replay_status} instead of {captured.status}.",
                DiagnosticSeverity.WARNING,
            )
        )
        result = ReproductionStatus.PARTIALLY_REPRODUCED
    elif exc is not None and status_match:
        diags.append(
            _diag(
                "DIFFERENT_EXCEPTION",
                f"The app failed with {exc.type} instead of "
                f"{captured.failure_type}. It is a different failure.",
                DiagnosticSeverity.WARNING,
            )
        )
        result = ReproductionStatus.PARTIALLY_REPRODUCED
    elif exc is None and status_match and captured.status >= 500:
        diags.append(
            _diag(
                "STATUS_ONLY_MATCH",
                "The status matches but no exception was observed, so the "
                "cause could not be confirmed (the app may handle errors "
                "itself).",
                DiagnosticSeverity.WARNING,
            )
        )
        result = ReproductionStatus.PARTIALLY_REPRODUCED
    else:
        result = ReproductionStatus.NOT_REPRODUCED

    if result is ReproductionStatus.NOT_REPRODUCED and exc is not None:
        diags.append(
            _diag(
                "DIFFERENT_EXCEPTION",
                f"The app failed with {exc.type} (status {replay_status}), "
                f"not with the captured {captured.failure_type}.",
                DiagnosticSeverity.WARNING,
            )
        )

    if result is ReproductionStatus.NOT_REPRODUCED:
        diags.append(
            _diag(
                "FAILURE_ABSENT",
                f"The replay returned {replay_status} without the captured "
                f"{captured.failure_type}. If you changed the code since the "
                "capture, the bug may be fixed.",
            )
        )

    return Classification(result, tuple(checks), tuple(diags))
