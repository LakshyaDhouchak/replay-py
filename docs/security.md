# Security

Replay handles captured production data and generates code that you will run.
These are the measures in place; [threat-model](threat-model.md) says what
they defend against and [limitations](limitations.md) what remains.

## Capture
- Capture can never replace your app's response or exception.
- Redaction happens before any write; binary bodies are never stored.
- Size limits on bodies, headers and snapshot files.

## Storage
- Directories 0700, files 0600; approved tests and the manifest 0644 (they are
  meant to be committed).
- Atomic writes (temp file then rename or link); symlinked storage
  directories, snapshots and config files are refused.
- Every snapshot carries a SHA-256 digest that is verified on every read.
- The storage directory and approved-tests directory must stay inside the
  project; path traversal is refused.

## Generated code
- Candidates are plain pytest files built from a fixed template. Captured
  data is embedded only as literals (strings, numbers, lists, tuples, dicts)
  and the finished source is parsed with `ast` and rejected if it uses imports
  other than `__future__`, `pytest`, `importlib` and `starlette.testclient`, or
  forbidden names (`eval`, `exec`, `open`, `os`, `subprocess`, ...).
- A candidate is never executed by `generate`, `review`, `approve` or `report`.

## Approval
- Human confirmation is required (`--yes` when not interactive).
- The candidate's hash is re-checked and its source re-validated at approval.
- Decisions go to an append-only, hash-chained audit log; `replay report`
  verifies the chain.
- Rejected and approved states are final.

## Running
- `replay run` checks every approved file against the manifest hash first. If
  **any** file differs, nothing runs (exit 3).
- Tests run in a child pytest process with a timeout, process-group kill and
  an output cap. Credential-looking environment variables are removed unless
  you pass them through.
- The runner does **not** sandbox your tests: they run with your app's
  dependencies and permissions, like any other test in your suite.

## Terminal safety
Text from snapshots is stripped of terminal control characters before it is
printed, so captured data cannot rewrite your screen.

## Reporting a vulnerability
See [SECURITY.md](../SECURITY.md).
