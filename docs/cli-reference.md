# CLI reference

```
replay [--version] [--config PATH] COMMAND ...
```

`--config PATH` uses that settings file instead of `./replay.toml`.
See [configuration](configuration.md) for precedence.

Unless stated otherwise, commands exit **0** on success, **1** on a runtime
error and **2** on invalid usage.

`show`, `reproduce` and `generate` take the snapshot ID positionally **or** as
`--snapshot ID` (giving both with different values, or neither, is exit 2).

### Exit codes at a glance

0-2 mean the same everywhere. 3 and above are command specific and are listed
in each command's table; they are deliberately not unified, so existing CI
scripts keep working.

| Code | `run` | `reproduce --app` | other commands |
| --- | --- | --- | --- |
| 0 | all passed | reproduced | success |
| 1 | tests failed | partially / not reproduced | runtime error |
| 2 | usage | usage | usage |
| 3 | integrity problem (or strict violation) | could not decide | n/a |
| 4 | timeout | timeout | n/a |
| 5, 6 | runner error, no tests (`--fail-on-no-tests`) | n/a | n/a |

## init

`replay init [--storage-dir DIR] [--project-root DIR] [--force]`

Writes `replay.toml`, creates the private storage directory, and in a git
project adds it to `.gitignore`. An existing `replay.toml` with different
contents is kept unless `--force`. The storage directory must be relative and
must not be, or sit inside, a symlink.

## list

`replay list` shows stored snapshots: ID, method, status, failure type,
capture time. A corrupt snapshot is reported without hiding the others.

## show

`replay show SNAPSHOT_ID` prints one snapshot (already redacted).

## generate

`replay generate SNAPSHOT_ID [--expect-status CODE] [--expect-json-key KEY]...
[--boundary] [--app MODULE:ATTRIBUTE] [--stdout] [--force]`

Creates a candidate in `.replay/generated/` (`<test_name>.py` plus a `.json`
metadata file).

- `--expect-status CODE`: the status the **fixed** app should return
  (200-499; 5xx is refused). Without it the candidate is saved as
  `generated` (incomplete, low confidence) and cannot be approved. With it
  the state is `needs_review`.
- `--expect-json-key KEY`: also require this top-level JSON response key.
  Repeatable. Needs `--expect-status`.
- `--boundary`: add neighbouring requests where the snapshot supports them
  (a top-level integer captured negative also gets `-1`). Needs
  `--expect-status`.
- `--app`: import path of your ASGI app; without it the test uses a `client`
  fixture.
- `--force` replaces a different unreviewed candidate; an incomplete one is
  replaced by a complete one without it. Reviewed candidates are never
  overwritten. `--stdout` prints the test and saves nothing.

Re-running with identical options is idempotent. Exit 2 for an invalid
expectation (for example `--expect-status 500`, or `--expect-json-key`
without `--expect-status`). See [generation](generation.md).

## review

`replay review [IDENTIFIER] [--all] [--status STATE]`

`STATE` is one of `generated`, `needs_review`, `approved`, `rejected`,
`executed`, `failed`. Without an argument lists candidates that still need
action (`generated` and `needs_review`). With a test name
(`test_replay_...`) or candidate ID (`cand_...`) shows confidence,
assumptions, evidence and the full source.

## approve

`replay approve IDENTIFIER [-y] [--reviewer NAME] [--project-root DIR]
[--approved-dir DIR] [--accept-low-confidence] [--allow-duplicate]`

Shows the candidate, asks for confirmation, then writes the test to
`tests/replay/` (or `--approved-dir`), updates the manifest and audit log.
Without a terminal, `--yes` is required. Refuses an incomplete (`generated`)
candidate, with the `generate --expect-status` command to finish it, and a
candidate whose files no
longer match their recorded hash, one that fails re-validation, a
low-confidence one without `--accept-low-confidence`, and a duplicate of an
approved test without `--allow-duplicate`. See [approval](approval.md).

## reject

`replay reject IDENTIFIER -r REASON [--reviewer NAME]` marks the candidate
rejected (final) and records the reason. Works on `generated` and
`needs_review` candidates.

## run

`replay run [TEST ...] [--project-root DIR] [--approved-dir DIR]
[--timeout SECONDS] [--ci] [--strict|--no-strict] [--fail-on-no-tests]
[--pass-env NAME] [--keep-env-secrets] [--json-report PATH] [--show-output]`

Verifies approved tests against the manifest, then runs them with pytest in
your own environment. `--ci` forces CI behaviour (strict manifest checking,
exit 3 for replay-named test files that are not approved) even when no CI
variable is set; `--ci --no-strict` lets you opt out of the strictness only. Pytest output is shown only when something goes wrong
unless `--show-output`.

| Exit | Meaning |
| --- | --- |
| 0 | All approved tests passed (or none exist, unless `--fail-on-no-tests`) |
| 1 | One or more tests failed |
| 2 | Usage error |
| 3 | Integrity problem: an approved file was modified (nothing ran), or, in strict mode, untracked `test_replay_*.py` files exist |
| 4 | Timeout (default 300 s) |
| 5 | Runner error |
| 6 | No approved tests and `--fail-on-no-tests` was given |

`--strict` is on by default when `CI` is set. Environment variables whose
names look like credentials (TOKEN, SECRET, PASSWORD, API_KEY, ...) are
removed from the test process; `--pass-env NAME` keeps one, `--keep-env-secrets`
keeps all. `--json-report` writes a machine-readable report without raw test
output. After a completed run, approved tests move to `executed` or `failed`
(see [approval](approval.md)); the changes are printed. See [runner](runner.md).

## report

`replay report [--format text|json] [--output PATH] [--project-root DIR]
[--approved-dir DIR]`

Counts snapshots, candidates and approved tests and verifies the audit log.
Exits 1 if the audit log fails verification. `--output` also writes the JSON
report to a file.

## reproduce

`replay reproduce SNAPSHOT_ID [--app MODULE:ATTR [--timeout S] [--format text|json] [--report PATH] [--project-root DIR]]`
`replay reproduce SNAPSHOT_ID --execute [--sandbox docker|linux] --workspace DIR --command CMD ...`

Without `--app` or `--execute`: verifies the snapshot's integrity and schema
and prints a summary. Nothing runs.

With `--app`: replays the captured request against your ASGI app in-process and
classifies the result as `REPRODUCED`, `PARTIALLY_REPRODUCED`,
`NOT_REPRODUCED`, `INSUFFICIENT_INFORMATION`, `ENVIRONMENT_MISMATCH`,
`EXTERNAL_DEPENDENCY_UNAVAILABLE` or `SECURITY_RESTRICTION`. Exit codes: 0
reproduced, 1 partially or not reproduced, 2 usage, 3 could not decide, 4
timeout. `--timeout`, `--report`, `--format` and `--project-root` apply only
with `--app`.

With `--execute`: runs the command you give in the sandbox chosen with `--sandbox`
(`docker`, the default, or `linux`; no network, read-only workspace, never an
automatic fallback), and exits 0 if the command exits 0. `--command` must be
the last option; everything after it is the command. `--workspace` and
`--command` are refused without `--execute`. `--app` and `--execute` cannot be
combined.

See [reproduction](reproduction.md) and [isolation](isolation.md).

## clean

`replay clean [--older-than-days N] [--dry-run | --delete [-y]]`

Lists snapshots older than `storage.retention_days` (or `N`). Dry run unless
`--delete`; `--dry-run` states that explicitly and conflicts with `--delete`
(exit 2). `--delete` which asks first (`--yes` skips the prompt, required without a
terminal). Snapshots that fail integrity checks are never deleted
automatically.
