# Runtime capture

## What is wrapped

`instrument_*()` puts two ASGI middlewares around your app: a context
middleware (assigns a request ID) and the capture middleware.

## What gets captured

Only HTTP requests, and only failures:

| Outcome | Captured |
| --- | --- |
| Unhandled exception | yes |
| 5xx response | yes |
| 4xx response | no |
| 2xx / 3xx | no |

Successful requests store nothing and keep request-body buffering bounded by
`max_request_body_bytes`.

## What a record contains

- Request: method, URL (built from the Host header, falling back to the ASGI
  `server` entry), query pairs, headers, body.
- Response: status, headers, body (if any was sent).
- Failure: exception type, redacted message and a traceback of frames
  (no source lines; see [snapshots](snapshots.md)).
- Metadata: capture status, route template, request ID, and the environment,
  version and git revision you configured.

Bodies are stored by content type: JSON as parsed JSON (`kind: json`), text,
XML and form bodies as text (`text`), nothing for empty bodies (`empty`) and
no content at all for binary or unknown types (`omitted`). Over-limit bodies
are cut and flagged `truncated`.

Everything passes through the redactor *before* it is written; see
[privacy](privacy.md).

## Safety properties

- Your response or exception is never altered. If building or saving the
  record fails, the error is logged and your app's own behavior continues.
- The snapshot is written in a worker thread, so file I/O does not block the
  event loop, and the wait is limited by `capture_timeout_seconds` (default
  5 s). On a timeout the request carries on. The write is atomic, so a late
  finish leaves a complete snapshot or none.
- Before writing, the finished snapshot is checked again against the
  redaction rules; if anything sensitive remains, the snapshot is **rejected**
  and nothing is written ([privacy](privacy.md)).
- Nothing leaves the machine.
- Disable with `[capture] enabled = false` or `REPLAY_CAPTURE_ENABLED=false`.

## Observing capture

Every attempt is counted, and "saved" is counted only after the snapshot was
really written:

```python
from replay.sdk import get_capture_stats

get_capture_stats()  # CaptureStats(saved=3, failed=0, timed_out=1, privacy_rejected=0)
```

Details are logged under the `replay.capture` logger (`INFO` for a saved
snapshot with its ID, `WARNING` for a timeout or a privacy rejection,
`ERROR` with traceback for an unexpected failure). Counters are per process.

## Overhead

Successful requests only pay for wrapping and body-chunk buffering; the test
suite asserts under 5 ms per request on a loaded machine. Failures pay for
redaction and one file write.
