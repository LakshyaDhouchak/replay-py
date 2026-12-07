# Configuration

## Sources and precedence

```
built-in defaults  <  replay.toml  <  REPLAY_* environment variables
```

- **CLI:** reads `./replay.toml` from the current directory only (never a
  parent directory; a symlinked file is refused). `--config PATH` uses that
  file instead and it must exist.
- **Your application:** the SDK does *not* read `replay.toml` by itself.
  Without any call it uses the defaults. To make the app use the same settings
  as the CLI, load them explicitly:

  ```python
  from replay.config import load_config
  from replay.sdk import configure, instrument_fastapi

  configure(load_config("replay.toml"))  # file + REPLAY_* variables
  app = instrument_fastapi(app)  # uses the configured settings
  ```

  If you change `storage.directory`, make sure the app and the CLI agree on
  it, or `replay list` will not see what the app captured.

`[privacy]` rules are applied by the capture path, whether you pass `config=`
or use `configure()`.

Unknown sections or keys, wrong types (a boolean is not an integer),
non-positive numbers and non-finite numbers are rejected with a clear error.

## `[capture]`

| Key | Default | Env var | Meaning |
| --- | --- | --- | --- |
| `enabled` | `true` | `REPLAY_CAPTURE_ENABLED` | Master switch for capture |
| `capture_request_body` | `true` | `REPLAY_CAPTURE_REQUEST_BODY` | Store the (redacted) request body |
| `capture_response_body` | `true` | `REPLAY_CAPTURE_RESPONSE_BODY` | Store the (redacted) response body |
| `max_request_body_bytes` | `1048576` | `REPLAY_CAPTURE_MAX_REQUEST_BODY_BYTES` | Larger bodies are cut and marked truncated |
| `max_response_body_bytes` | `1048576` | `REPLAY_CAPTURE_MAX_RESPONSE_BODY_BYTES` | Same, for responses |
| `max_headers` | `100` | `REPLAY_CAPTURE_MAX_HEADERS` | Header count limit |
| `capture_timeout_seconds` | `5.0` | `REPLAY_CAPTURE_TIMEOUT_SECONDS` | Longest wait for a snapshot to be written; the request is never delayed beyond this ([runtime](runtime.md)) |

## `[privacy]`

These lists have no environment override; set them in `replay.toml`.
Matching is case-insensitive. See [privacy](privacy.md).

| Key | Default |
| --- | --- |
| `redact_headers` | `authorization`, `proxy-authorization`, `cookie`, `set-cookie`, `x-api-key` |
| `redact_query_parameters` | `token`, `access_token`, `refresh_token`, `api_key`, `password`, `secret` |
| `redact_body_fields` | `password`, `secret`, `token`, `api_key`, `access_token`, `refresh_token` |
| `redact_replacement` | `[REDACTED]` |
| `redact_all_cookies` | `true` |

Cookie headers stay redacted even if `redact_all_cookies = false`, because
`cookie` is in the default `redact_headers`. Remove it from that list too only
if you really mean to store cookies.

## `[storage]`

| Key | Default | Env var | Meaning |
| --- | --- | --- | --- |
| `directory` | `.replay` | `REPLAY_STORAGE_DIRECTORY` | State directory: snapshots go in `snapshots/`, candidates in `generated/`, the audit log in `logs/` |
| `max_snapshot_bytes` | `10485760` | `REPLAY_STORAGE_MAX_SNAPSHOT_BYTES` | Larger snapshots are refused |
| `retention_days` | `30` | `REPLAY_STORAGE_RETENTION_DAYS` | Age used by `replay clean` |
| `create_directory` | `true` | none | Create the directory when missing |

## `[app]`

Facts stored in every snapshot so a failure can be tied to a deployment.
All optional; empty means "not set".

| Key | Default | Env var | Meaning |
| --- | --- | --- | --- |
| `environment` | `""` | `REPLAY_APP_ENVIRONMENT` | For example `production` |
| `version` | `""` | `REPLAY_APP_VERSION` | Your application version |
| `git_revision` | `""` | `REPLAY_APP_GIT_REVISION` | 7 to 64 hex characters. When empty Replay reads `.git/HEAD` from the working directory (no `git` command is run) |

Values are limited to 128 characters without control characters.

## `[execution]` (used by `replay reproduce --execute`)

| Key | Default | Env var |
| --- | --- | --- |
| `timeout_seconds` | `10.0` | `REPLAY_EXECUTION_TIMEOUT_SECONDS` |
| `allow_network` | `false` | `REPLAY_EXECUTION_ALLOW_NETWORK` |
| `allow_subprocesses` | `false` | `REPLAY_EXECUTION_ALLOW_SUBPROCESSES` |
| `max_output_bytes` | `1048576` | `REPLAY_EXECUTION_MAX_OUTPUT_BYTES` |

`allow_network` and `allow_subprocesses` exist for forward compatibility:
setting either to `true` is rejected, because the sandbox does not support it.

Boolean variables accept `true/false`, `1/0`, `yes/no`. `replay run` has its own
options (timeout, strictness, environment) and does not use this section.

## Variables Replay sets

`replay run` sets `REPLAY_RUN=1` in the test process. While it is set,
`instrument_*()` returns your app unwrapped, so approved tests that hit the
bug do not add new snapshots to your store.
