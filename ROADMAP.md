# Roadmap

Replay 0.1.0 is the first public release (alpha). This is the plan, not a
promise; items move as we learn from real use. See CHANGELOG.md for what is
actually shipped and docs/limitations.md for what is not.

## Shipped in 0.1.0
- ASGI capture (FastAPI, Starlette, any ASGI app) with redaction before write,
  tracebacks, route/environment/version/git metadata, a bounded capture
  timeout, observable outcomes and a final privacy check
- Integrity-hashed local snapshots with retention cleanup
- In-process reproduction with seven classified outcomes and JSON reports
- Docker and native-Linux sandboxes for `reproduce --execute` (fail closed)
- Honest test generation: the developer confirms the expected status
  (`--expect-status`); incomplete candidates cannot be approved
- Review, approve, reject with a hash-chained audit log
- `replay run` / `run --ci` with manifest tamper-checking and exit codes 0-4
- Text and JSON reports
- Short public interface: `replay.configure(...)` and `replay.ReplayMiddleware`

## Before calling it 1.0
These are the spec's own release criteria and have not all been met:
- Run the real end-to-end acceptance workflow in CI and keep the evidence
- Run the sandbox security tests on supported hosts with
  `REPLAY_REQUIRE_SANDBOX=1` so nothing is skipped
- Independent security review of the sandbox and snapshot-loading paths
- Recorded performance measurements on reference hardware
- Verified clean installs on Ubuntu 24.04 for Python 3.12 and 3.13
- First PyPI release after the above

## Later
- Configurable redaction (patterns, allow-lists, per-route rules)
- Fixture hints: record which databases or services a request touched
- Capture of non-5xx "wrong result" cases chosen by a predicate
- Optional encrypted snapshot storage
- Sandbox support for architectures other than x86-64
- WSGI support

## Not planned
- Sending snapshots to any hosted service. Replay stays local.
- Automatic approval of generated tests.

Ideas and bugs: see [SUPPORT.md](SUPPORT.md) and [CONTRIBUTING.md](CONTRIBUTING.md).
