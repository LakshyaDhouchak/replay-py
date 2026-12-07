"""Best-effort guards active while the application handles a replay.

These guards stop *accidental* side effects (a replay talking to a real
payment API, or starting a process). They run inside the same Python process
as the application, so they are NOT a security boundary: code that is
actively hostile can undo them. Hard isolation is the job of the sandbox
backends.
"""

from __future__ import annotations

import os
import socket
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from replay.replay_engine.reproduction import GuardViolation


class ReplayNetworkBlocked(ConnectionError):
    """Raised when the application tries to open a network connection."""


class ReplaySubprocessBlocked(PermissionError):
    """Raised when the application tries to start a process."""


class GuardRecorder:
    """Collects every operation the guards refused."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[GuardViolation] = []

    def add(self, kind: str, detail: str) -> None:
        with self._lock:
            self._items.append(GuardViolation(kind=kind, detail=detail[:200]))

    @property
    def violations(self) -> tuple[GuardViolation, ...]:
        with self._lock:
            return tuple(self._items)


_PATCH_LOCK = threading.RLock()


def _describe_address(address: Any) -> str:
    if isinstance(address, tuple) and address:
        host = str(address[0])
        port = f":{address[1]}" if len(address) > 1 else ""
        return f"{host}{port}"
    return type(address).__name__


@contextmanager
def replay_guards(
    *,
    allow_network: bool,
    allow_subprocesses: bool,
    recorder: GuardRecorder,
) -> Iterator[None]:
    """Block network and process creation unless explicitly allowed."""
    saved: list[tuple[Any, str, Any]] = []

    def patch(owner: Any, name: str, replacement: Any) -> None:
        saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, replacement)

    with _PATCH_LOCK:
        try:
            if not allow_network:

                def blocked_connect(self: Any, address: Any, *a: Any, **k: Any) -> Any:
                    detail = f"connect to {_describe_address(address)}"
                    recorder.add("network", detail)
                    raise ReplayNetworkBlocked(f"network access blocked: {detail}")

                def blocked_create(address: Any, *a: Any, **k: Any) -> Any:
                    detail = f"connect to {_describe_address(address)}"
                    recorder.add("network", detail)
                    raise ReplayNetworkBlocked(f"network access blocked: {detail}")

                def blocked_lookup(host: Any, *a: Any, **k: Any) -> Any:
                    detail = f"DNS lookup of {host!r}"
                    recorder.add("network", detail)
                    raise ReplayNetworkBlocked(f"network access blocked: {detail}")

                patch(socket.socket, "connect", blocked_connect)
                patch(socket.socket, "connect_ex", blocked_connect)
                patch(socket, "create_connection", blocked_create)
                patch(socket, "getaddrinfo", blocked_lookup)
                patch(socket, "gethostbyname", blocked_lookup)

            if not allow_subprocesses:

                def blocked_process(*a: Any, **k: Any) -> Any:
                    recorder.add("subprocess", "attempt to start a process")
                    raise ReplaySubprocessBlocked("starting processes is blocked")

                def blocked_popen_init(self: Any, *a: Any, **k: Any) -> None:
                    blocked_process()

                patch(subprocess.Popen, "__init__", blocked_popen_init)
                for name in ("system", "fork", "posix_spawn", "posix_spawnp"):
                    if hasattr(os, name):
                        patch(os, name, blocked_process)

            yield
        finally:
            for owner, name, original in reversed(saved):
                setattr(owner, name, original)
