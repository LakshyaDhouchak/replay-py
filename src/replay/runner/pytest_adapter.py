"""Run pytest as a subprocess and read its structured results."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from replay.runner.results import TestOutcome

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_MAX_JUNIT_BYTES = 5_000_000
_MAX_MESSAGE = 500
_CHUNK = 8192


@dataclass(frozen=True, slots=True)
class ProcessResult:
    returncode: int | None
    stdout: bytes
    stderr: bytes
    timed_out: bool
    truncated: bool
    duration_seconds: float


def build_command(
    files: Sequence[str],
    junit_path: Path,
    project_root: Path,
) -> list[str]:
    """pytest command line. Files come after ``--`` so they can't be flags."""
    return [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "-o",
        "addopts=",
        "-q",
        "--tb=short",
        f"--junitxml={junit_path}",
        f"--rootdir={project_root}",
        "--",
        *files,
    ]


def _drain(
    stream: IO[bytes] | None,
    sink: bytearray,
    limit: int,
    lock: threading.Lock,
    overflow: threading.Event,
    other: bytearray,
) -> None:
    if stream is None:
        return
    try:
        while chunk := stream.read(_CHUNK):
            with lock:
                room = limit - len(sink) - len(other)
                if room > 0:
                    sink.extend(chunk[:room])
                if len(chunk) > room:
                    overflow.set()
    except OSError:
        return


def run_process(
    command: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    timeout: float,
    max_output_bytes: int,
) -> ProcessResult:
    """Run without a shell, bounded in time and output."""
    start = time.monotonic()
    process = subprocess.Popen(
        list(command),
        cwd=cwd,
        env=dict(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        start_new_session=(os.name == "posix"),
    )

    out, err = bytearray(), bytearray()
    lock, overflow = threading.Lock(), threading.Event()
    readers = [
        threading.Thread(
            target=_drain,
            args=(process.stdout, out, max_output_bytes, lock, overflow, err),
            daemon=True,
        ),
        threading.Thread(
            target=_drain,
            args=(process.stderr, err, max_output_bytes, lock, overflow, out),
            daemon=True,
        ),
    ]
    for reader in readers:
        reader.start()

    timed_out = False
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(process)

    for reader in readers:
        reader.join(timeout=5)
    for stream in (process.stdout, process.stderr):
        if stream is None:
            continue
        try:
            stream.close()
        except OSError:
            pass

    return ProcessResult(
        returncode=None if timed_out else process.returncode,
        stdout=bytes(out),
        stderr=bytes(err),
        timed_out=timed_out,
        truncated=overflow.is_set(),
        duration_seconds=time.monotonic() - start,
    )


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except (ProcessLookupError, PermissionError):
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _clean(text: str | None) -> str:
    cleaned = _CONTROL.sub("?", text or "").strip()
    first = cleaned.splitlines()[0] if cleaned else ""
    return first[:_MAX_MESSAGE]


def parse_junit(path: Path) -> tuple[TestOutcome, ...]:
    """Read pytest's JUnit XML. Returns () if missing or unusable."""
    try:
        if not path.is_file() or path.stat().st_size > _MAX_JUNIT_BYTES:
            return ()
        root = ET.fromstring(path.read_bytes())
    except (OSError, ET.ParseError):
        return ()

    outcomes: list[TestOutcome] = []
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        name = case.get("name", "")
        nodeid = f"{classname}::{name}" if classname else name
        try:
            duration = max(0.0, float(case.get("time", "0")))
        except ValueError:
            duration = 0.0

        outcome, message = "passed", ""
        for child in case:
            if child.tag in {"failure", "error", "skipped"}:
                outcome = "failed" if child.tag == "failure" else child.tag
                message = _clean(child.get("message"))
                break

        outcomes.append(
            TestOutcome(
                nodeid=_clean(nodeid) or "unknown",
                outcome=outcome,
                duration_seconds=duration,
                message=message,
            )
        )
    return tuple(outcomes)
