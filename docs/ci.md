# Using Replay in CI

The point of approved regression tests is that CI fails if the bug returns.
`replay run` is the CI entry point; it exits non-zero on any problem.

## Minimal GitHub Actions job

```yaml
- uses: actions/checkout@v4
- uses: actions/setup-python@v5
  with: { python-version: "3.12" }
- run: pip install -r requirements.txt && pip install -e /path/to/replay-py
- run: replay run --fail-on-no-tests --json-report replay-report.json
- uses: actions/upload-artifact@v4
  if: always()
  with: { name: replay-report, path: replay-report.json }
```

Install Replay and your app's dependencies in the same job: the tests import
your app. (Replay is not on PyPI yet, so install from your checkout or a wheel.)

## What CI mode changes

- `CI=true` (or a known provider variable such as `GITHUB_ACTIONS`,
  `GITLAB_CI`, `CIRCLECI`, `BUILDKITE`, `TF_BUILD`, `JENKINS_URL`) turns
  `--strict` on: `test_replay_*.py` files that are not in the manifest fail
  the run (exit 3). Pass `--no-strict` to opt out.
- On GitHub Actions, integrity problems and failures are emitted as workflow
  annotations.

## Exit codes in a pipeline

| Code | Meaning | Typical action |
| --- | --- | --- |
| 0 | passed | continue |
| 1 | a regression test failed | the bug is back or the test is wrong |
| 3 | an approved file was changed, or an untracked replay test exists | review the diff; re-approve through `replay approve` |
| 4 | timeout | raise `--timeout` or investigate a hang |
| 5 | runner error (pytest missing, crash) | fix the environment |
| 6 | no approved tests (only with `--fail-on-no-tests`) | you probably forgot to commit `tests/replay/` |

## Rules of thumb

- Commit `tests/replay/` **and** `replay_manifest.json` together.
- Do not commit `.replay/`; CI does not need snapshots.
- Never edit an approved test by hand. A hand edit changes its hash and
  `replay run` will block everything (exit 3). To change a test, reject or
  replace it and approve a new candidate.
- Credentials in the CI environment are removed from the test process by
  default. If your app needs, say, `DATABASE_URL`, it is kept; if it needs
  `DB_PASSWORD`, pass it with `--pass-env DB_PASSWORD`.
- Don't run `replay approve` in CI; approval is a human decision.
