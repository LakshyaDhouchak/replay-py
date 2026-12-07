# Reproduction

`replay reproduce SNAPSHOT_ID` answers three different questions, depending
on the flags:

| Command | Question | Runs your code? |
| --- | --- | --- |
| `replay reproduce ID` | Is this snapshot sound, and what does it say? | No |
| `replay reproduce ID --app mod:app` | Does the captured request still fail the same way? | Yes, in-process |
| `replay reproduce ID --execute ...` | Run a command I reviewed in a sandbox | Yes, in Docker or the native Linux sandbox |

## Replaying the request: `--app`

```bash
replay reproduce 8a265e04-... --app myapp.main:app
```

Replay rebuilds the request from the snapshot (method, path, query, headers,
JSON or text body), imports your ASGI app, sends the request straight to it
(no socket, no server) and compares what happens with what was captured.

Importing the app runs your module-level code, exactly as starting your server
or running your tests does. Put the project on the import path with
`--project-root DIR` (default: the current directory).

### Result classes

| Result | Meaning | Exit |
| --- | --- | --- |
| `REPRODUCED` | Same status code **and** same exception type. | 0 |
| `PARTIALLY_REPRODUCED` | It failed, but only some evidence matched: same exception with another status, a different exception with the same status, or a matching status with no exception to confirm the cause. | 1 |
| `NOT_REPRODUCED` | The app did not fail the captured way. If you changed the code since, the bug may be fixed. | 1 |
| `INSUFFICIENT_INFORMATION` | Replay could not decide: no `--app`, body missing or truncated, no response, or timeout. | 3 (4 on timeout) |
| `ENVIRONMENT_MISMATCH` | The app here is not the one that failed: it will not import, a package is missing, or the route answers 404/405. | 3 |
| `EXTERNAL_DEPENDENCY_UNAVAILABLE` | The app tried to use the network (blocked) or failed on a connection error. | 3 |
| `SECURITY_RESTRICTION` | Replay refused or blocked something: unsafe request URL, a process start, or an authentication wall because credentials are never replayed. | 3 |

Exit 2 is a usage error. Exit 1 is also used when the snapshot cannot be read
or fails its integrity check; that case prints an error and no result.

A status is only as good as the evidence. The report lists every comparison it
made (`status_code`, `failure_type`, `failure_message`) with the captured and
replayed value side by side, plus diagnostics explaining the decision. A
message that differs while the type and status match is noted but does not
downgrade the result, because messages often contain ids and timestamps.

### What is and is not replayed

- **Sent:** method, path, query, non-sensitive headers, JSON/text body. `Host`
  and `Content-Length` are derived, not copied.
- **Never sent:** `Authorization`, `Cookie` and similar credentials, and any
  header whose stored value is only the redaction placeholder.
- **Sent as a placeholder:** redacted body and query values. They are listed
  under `redacted_fields`. A bug that depends on the real secret value may not
  reproduce.
- **Not replayed:** state (database rows, caches, time, randomness). A
  `NOT_REPRODUCED` may mean the state is different, not that the bug is gone.

### Safety, and its limits

While the app handles the request, Replay blocks network connections and DNS
lookups, and blocks starting processes (`subprocess`, `os.system`, `fork`,
`posix_spawn`), unless you allow them with `execution.allow_network` /
`execution.allow_subprocesses`. `REPLAY_RUN=1` is set so an instrumented app
does not record the replay as a new failure. A time limit applies
(`execution.timeout_seconds`, or `--timeout`; hard ceiling 300 s), and the
response body is capped at `execution.max_output_bytes`.

**This is not a sandbox.** The guards live in the same Python process as your
app and stop accidents, not hostile code. They do not restrict file access,
and a handler stuck in blocking code cannot be interrupted: on timeout the
report says the worker is still running and the process should be discarded.
Use the Docker route (or the Linux isolation planned for a later step) when
you need a real boundary.

### Reports

`--format json` prints the result as JSON; `--report PATH` also writes it to a
file (mode 0600, never through a symlink). Reports contain no request or
response bodies, and exception messages from your app are passed through
secret redaction first.

## Python API

```python
from replay.config.models import ReplayConfig
from replay.replay_engine.reproducer import Reproducer
from replay.snapshots.storage import SnapshotStore

config = ReplayConfig()
result = Reproducer(SnapshotStore(config.storage), config).reproduce(
    snapshot_id,
    app=my_asgi_app,
)
print(result.status, result.to_dict())
```

## Preflight (default)

Checks the snapshot exists (not a symlink), passes the integrity digest and
schema validation, and its stored ID matches the requested one. It prints the
capture time, request line, response status, failure type and message, and
states that no application code ran, no network was used and no files changed.
Exit 0 if sound, 1 otherwise.

## Executing a command

```bash
replay reproduce SNAPSHOT_ID --execute --workspace ./my-project \
    --command python scripts/check.py
```

`--command` must come last: everything after it is the command. After the
preflight passes, Replay runs *your* command in the sandbox chosen with `--sandbox docker|linux` (no
network, read-only workspace; Docker uses a pinned image; see [isolation](isolation.md)) and reports
exit code, duration and bounded output. Exit 0 when the command exits 0.

Replay does **not** replay the captured request by itself here and never builds
the command from snapshot data. For a request-level reproduction use
`replay generate` and `replay run`.

`--workspace` and `--command` without `--execute` are refused. If the chosen
sandbox is unavailable, nothing is executed.
