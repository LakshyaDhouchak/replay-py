# Replay

Turn a production failure into a regression test, without leaking secrets.

Replay watches an ASGI app (FastAPI, Starlette or any ASGI framework). When a
request ends in an exception or a 5xx response, Replay saves a redacted
snapshot of that request on your own disk. From a snapshot you generate a
pytest test, review it, approve it, and run it. The test fails while the bug
exists and passes once you fix it.

- **Local only.** Snapshots stay in `.replay/` on your machine. Replay has no
  runtime dependencies and makes no network calls.
- **Redacted before it is written.** Auth headers, cookies, secret query
  parameters and secret body fields never reach disk.
- **Human in the loop.** A generated test is a *candidate*. Nothing joins your
  test suite until a person approves it, and every decision is recorded in a
  tamper-evident audit log.
- **Tamper-checked.** If an approved test file is edited after approval,
  `replay run` refuses to run anything.

> Status: alpha (0.1.0), Python 3.12+. Not yet published to PyPI; install from
> source. See [limitations](docs/limitations.md) before relying on it.

## How it works

```
failing request ──▶ capture + redact ──▶ snapshot (.replay/snapshots/)
                                              │ replay generate
                                              ▼
                                  candidate (.replay/generated/)
                                              │ replay review / approve
                                              ▼
                      tests/replay/test_replay_*.py  + manifest + audit log
                                              │ replay run
                                              ▼
                                   pytest result, exit code for CI
```

## Quick start

```bash
pip install -e .                 # from a checkout of this repository
replay init                      # writes replay.toml, creates private .replay/
```

Add Replay to your app (the last line is the only change):

```python
import replay

replay.configure(storage=".replay", environment="production", redact=["ssn"])

app = FastAPI()
...
app.add_middleware(replay.ReplayMiddleware)  # Starlette / FastAPI
# plain ASGI: app = replay.ReplayMiddleware(app)
```

`instrument_fastapi(app)` / `instrument_starlette` / `instrument_asgi` remain
available and equivalent ([Python API](docs/python-api.md)).

After a failure is captured:

```bash
replay list                                  # find the snapshot
replay generate <snapshot-id> --app myapp.main:app --expect-status 422
replay review                                # read the candidate and its assumptions
replay approve <test-name> --reviewer you    # asks for confirmation
replay run                                   # red now; green after you fix the bug
```

Commit `tests/replay/` (the approved tests and `replay_manifest.json`). Never
commit `.replay/`; `replay init` adds it to `.gitignore` in a git project.

Full walkthrough: [docs/quickstart.md](docs/quickstart.md). Runnable demos:
[examples/starlette-app](examples/starlette-app) and
[examples/fastapi-orders](examples/fastapi-orders).

## Commands

| Command | Purpose |
| --- | --- |
| `replay init` | Create `replay.toml` and the private storage directory |
| `replay list` / `show` | Inspect captured snapshots |
| `replay generate` | Create a test candidate from a snapshot; you confirm the expected status with `--expect-status` (without it the candidate is incomplete and cannot be approved) |
| `replay review` | List candidates, or read one in full |
| `replay approve` / `reject` | Decide on a candidate (reason required to reject) |
| `replay run` | Run approved tests; the CI entry point |
| `replay report` | Overview of snapshots, candidates, approvals, audit health |
| `replay reproduce` | Verify a snapshot; with `--app`, replay the request in-process and classify the result; with `--execute`, run a command in a Docker or native Linux sandbox (`--sandbox docker|linux`) |
| `replay clean` | Remove snapshots past the retention period (dry run by default) |

Details and exit codes: [docs/cli-reference.md](docs/cli-reference.md).

## Documentation

Getting started: [installation](docs/installation.md) ·
[quickstart](docs/quickstart.md) · [configuration](docs/configuration.md) ·
[CLI reference](docs/cli-reference.md) · [Python API](docs/python-api.md) ·
[CI](docs/ci.md) · [troubleshooting](docs/troubleshooting.md)

How it works: [architecture](docs/architecture.md) ·
[runtime capture](docs/runtime.md) · [snapshots](docs/snapshots.md) ·
[generation](docs/generation.md) · [approval](docs/approval.md) ·
[runner](docs/runner.md) · [reproduction](docs/reproduction.md)

Trust: [privacy](docs/privacy.md) · [security](docs/security.md) ·
[threat model](docs/threat-model.md) · [isolation](docs/isolation.md) ·
[limitations](docs/limitations.md) ·
[security review](docs/security-review.md) · [performance](docs/performance.md) ·
[0.1.0 release status](docs/release-status.md)

Project: [ROADMAP](ROADMAP.md) · [CHANGELOG](CHANGELOG.md) ·
[CONTRIBUTING](CONTRIBUTING.md) · [release process](docs/release-process.md)

## License

Apache-2.0. See [LICENSE](LICENSE).
