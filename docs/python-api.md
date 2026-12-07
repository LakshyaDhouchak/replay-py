# Python API

Everything below is importable from `replay.sdk`.

```python
from replay.sdk import (
    configure,
    get_config,
    reset_config,
    ReplayConfig,
    instrument_asgi,
    instrument_fastapi,
    instrument_starlette,
    request_context,
    current_request_id,
    current_context,
    is_capture_enabled,
    suppress_capture,
    get_capture_stats,
    reset_capture_stats,
    CaptureStats,
)
```

## The short form: `configure(...)` and `ReplayMiddleware`

```python
import replay

replay.configure(storage=".replay", environment="production", redact=["ssn"])
app.add_middleware(replay.ReplayMiddleware)  # or: app = replay.ReplayMiddleware(app)
```

`configure(config=None, *, storage=None, environment=None, redact=None)`

- `storage`: a directory (`str`/`Path`) or a `StorageConfig`.
- `environment`: a label stored in each snapshot.
- `redact`: extra field names, redacted **in addition to** the built-in ones
  in headers, query parameters and JSON bodies (case-insensitive). Built-in
  redaction cannot be switched off this way. Pass a `PrivacyConfig` to replace
  the rules entirely. A bare string is rejected (it would be read as letters).
- The keywords apply on top of `config` (or the defaults). `configure(config)`
  still works as before.

`ReplayMiddleware(app, recorder=None, *, config=None)` is the same capture as
`instrument_asgi`, as a class: ASGI-framework agnostic, safe with
`add_middleware`, a pass-through while `REPLAY_RUN=1`. `replay.configure` and
`replay.ReplayMiddleware` are also importable from `replay.sdk`.

## Instrumenting an app

```python
instrument_asgi(app, recorder=None, *, config=None)
instrument_starlette(app, recorder=None, *, config=None)
instrument_fastapi(app, recorder=None, *, config=None)
```

Each returns a **new wrapped ASGI app**; serve the returned object. They
differ only in naming and documentation: all three wrap any ASGI app.

- `recorder`: a callable (sync or async) that receives the capture record (a
  dict). The default stores a redacted, integrity-hashed snapshot in the
  configured storage directory. A sync recorder runs in a worker thread and is
  given `capture.capture_timeout_seconds` to finish.
- `config`: a `ReplayConfig`. Default: whatever was passed to `configure()`,
  or the built-in defaults.
- While `REPLAY_RUN=1` is set (during `replay run`) the app is returned as is.

Behavior guarantees: HTTP scopes only are inspected (lifespan and websocket
pass through); your app's exception or response is never replaced, even if
capture itself fails (the failure is logged under the `replay` logger).

## Configuration

```python
configure(config: ReplayConfig | None = None) -> ReplayConfig
get_config() -> ReplayConfig      # defaults if never configured
reset_config() -> None
```

`configure()` only stores settings. It does not install middleware or start
capture. To use `replay.toml`, see [configuration](configuration.md):
`configure(load_config("replay.toml"))` with `from replay.config import load_config`.

`ReplayConfig` is a frozen dataclass with `capture`, `privacy`, `storage` and
`execution` sections; build one directly for programmatic use:

```python
from pathlib import Path
from replay.config.models import ReplayConfig, StorageConfig

cfg = ReplayConfig(storage=StorageConfig(directory=Path("/var/lib/myapp/replay")))
```

## Request context

```python
with request_context("req-123", capture_enabled=True):
    ...
current_request_id()  # str | None
current_context()  # ReplayContext | None
is_capture_enabled()  # False inside a context created with capture_enabled=False
with suppress_capture():
    ...  # temporarily disable capture
```

The wrapper creates a context per request automatically. Use these to tag a
request with your own ID or to switch capture off for a block of code.
The context is a `ContextVar`, so concurrent requests do not mix.

## Capture outcomes

```python
get_capture_stats() -> CaptureStats   # saved, failed, timed_out, privacy_rejected
reset_capture_stats() -> None
```

Counters are per process and are only increased by real outcomes; `saved`
means the snapshot was written. See [runtime](runtime.md).

## Stability

The `replay.sdk` names above are the public API for 0.1.x. Other modules are
internal and may change.
