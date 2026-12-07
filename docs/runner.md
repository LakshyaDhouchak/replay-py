# Running approved tests

`replay run [TEST ...]` is the command for local checks and CI.

## Steps

1. **Integrity.** Each approved test is compared with `replay_manifest.json`.
   If any differs, is missing or unreadable, **nothing runs** and the exit
   code is 3.
2. **Untracked files.** `test_replay_*.py` files in the approved directory that
   are not in the manifest are reported as not run. With `--strict` (default
   when `CI` is set) they fail the run with exit 3.
3. **Execute.** `python -m pytest` runs in a child process from the project
   root, in *your* environment, with a timeout (`--timeout`, default 300 s;
   process group killed on expiry) and an output cap (1 MiB).
4. **Report.** Results come from pytest's JUnit XML; output is printed only
   on problems unless `--show-output`. `--json-report PATH` writes a machine
   readable summary without raw output.

## Environment

The child gets your environment minus variables whose names contain `TOKEN`,
`SECRET`, `PASSWORD`, `PASSWD`, `API_KEY`, `APIKEY`, `PRIVATE_KEY`, `CREDENTIAL` or
`ACCESS_KEY`. Keep one with `--pass-env NAME` (repeatable) or all with
`--keep-env-secrets`. It also sets `PYTHONDONTWRITEBYTECODE=1` and
`REPLAY_RUN=1`; the latter makes `instrument_*()` skip wrapping so test runs
do not create new snapshots.

## Exit codes

0 passed · 1 tests failed · 2 usage · 3 integrity · 4 timeout · 5 runner error ·
6 no tests (with `--fail-on-no-tests`). See [ci](ci.md).

## Not a sandbox

Approved tests run with your permissions. The integrity check ensures they are
the files a reviewer approved; it does not make an approved test harmless.
See [isolation](isolation.md).
