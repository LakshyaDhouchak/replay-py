# Performance

These are real measurements from `scripts/benchmark.py`, recorded in
`reports/0.1.0/benchmark.json`. They describe one small virtual machine and
are **not** a production benchmark.

## Method

- Machine: 2 vCPU Intel Xeon @ 2.30 GHz, Linux 6.18, CPython 3.13.18.
- In-process ASGI calls (no network, no HTTP server), so the numbers isolate
  Replay's own cost, not server or network cost.
- Each figure is the median of 5 repeats; min and max are in the JSON.
- Run it yourself: `PYTHONPATH=src:tests python scripts/benchmark.py`.

## Results

| Measurement | Result |
|---|---|
| Successful request, bare app | 0.080 ms |
| Successful request, with Replay middleware | 0.067 ms |
| Failing request, with capture (redaction, validation, snapshot written) | 2.72 ms median (2.33 - 2.79) |
| List 200 snapshots | 1.9 ms |
| Read one snapshot | 0.12 ms |
| Successful request with a 5 MiB body | 1.3 ms |

## How to read this

- The happy-path overhead is **below what this measurement can resolve**: the
  wrapped run was slightly faster than the bare run, which is noise. Do not
  read it as Replay speeding anything up. The honest claim is "no overhead
  measurable at this resolution (about 0.1 ms)".
- A failing request pays about 2.7 ms in total to build, redact, validate
  and persist a snapshot. Snapshots are written in a worker thread bounded by
  `capture_timeout_seconds`, so a slow disk does not delay the response
  beyond that limit.
- Not measured: real HTTP servers, concurrency under load, slow or network
  filesystems, large bodies on the failure path, and reproduction overhead.
  Measure on your own hardware before relying on any figure.
