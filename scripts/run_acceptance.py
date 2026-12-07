"""Real end-to-end acceptance test for Replay.

Drives ``examples/fastapi-orders`` through the whole workflow with real
processes and a real HTTP request:

1. ``replay init`` in a scratch project containing the app.
2. Start uvicorn, POST a negative quantity, expect HTTP 500, stop the server.
3. ``replay list``/``show``: the failure was captured and the secret redacted.
4. ``replay generate`` and ``approve`` a test that expects HTTP 422.
5. ``replay run`` with the bug present: must FAIL (exit 1).
6. Apply the fix, send the same request to a live server (422), then
   ``replay run``: must PASS (exit 0).
7. Reintroduce the bug, ``replay run``: must FAIL again (exit 1).

Evidence (every command, exit code and output, the JSON run reports, the
approved test, manifest, audit log and both app versions) is kept in
``reports/acceptance/<UTC timestamp>/`` together with ``acceptance-report.md``.

Needs ``fastapi``, ``uvicorn`` and ``httpx`` installed next to Replay.
Exit code 0 only if every expectation held.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_DIR = REPO_ROOT / "examples" / "fastapi-orders"
REPLAY = [sys.executable, "-m", "replay.cli.main"]
FIX_MARKER = "    # REPLAY-FIX-POINT\n"
FIX_CODE = (
    "    if order.quantity <= 0:\n"
    '        raise HTTPException(status_code=422, detail="quantity must be positive")\n'
)
SECRET = "sk-acceptance-secret-0123456789"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
BAD_ORDER = {"item": "book", "quantity": -3, "total": 10.0, "api_key": SECRET}


@dataclass
class Step:
    number: int
    name: str
    command: str
    expected: str
    actual: str
    passed: bool
    seconds: float
    log: str


class Acceptance:
    def __init__(self, workdir: Path, evidence: Path) -> None:
        self.workdir = workdir
        self.evidence = evidence
        self.steps: list[Step] = []
        self.finished = False
        self.env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        self.env["PYTHONUNBUFFERED"] = "1"
        (evidence / "steps").mkdir(parents=True, exist_ok=True)

    def record(
        self,
        name: str,
        command: str,
        expected: str,
        actual: str,
        ok: bool,
        started: float,
        output: str = "",
    ) -> None:
        number = len(self.steps) + 1
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        log = f"steps/{number:02d}-{slug}.txt"
        text = f"$ {command}\nexpected: {expected}\nactual: {actual}\n\n{output}\n"
        (self.evidence / log).write_text(text, encoding="utf-8")
        seconds = time.monotonic() - started
        self.steps.append(Step(number, name, command, expected, actual, ok, seconds, log))
        verdict = "PASS" if ok else "FAIL"
        print(f"[{verdict}] {number:02d} {name}: expected {expected}, got {actual}", flush=True)

    def replay(self, name: str, args: list[str], expect_exit: int) -> None:
        started = time.monotonic()
        proc = subprocess.run(
            [*REPLAY, *args],
            cwd=self.workdir,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        output = f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
        self.record(
            name,
            "replay " + " ".join(args),
            f"exit {expect_exit}",
            f"exit {proc.returncode}",
            proc.returncode == expect_exit,
            started,
            output,
        )

    def live_request(self, name: str, expect_status: int) -> None:
        """Start uvicorn on a free port, send the bad order over HTTP, stop it."""
        started = time.monotonic()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])
        log_path = self.evidence / "steps" / f"uvicorn-{len(self.steps) + 1:02d}.log"
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ]
        status: int | None = None
        detail = ""
        with log_path.open("wb") as log_file:
            server = subprocess.Popen(
                command,
                cwd=self.workdir,
                env=self.env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            try:
                base = f"http://127.0.0.1:{port}"
                detail = self._wait_ready(server, base)
                if not detail:
                    status, detail = self._post_order(base)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
        shown = json.dumps({**BAD_ORDER, "api_key": "<secret>"})
        self.record(
            name,
            f"POST http://127.0.0.1:<port>/orders {shown}",
            f"HTTP {expect_status}",
            f"HTTP {status}" if status is not None else "no response",
            status == expect_status,
            started,
            detail,
        )

    @staticmethod
    def _wait_ready(server: subprocess.Popen[bytes], base: str) -> str:
        """Return an empty string when the server answers, else the reason it did not."""
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if server.poll() is not None:
                return "uvicorn exited early (see the uvicorn log)"
            try:
                urllib.request.urlopen(f"{base}/openapi.json", timeout=2).close()
                return ""
            except OSError:
                time.sleep(0.3)
        return "uvicorn did not become ready within 30 s"

    @staticmethod
    def _post_order(base: str) -> tuple[int, str]:
        request = urllib.request.Request(
            f"{base}/orders",
            data=json.dumps(BAD_ORDER).encode(),
            headers={
                "content-type": "application/json",
                "authorization": f"Bearer {SECRET}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return int(response.status), response.read().decode()
        except urllib.error.HTTPError as exc:
            return int(exc.code), exc.read().decode(errors="replace")

    def snapshot_ids(self) -> list[str]:
        proc = subprocess.run(
            [*REPLAY, "list"],
            cwd=self.workdir,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        return UUID_RE.findall(proc.stdout)

    def wait_for_snapshot(self, timeout: float = 15.0) -> str | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ids = self.snapshot_ids()
            if ids:
                return ids[0]
            time.sleep(0.5)
        return None

    def run_tests(self, name: str, expect_exit: int, report: str) -> None:
        report_path = str(self.evidence / report)
        args = ["run", "--ci", "--fail-on-no-tests", "--json-report", report_path]
        self.replay(name, args, expect_exit)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def versions() -> dict[str, str]:
    result = {"python": platform.python_version(), "platform": platform.platform()}
    for package in ("replay-py", "fastapi", "starlette", "pydantic", "uvicorn", "httpx", "pytest"):
        try:
            result[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            result[package] = "not installed"
    return result


def secret_leaks(workdir: Path) -> list[str]:
    leaks: list[str] = []
    for path in (workdir / ".replay").rglob("*"):
        if path.is_file() and SECRET.encode() in path.read_bytes():
            leaks.append(str(path.relative_to(workdir)))
    return leaks


def check_prerequisites() -> list[str]:
    missing = []
    for module in ("fastapi", "uvicorn", "httpx", "pytest", "replay"):
        try:
            __import__(module)
        except ImportError:
            missing.append(module)
    return missing


def execute(acc: Acceptance) -> None:
    work = acc.workdir
    original = (work / "app.py").read_text(encoding="utf-8")
    if FIX_MARKER not in original:
        raise SystemExit("examples/fastapi-orders/app.py lost its REPLAY-FIX-POINT marker")
    fixed = original.replace(FIX_MARKER, FIX_MARKER + FIX_CODE)
    (acc.evidence / "app.bug.py").write_text(original, encoding="utf-8")
    (acc.evidence / "app.fixed.py").write_text(fixed, encoding="utf-8")

    acc.replay("init", ["init"], 0)

    # Capture: the buggy app and a real request.
    acc.live_request("real request, bug present", 500)
    snapshot_id = acc.wait_for_snapshot()
    acc.record(
        "failure captured",
        "replay list",
        "one snapshot",
        f"snapshot {snapshot_id}" if snapshot_id else "none",
        snapshot_id is not None,
        time.monotonic(),
    )
    if snapshot_id is None:
        return
    acc.replay("show snapshot", ["show", snapshot_id], 0)
    leaks = secret_leaks(work)
    acc.record(
        "secret redacted in storage",
        "search .replay/ for the secret sent in the header and body",
        "no file contains it",
        ("found in " + ", ".join(leaks)) if leaks else "not found",
        not leaks,
        time.monotonic(),
    )

    # Generate and approve a test expecting 422.
    generate = ["generate", snapshot_id, "--app", "app:app", "--expect-status", "422"]
    acc.replay("generate", generate, 0)
    candidates = sorted((work / ".replay" / "generated").glob("test_replay_*.py"))
    acc.record(
        "one candidate generated",
        "ls .replay/generated/test_replay_*.py",
        "exactly one",
        f"{len(candidates)} found",
        len(candidates) == 1,
        time.monotonic(),
        "\n".join(p.name for p in candidates),
    )
    if len(candidates) != 1:
        return
    test_name = candidates[0].stem
    acc.replay("review candidate", ["review", test_name], 0)
    acc.replay("approve", ["approve", test_name, "--yes", "--reviewer", "acceptance-run"], 0)

    # Bug present: fail. Fix applied: pass. Bug reintroduced: fail.
    acc.run_tests("run with bug present (must fail)", 1, "ci-report-1-bug.json")

    (work / "app.py").write_text(fixed, encoding="utf-8")
    acc.live_request("real request, fix applied", 422)
    remaining = acc.snapshot_ids()
    acc.record(
        "fixed 422 is not captured as a failure",
        "replay list",
        "still one snapshot",
        f"{len(remaining)} snapshot(s)",
        len(remaining) == 1,
        time.monotonic(),
    )
    acc.run_tests("run with fix applied (must pass)", 0, "ci-report-2-fixed.json")

    (work / "app.py").write_text(original, encoding="utf-8")
    restored = sha256(work / "app.py") == sha256(acc.evidence / "app.bug.py")
    acc.record(
        "bug reintroduced",
        "restore the original app.py",
        "identical to the original",
        "identical" if restored else "differs",
        restored,
        time.monotonic(),
    )
    report = str(acc.evidence / "replay-report.json")
    acc.run_tests("run with bug reintroduced (must fail)", 1, "ci-report-3-reintroduced.json")
    acc.replay("final report", ["report", "--format", "json", "--output", report], 0)
    acc.finished = True


def copy_evidence(workdir: Path, evidence: Path) -> None:
    for relative in ("tests/replay", ".replay/generated", "replay.toml"):
        source = workdir / relative
        target = evidence / "project" / relative
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)
        elif source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    for audit in workdir.rglob("*audit*"):
        if audit.is_file():
            target = evidence / "project" / audit.relative_to(workdir)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(audit, target)


def write_report(acc: Acceptance, started_at: datetime) -> bool:
    ok = acc.finished and all(step.passed for step in acc.steps)
    info = versions()
    passed = sum(step.passed for step in acc.steps)
    lines = [
        "# Replay acceptance report",
        "",
        f"- Result: **{'PASS' if ok else 'FAIL'}**",
        f"- Started (UTC): {started_at.isoformat(timespec='seconds')}",
        f"- Steps: {passed}/{len(acc.steps)} passed; workflow completed: {acc.finished}",
        "- Environment: " + ", ".join(f"{k} {v}" for k, v in info.items()),
        "- App under test: `examples/fastapi-orders/app.py` (negative-quantity bug)",
        "",
        "| # | Step | Expected | Actual | Result | Log |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for s in acc.steps:
        verdict = "PASS" if s.passed else "FAIL"
        lines.append(
            f"| {s.number} | {s.name} | {s.expected} | {s.actual} | {verdict} | `{s.log}` |"
        )
    lines += [
        "",
        "## CI reports",
        "",
        "`ci-report-1-bug.json`, `ci-report-2-fixed.json` and",
        "`ci-report-3-reintroduced.json` are the `replay run --ci --json-report` outputs",
        "for the bug-present, fixed and reintroduced states.",
    ]
    (acc.evidence / "acceptance-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = {
        "passed": ok,
        "started": started_at.isoformat(),
        "versions": info,
        "steps": [asdict(s) for s in acc.steps],
    }
    (acc.evidence / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--evidence-dir", type=Path, help="default: reports/acceptance/<timestamp>")
    parser.add_argument("--keep-workdir", action="store_true", help="keep the scratch project")
    args = parser.parse_args(argv)

    missing = check_prerequisites()
    if missing:
        print(
            "Missing: " + ", ".join(missing),
            '\nInstall with: pip install -e ".[dev,fastapi]" uvicorn httpx',
            file=sys.stderr,
        )
        return 2

    started_at = datetime.now(UTC)
    stamp = started_at.strftime("%Y%m%dT%H%M%SZ")
    evidence: Path = args.evidence_dir or REPO_ROOT / "reports" / "acceptance" / stamp
    evidence.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="replay-acceptance-"))
    shutil.copy2(EXAMPLE_DIR / "app.py", workdir / "app.py")
    acc = Acceptance(workdir, evidence)
    try:
        execute(acc)
    finally:
        copy_evidence(workdir, evidence)
        ok = write_report(acc, started_at)
        if args.keep_workdir:
            print(f"Scratch project kept at {workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)
    outcome = "ACCEPTANCE PASSED" if ok else "ACCEPTANCE FAILED"
    print(f"\n{outcome}: evidence in {evidence}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
