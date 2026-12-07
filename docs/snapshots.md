# Snapshots

A snapshot is one captured failure, stored as `<snapshot_id>.json` in the
`snapshots/` folder of the storage directory (`.replay/` by default). The ID
is a random UUID, for example `57954bc0-953d-4dac-8692-d71dbd24b79c`.

## Layout

```
.replay/
  snapshots/                snapshots (<uuid>.json)
  generated/                test candidates (<name>.py + <name>.json)
  logs/audit.jsonl          hash-chained approval/rejection log
```

Directories are created 0700 and files 0600. Snapshots written by earlier
development builds directly in `.replay/` are not read; move them into
`.replay/snapshots/` or delete them.

## Format (schema version 1)

```json
{
  "format": "replay.snapshot",
  "schema_version": 1,
  "snapshot_id": "57954bc0-953d-4dac-8692-d71dbd24b79c",
  "captured_at": "2026-12-06T06:42:40.538373+00:00",
  "request":  {"method": "POST", "url": "http://shop.example/orders",
               "query": [["token", "[REDACTED]"]], "headers": [["host", "shop.example"]],
               "body": {"kind": "json", "truncated": false, "value": {"quantity": 0}}},
  "response": {"status_code": 500, "headers": [], "body": {"kind": "text", "truncated": false, "value": "..."}},
  "failure":  {"type": "ZeroDivisionError", "message": "division by zero",
               "traceback": "Traceback (most recent call last):\n  File \"app.py\", line 18, in create_order\nZeroDivisionError: division by zero"},
  "metadata": {"capture_status": "complete", "capture_version": 1,
               "request_id": "rpl_...", "route": "/orders",
               "environment": "production", "app_version": "1.4.2",
               "git_revision": "<40 hex>"},
  "integrity": {"algorithm": "sha256", "digest": "<hex>"}
}
```

### The traceback

`failure.traceback` lists the frames (`File`, line, function) and the redacted
exception line. Source code lines are **not** stored, absolute paths are
shortened (project files are relative; others keep their last three parts),
Replay's own wrapper frame is left out, and the text is cut to the last
20,000 characters. It is `null` for a 5xx response that had no exception.

### Metadata

| Key | Meaning |
| --- | --- |
| `capture_status` | `complete`; `truncated` (a body hit the size limit); `partial` (the app raised before sending a response) |
| `route` | Route template such as `/orders/{id}`, when the framework provides it |
| `environment`, `app_version` | From `[app]` in `replay.toml` ([configuration](configuration.md)); left out when empty |
| `git_revision` | `[app] git_revision`, else read from `.git/HEAD` in the working directory; left out when unknown |
| `request_id` | The request context ID |

## Integrity and validation

Every read re-checks the digest and validates the schema (types, sizes,
allowed body kinds). A snapshot that was edited by hand, truncated or
corrupted is refused with an error; `replay list` reports it and continues
with the others, and `replay clean` never deletes it automatically. Reads
also refuse symlinks and files over `max_snapshot_bytes`.

## Retention

`storage.retention_days` (default 30) is the age used by `replay clean`.
Nothing is deleted without `--delete` and confirmation. Snapshots are not
deleted by approving or rejecting a candidate.

## Treat them as sensitive anyway

Redaction is pattern based. Free-text fields that contain personal data under
other names are stored as is. Keep `.replay/` out of version control, backups
and shared folders. See [limitations](limitations.md).
