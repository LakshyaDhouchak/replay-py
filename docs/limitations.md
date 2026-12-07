# Limitations

Replay is alpha software. Know these before you depend on it.

## Scope
- **ASGI only** (FastAPI, Starlette, other ASGI frameworks). No WSGI/Django/Flask
  sync stack, no background workers, no CLI apps.
- **HTTP failures only**: unhandled exceptions and 5xx responses. Wrong
  results with a 200 or 4xx response are not captured by default.
- Python 3.12+, Linux tested.

## Fidelity of reproduction
- A replay sends one request to an app you point it at. Application state
  (database rows, caches, time, randomness) is not captured, so
  `NOT_REPRODUCED` can mean "different state", not "fixed".
- Redacted values are replayed as the placeholder text and credentials are
  never replayed; an authenticated endpoint ends as `SECURITY_RESTRICTION`.
- Failure matching compares exception *type names*, not classes.
- Only ASGI apps (FastAPI, Starlette) can be replayed; WSGI is not supported.

## Fidelity of generated tests
- A test replays one request. It does **not** capture application state:
  database rows, cache, queues, files, time, randomness, auth sessions. You
  must provide those in the test environment.
- Replay cannot know the correct response. The test asserts only what you
  confirmed (`--expect-status`, optional `--expect-json-key`); it does not
  check the response body beyond those keys.
- Boundary cases (`--boundary`) come from one rule: a top-level integer field
  captured negative also tries `-1`. They assume the same expectation holds
  for the neighbouring value; you must confirm that.
- Redacted values are replaced by a placeholder, so a bug that depends on the
  secret value may not reproduce.
- Bodies that are binary, over the size limit (truncated) or of unknown type
  are not replayed; such candidates are low confidence.
- Authentication and cookies are never copied into tests.
- A failure that is a 5xx response without an exception has no traceback, so
  its candidate loses 10 confidence points.

## Privacy
- Redaction is by name and pattern. Personal data in free-form fields,
  URLs, or custom header names without a credential word is stored as sent
  ([privacy](privacy.md)).
- Snapshots are plain JSON files, not encrypted; protect the directory.

## Security model
- `replay run` does not sandbox approved tests; they run with your
  permissions.
- The audit log's hash chain detects edits, not wholesale replacement.
- `reproduce --execute` has two backends: Docker (needs a local engine with
  the pinned image already present) and the native Linux backend (x86-64,
  needs namespaces and writable cgroups; see [isolation](isolation.md)).
  Neither falls back to the other.
- `reproduce --app` runs your app in the same process. Its network/subprocess
  guards stop accidents, not hostile code, and do not limit file access
  ([reproduction](reproduction.md)).

## Configuration
- The SDK does not read `replay.toml` by itself; call
  `configure(load_config("replay.toml"))` ([configuration](configuration.md)).

## Distribution
- Not yet on PyPI. API outside `replay.sdk` may change between 0.x releases.
