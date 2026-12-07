
# Changelog

All notable changes to Replay are documented in this file.

This project follows Semantic Versioning.

## [Unreleased]

Nothing yet.

## [0.1.0] - 2026-12-06

### Release hygiene

- Added issue and pull-request templates, `docs/performance.md` (measured),
  `docs/security-review.md` (self-review, not an audit), `docs/release-status.md`,
  `scripts/benchmark.py` and evidence under `reports/0.1.0/`.
- Roadmap rewritten to separate what shipped from what blocks 1.0.

### Changed

- Quality gates are clean and enforced in CI: `ruff check .`, `ruff format
  --check .` and strict `mypy src/replay scripts` all pass (0 errors; was 29
  ruff and 32 mypy). The whole tree was reformatted with `ruff format`; ruff
  and mypy are pinned to the tested minor versions so formatting is stable.
- Test hygiene: tests that asserted a blind `Exception` now assert
  `ReplayError`.

### Added

- `scripts/run_acceptance.py` and the `Acceptance` workflow: a real FastAPI
  orders app with a negative-quantity bug, driven over real HTTP through
  capture, generate, approve, run (fails), fix, run (passes), bug reintroduced,
  run (fails). Evidence is written to `reports/acceptance/`. The FastAPI example
  now uses the negative-quantity bug.
- Short public interface: `replay.configure(storage=, environment=, redact=)`
  (extra redaction names are added to the built-ins, never replace them) and
  `replay.ReplayMiddleware` for `app.add_middleware(...)`. The `instrument_*`
  helpers and `configure(config)` are unchanged.
- CLI: `--snapshot ID` on `show`, `reproduce` and `generate` (alongside the
  positional ID), `run --ci`, `clean --dry-run`, and an exit-code table in the
  CLI reference. Existing exit codes are unchanged.
- Native Linux sandbox for `reproduce --execute --sandbox linux`: user, mount,
  pid, network, ipc, uts and cgroup namespaces; a pivoted read-only root; all
  capabilities dropped; a seccomp-BPF filter; cgroup (v1/v2) memory, pids and
  CPU limits verified by read-back; process-group, pid-namespace and cgroup
  tree kill. It fails closed: any missing layer makes it unavailable and
  nothing runs. x86-64 only. The empty `sandbox/` placeholders are now real
  modules or removed.
- `--sandbox docker|linux` (default `docker`, never an automatic fallback),
  `ResultSandboxBackend`, `REPLAY_SANDBOX_IMAGE` (digest-pinned override for
  mirrors), `scripts/build_test_sandbox_image.py`, and
  `REPLAY_REQUIRE_SANDBOX` so CI fails instead of skipping sandbox tests.

### Fixed

- Docker backend: the `/tmp` tmpfs is now `mode=1777`; with an image whose
  `/tmp` was not 1777 the unprivileged user could not write to it.

- Honest test generation. `replay generate` now takes the behaviour the
  developer confirms: `--expect-status CODE` (200-499), `--expect-json-key
  KEY` (repeatable) and `--boundary`. The generated test asserts exactly that
  status. Without `--expect-status` the candidate is saved as incomplete
  (`generated`, low confidence, a body that fails with `INCOMPLETE`) and
  `replay approve` refuses it. Replay never writes a "status below 500"
  test, and a 5xx expectation is refused.
- Boundary cases (`--boundary`): a top-level integer field captured negative
  also tries `-1`, only when the snapshot shows it, with the confirmed
  expectation applied and an assumption for the reviewer to accept.
- Candidate lifecycle: `generated` -> `needs_review` -> `approved` /
  `rejected` -> `executed` / `failed`, with a per-candidate `history`.
  `replay run` moves approved tests to `executed` or `failed` after a
  completed run and prints the changes; each change is audited.
  `replay review --status` accepts all six states.
- Candidate metadata version 2 (`expected_behavior`, `boundary_cases`,
  `complete`, `history`, `last_run`). Version 1 `pending_review` candidates
  are read as `generated` (incomplete) and must be regenerated with
  `--expect-status` before approval.
- Tests for expected behaviour, boundary derivation, the transition table,
  `record_run`, legacy migration, the `generate` flags and approval of
  incomplete candidates.

- `replay reproduce ID --app module:app` replays the captured request against
  your ASGI app in-process and classifies the result (`REPRODUCED`,
  `PARTIALLY_REPRODUCED`, `NOT_REPRODUCED`, `INSUFFICIENT_INFORMATION`,
  `ENVIRONMENT_MISMATCH`, `EXTERNAL_DEPENDENCY_UNAVAILABLE`,
  `SECURITY_RESTRICTION`) with a comparison table, diagnostics, a time limit
  (`--timeout`), network and subprocess guards, JSON output (`--format json`,
  `--report PATH`) and exit codes 0/1/2/3/4. Python API:
  `replay.replay_engine.reproducer.Reproducer`.

- Snapshots now store a traceback (frames only, no source lines, shortened
  paths) and metadata: capture status, route template, environment, app
  version and git revision (`[app]` config section, `REPLAY_APP_*`).
- `capture_timeout_seconds` is enforced: snapshots are written in a worker
  thread and a slow write never delays the request.
- Observable capture outcomes: `replay.sdk.get_capture_stats()`.
- A final privacy check rejects a snapshot that still holds sensitive data.
- Snapshot IDs are UUIDs and snapshots live in `.replay/snapshots/`.
  (Development layouts from before this change are not read.)

### Changed

- `replay generate` without `--expect-status` no longer produces an
  approvable candidate. Update scripts to pass it (for example
  `--expect-status 422`).
- Candidates at `generated` and `needs_review` are the "open" ones listed by
  default by `replay review`; the old `pending_review` state is gone.
- The `[privacy]` settings are now used by the capture path (before, capture
  always used the default rules).

### Fixed

- `REPLAY_RUN=1` was only honoured when an app was wrapped, so an app that
  instruments itself at import time still recorded replays and test runs as
  new failures. The capture middleware now checks it on every request.

- Capture crashed in production because the real `Redactor` lacked the
  methods the capture layer calls.
- A failure while building a snapshot could replace the app's own exception.
- Requests without a Host header produced an unusable `http:///path` URL.
- Generated tests passed query and header pairs as lists, which broke the
  request; they are now tuples.
- `replay list` and `replay show` crashed on a corrupt snapshot.
- Headers with a credential word in the name (for example `X-Auth-Token`)
  are now redacted.
- `instrument_*()` ignored `configure()`; it now uses the configured settings.
- Approved-test runs no longer add snapshots (`REPLAY_RUN=1`).
- Added `starlette` and `httpx` to the `dev` extra; CI now runs the whole
  test suite.


### Initial scope

- Initial Replay project structure.
- Local-first production failure replay design.
- Privacy and security focused snapshot handling.
- Regression test generation and review workflow.
- Command-line interface entry point.
- `replay init`, `generate`, `review`, `approve`, `reject`, `run`, `report`,
  `reproduce` (with Docker-sandboxed `--execute`) and `clean`.
- `replay.toml` configuration with `REPLAY_*` environment overrides.
- Documentation, two example apps and a full test suite.
