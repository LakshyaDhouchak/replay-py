# Architecture

```
src/replay/
  sdk/            public API (configure, instrument_*, context)
  integrations/   instrument_asgi / starlette / fastapi
  capture/        ASGI middleware, request/response capture, policy, recorder
  privacy/        redaction rules for headers, query, body, free text
  snapshots/      schema, validation, integrity hash, storage (`.replay/snapshots/`), retention, cleanup
  generators/     candidate model, template, confidence, validation, store
  review/         lifecycle, approval, rejection, manifest, audit log, safe writer
  runner/         approved-test discovery, pytest adapter, exit codes, CI helpers
  replay_engine/  preflight and sandboxed execution orchestration
  sandbox/        Docker backend and policy
  reporting/      run / reproduction / project reports, terminal and JSON
  config/         models, loader, discovery of replay.toml
  cli/            argparse entry point and one module per command
```

## Data flow

1. **Capture** (in your app): context middleware → capture middleware → your
   app. On an exception or 5xx the record passes through the **redactor** and
   is written by the **snapshot store**.
2. **Generate**: snapshot → candidate (template + validation + confidence).
3. **Review/approve**: candidate → `tests/replay/` + manifest + audit log.
4. **Run**: manifest check → pytest child process → result and exit code.
5. **Report**: reads all of the above; changes nothing.

## Design rules

- **Fail closed.** Anything unverifiable (bad hash, symlink, path outside the
  project, unknown config key) is refused rather than guessed.
- **No code from data.** Captured data is only ever a literal.
- **Humans decide.** No stage promotes a candidate automatically.
- **Local and dependency-free.** Standard library only at runtime.
- **Observe, don't interfere.** Capture failures never affect your app.
- **One state directory.** Everything Replay writes outside `tests/replay/`
  lives under the storage directory.
