"""Bounded child-process runner shared by native backends.

Captures stdout/stderr with a combined byte cap, enforces a wall-clock
deadline, and tears the whole process tree down on timeout or overflow.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import BinaryIO

_CHUNK = 8192


@dataclass(frozen=True, slots=True)
class BoundedRun:
    returncode: int
    stdout: bytes
    stderr: bytes
    duration_seconds: float


class OutputLimitError(RuntimeError):
    """Combined output exceeded the configured limit."""


def kill_process_group(pid: int) -> None:
    """SIGKILL the process group led by ``pid`` (best effort, idempotent)."""
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _drain(
    stream: BinaryIO,
    mine: bytearray,
    other: bytearray,
    limit: int,
    lock: threading.Lock,
    overflow: threading.Event,
) -> None:
    try:
        while True:
            chunk = stream.read(_CHUNK)
            if not chunk:
                return
            with lock:
                room = limit - len(mine) - len(other)
                if room > 0:
                    mine.extend(chunk[:room])
                if len(chunk) > room:
                    overflow.set()
    except (OSError, ValueError):
        return


def run_bounded(
    process: subprocess.Popen[bytes],
    *,
    timeout_seconds: float,
    max_output_bytes: int,
    kill_tree: Callable[[], None],
    on_started: Callable[[], None] | None = None,
) -> BoundedRun:
    """Wait for ``process`` under a deadline and output cap.

    ``kill_tree`` must terminate every descendant; it is always invoked before
    returning an error, and the caller invokes it again during cleanup.
    Raises ``TimeoutError`` or ``OutputLimitError``.
    """
    assert process.stdout is not None and process.stderr is not None
    out, err = bytearray(), bytearray()
    lock, overflow = threading.Lock(), threading.Event()
    started = time.monotonic()
    readers = [
        threading.Thread(
            target=_drain,
            args=(process.stdout, out, err, max_output_bytes, lock, overflow),
            daemon=True,
        ),
        threading.Thread(
            target=_drain,
            args=(process.stderr, err, out, max_output_bytes, lock, overflow),
            daemon=True,
        ),
    ]
    for reader in readers:
        reader.start()
    if on_started is not None:
        on_started()

    deadline = started + timeout_seconds
    try:
        while process.poll() is None:
            if overflow.is_set():
                kill_tree()
                raise OutputLimitError("Replay output exceeded the configured limit")
            if time.monotonic() >= deadline:
                kill_tree()
                raise TimeoutError("Replay execution exceeded its time limit")
            time.sleep(0.01)
        # The launcher exited; make sure nothing it started outlives it.
        kill_tree()
        for reader in readers:
            reader.join(timeout=2)
        if any(reader.is_alive() for reader in readers):
            raise RuntimeError("Sandbox output streams did not close")
        if overflow.is_set():
            raise OutputLimitError("Replay output exceeded the configured limit")
        return BoundedRun(
            returncode=process.returncode,
            stdout=bytes(out),
            stderr=bytes(err),
            duration_seconds=time.monotonic() - started,
        )
    finally:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            kill_tree()
            process.wait()
        for stream in (process.stdout, process.stderr):
            try:
                stream.close()
            except OSError:
                pass
        for reader in readers:
            reader.join(timeout=2)
