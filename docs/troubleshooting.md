# Troubleshooting

## `replay list` shows nothing
- The app and the CLI must use the same storage directory. The CLI reads
  `./replay.toml`; your app only reads what you pass to `configure()`
  ([configuration](configuration.md)).
- Only exceptions and 5xx responses are captured, and only through the
  **returned** wrapped app: `app = instrument_fastapi(app)`, then serve `app`.
- Check `REPLAY_CAPTURE_ENABLED` and `[capture] enabled`.
- Run the CLI from the project root, where `.replay/` lives.

## Failures happen but few snapshots appear
Check `get_capture_stats()` (see [runtime](runtime.md)) and the `replay.capture`
log: `timed_out` means the disk was too slow for `capture_timeout_seconds`,
`privacy_rejected` means the final privacy check found something sensitive
(the log names the field, not the value; add it to `[privacy]`), and `failed`
comes with a logged error.

## A snapshot is listed as invalid / "integrity" error
The file was edited, truncated or corrupted. It is refused on purpose and
`replay clean` will not delete it for you. Remove or restore it yourself.

## `approve` says to use `--yes`
There is no terminal (CI, a pipe, a script). Confirm with `--yes`, ideally
only in a local script, not in CI.

## `approve` says low confidence
Read the assumptions with `replay review NAME`. If you accept them, add
`--accept-low-confidence`.

## `approve` says duplicate
A test for the same snapshot or request is already approved. Use
`--allow-duplicate` only if you really want two.

## `run` exits 3 / "BLOCKED: approved tests failed integrity checks"
An approved test file differs from the manifest (edited, deleted or
replaced), or in strict mode an unlisted `test_replay_*.py` exists. Nothing was
run. Look at the file list in the message, review `git diff`, and if the change
is wrong restore the file. If it is right, reject and re-approve a new
candidate. Do not edit the manifest by hand.

## `run` exits 5 or says pytest is missing
`replay run` uses the current Python's pytest. Install pytest in the same
environment as your app (`pip install pytest`).

## The generated test cannot import my app
`--app` needs an importable `module:attribute`. `replay run` runs from the
project root, so a top-level module `app.py` is `app:app` and a package module
is `mypkg.main:app`. Regenerate with the correct `--app` (use `--force` if an
unreviewed candidate with different content exists).

## `replay approve` says the candidate is incomplete
It was generated without `--expect-status`, so nobody confirmed what the fixed
app should return. Run `replay generate SNAPSHOT_ID --expect-status 422` (use
the right status); that completes the candidate without `--force`. Candidates
from before this change (`pending_review`) are treated the same way.

## `ModuleNotFoundError: httpx`
Some Starlette versions need `httpx` for `TestClient`. `pip install httpx`.

## The test passes but I expected a failure (or the reverse)
The test asserts exactly the status you gave with `--expect-status`. If the
request depends on state that isn't set up (DB rows, auth), the test will not
match production: set up the fixtures. If the expected status equals the
captured one, the test may pass on the unfixed app; the candidate warns about
this. To change the expectation, regenerate with `--force`.

## `reproduce --execute` fails immediately
With `--sandbox docker`: Docker must be installed and running, and the pinned
Python image must already be present locally (Replay never pulls it; for
air-gapped hosts set `REPLAY_SANDBOX_IMAGE`). With `--sandbox linux`: the
message names the missing piece (namespaces, cgroup write access, x86-64).
The workspace directory must be readable by "others". `--command` has to be the last
option. Setting `allow_network` or `allow_subprocesses` to true is rejected.

## `--command -- ...` is rejected
Use `--command python script.py`, with `--command` last on the line.

## Snapshots appear when I run my tests
`replay run` prevents this itself (`REPLAY_RUN=1`). If you run pytest directly
on a project whose app is instrumented, set `REPLAY_CAPTURE_ENABLED=false`
or `REPLAY_RUN=1` for that run.
