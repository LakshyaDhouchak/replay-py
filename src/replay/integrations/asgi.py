"""Framework-independent ASGI integration for Replay."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from replay.capture.context_middleware import ReplayContextMiddleware
from replay.capture.middleware import ReplayCaptureMiddleware
from replay.capture.recorder import SnapshotRecorder
from replay.config.models import ReplayConfig
from replay.sdk.configure import get_config

Recorder = Callable[[dict[str, Any]], Any]


def instrument_asgi(
    app: Any,
    recorder: Recorder | None = None,
    *,
    config: ReplayConfig | None = None,
) -> Any:
    """Instrument an ASGI application with Replay.

    If no recorder is supplied, captured failures are persisted locally
    using the configured Replay storage directory. Without ``config``,
    the settings given to ``replay.sdk.configure()`` are used (defaults
    if it was never called). While ``replay run`` is running the tests
    (``REPLAY_RUN=1``) the app is returned unwrapped.
    """
    # `replay run` sets REPLAY_RUN=1 for the test process. Approved
    # regression tests exercise the app on purpose, so capturing their
    # failures would only fill the snapshot store with duplicates.
    if os.environ.get("REPLAY_RUN") == "1":
        return app

    resolved_config = config if config is not None else get_config()

    selected_recorder = (
        recorder if recorder is not None else SnapshotRecorder.from_config(resolved_config)
    )

    capture_app = ReplayCaptureMiddleware.from_config(
        app,
        selected_recorder,
        config=resolved_config,
    )

    return ReplayContextMiddleware(capture_app)
