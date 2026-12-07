"""Measure Replay's runtime cost and print a JSON report.

Uses the same in-process ASGI helpers as the test suite (no network). The
numbers describe THIS machine only; see docs/performance.md for methodology.
Run: ``PYTHONPATH=src:tests python scripts/benchmark.py``
"""

from __future__ import annotations

import json
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

import asgi_helpers as h
from replay.integrations.asgi import instrument_asgi
from replay.snapshots.storage import SnapshotStore


async def _ok_app(scope, receive, send):  # type: ignore[no-untyped-def]
    if scope["type"] != "http":
        return
    await receive()
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def _per_call_ms(fn, count: int, repeats: int = 5) -> dict[str, float]:  # type: ignore[no-untyped-def]
    runs = []
    for _ in range(repeats):
        start = time.perf_counter()
        for _ in range(count):
            fn()
        runs.append((time.perf_counter() - start) / count * 1000)
    return {
        "median_ms": round(statistics.median(runs), 4),
        "min_ms": round(min(runs), 4),
        "max_ms": round(max(runs), 4),
    }


def main() -> int:
    out: dict[str, object] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "note": "single machine, in-process ASGI, no network; not a production benchmark",
    }
    with tempfile.TemporaryDirectory() as tmp_s:
        tmp = Path(tmp_s)
        config = h.make_config(tmp)

        bare = _per_call_ms(lambda: h.call_app(_ok_app, "GET", "/"), 300)
        wrapped_app = instrument_asgi(_ok_app, config=config)
        wrapped = _per_call_ms(lambda: h.call_app(wrapped_app, "GET", "/"), 300)
        out["happy_path_request"] = {
            "bare": bare,
            "with_replay": wrapped,
            "overhead_median_ms": round(wrapped["median_ms"] - bare["median_ms"], 4),
        }

        project = tmp / "project"
        h.write_project(project)
        app = h.instrument_starlette(h.load_app(project), config=config)
        counter = iter(range(10**6))

        def failing() -> None:
            h.call_app(
                app,
                "POST",
                "/orders",
                query=f"n={next(counter)}".encode(),
                headers=[("content-type", "application/json")],
                body=b'{"item": "book", "quantity": 0, "total": 10}',
            )

        out["failing_request_with_capture"] = _per_call_ms(failing, 40)

        store = SnapshotStore(config.storage)
        start = time.perf_counter()
        ids = store.list_ids()
        out["list_ids"] = {
            "snapshots": len(ids),
            "ms": round((time.perf_counter() - start) * 1000, 3),
        }
        if ids:
            out["read_one_snapshot"] = _per_call_ms(lambda: store.load(ids[0]), 100)

        big = b"x" * (5 * 1024 * 1024)
        start = time.perf_counter()
        h.call_app(wrapped_app, "POST", "/", body=big)
        out["5MiB_body_success_request_ms"] = round((time.perf_counter() - start) * 1000, 2)

    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
