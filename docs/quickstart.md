# Quickstart

This walks one failure from capture to a passing regression test. The
runnable version is [examples/starlette-app](../examples/starlette-app).

## 1. Set up

```bash
pip install -e .          # see installation.md
cd your-project
replay init
```

`replay init` writes `replay.toml` (with the default settings), creates the
private `.replay/` directory (mode 0700) and, in a git project, adds
`.replay/` to `.gitignore`.

## 2. Add the middleware

```python
from replay.sdk import instrument_starlette

app = Starlette(routes=[...])
app = instrument_starlette(app)  # serve the wrapped app
```

Use `instrument_fastapi` for FastAPI and `instrument_asgi` for any other ASGI
app. Each returns a wrapped ASGI app. The wrapper never changes what your app
returns or raises. See [python-api](python-api.md).

## 3. Capture a failure

Run your app as usual. When a request raises or returns 5xx, Replay stores a
redacted snapshot. Or try it in-process with the demo:

```bash
cd examples/starlette-app && python simulate_failure.py
replay list
```

```
SNAPSHOT ID                           METHOD  STATUS  FAILURE            CAPTURED
57954bc0-953d-4dac-8692-d71dbd24b79c  POST    500     ZeroDivisionError  2026-12-06T06:42:40.538373+00:00
```

`replay show <snapshot-id>` prints the redacted request, response and failure.

## 4. Generate a candidate

```bash
replay generate 57954bc0-953d-4dac-8692-d71dbd24b79c --app app:app --expect-status 422
```

`--expect-status` is the status your **fixed** app should return. Replay
cannot know that from a failure, so it asks you; without it the candidate is
incomplete and `replay approve` refuses it. Add `--expect-json-key detail`
to also require a response key, and `--boundary` to add neighbouring
requests when the snapshot shows an edge value (a negative integer field).

`--app MODULE:ATTRIBUTE` is the import path of your ASGI app. Without it the
test expects a `client` pytest fixture you provide. Generation only writes to
`.replay/generated/`; it does not touch your tests and runs nothing.

## 5. Review and approve

```bash
replay review                      # list candidates
replay review test_replay_...      # confidence, assumptions, evidence, full source
replay approve test_replay_...     # shows it again, asks to confirm
```

Read the *assumptions*: the test asserts exactly the status you confirmed,
so check that it is the behaviour you want. Candidates with low confidence need
`--accept-low-confidence`. Approval copies the test to `tests/replay/`,
records it in `tests/replay/replay_manifest.json` and appends to the audit log.

## 6. Run, fix, run

```bash
replay run          # exit 1: "the request still produces a server error"
# ... fix the bug ...
replay run          # exit 0: "All approved regression tests passed."
```

Each run also updates the candidate: `approved` becomes `executed` when the
test passes and `failed` when it does not.

Commit `tests/replay/`. Add `replay run` to CI: see [ci](ci.md).

## 7. Housekeeping

```bash
replay report                  # what exists and whether the audit log is intact
replay clean                   # dry run: lists snapshots older than retention
replay clean --delete --yes    # removes them
```
