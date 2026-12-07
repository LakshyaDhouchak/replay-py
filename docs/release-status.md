# 0.1.0 release status

What was verified for this release, how, and what was not. Evidence is in
`reports/0.1.0/`.

## Verified (build host: Linux x86-64, offline, Python 3.12.3 and 3.13.18)

| Check | Result |
|---|---|
| Test suite against the wheel installed in a clean venv, Python 3.12.3 | 899 passed, 18 skipped, 0 failed |
| Test suite against the installed package, Python 3.13.18 | 899 passed, 18 skipped, 0 failed |
| Strict mypy (`src/replay`, `scripts`) | no issues in 151 files |
| Native Linux sandbox | available on the build host; its security tests ran and passed |
| Wheel and sdist build | built; wheel has no caches, snapshots or venvs |
| Clean-venv install and CLI smoke (`--version`, `init`, `list`, `clean --dry-run`) | wheel on 3.12 and 3.13; sdist on 3.13 |
| Red-then-green regression workflow on a real Starlette app (`tests/e2e`) | passes |
| Benchmarks | measured, see [performance](performance.md) |

Notes on method: on 3.12 the test dependencies (pytest, starlette) were the
pure-Python copies from the 3.13 environment because nothing could be
downloaded. The sdist install used `--no-build-isolation` for the same
reason. Wheel and sdist were built with `setuptools.build_meta` directly
because the `build` frontend was not installed. Full logs:
`reports/0.1.0/`.

## Skipped tests (every one explained)

- 16 Docker-backend tests: no Docker daemon on the build host. They need a
  local engine and the pinned image; maintainers must run them.
- 1 test needs `httpx` and 1 needs `fastapi`: not installed on the build host.

## Not verified

- **The FastAPI acceptance workflow** (`scripts/run_acceptance.py`) was not
  run: it needs FastAPI, uvicorn and httpx, and the build host had no network.
  The Starlette-based end-to-end tests do pass but do not reintroduce the bug a second time as the specification's step 14-15 describe. Run the acceptance script (or
  the `Acceptance` workflow) before relying on the full orders scenario.
- Docker sandbox backend behaviour.
- `ruff check` / `ruff format --check`: ruff was not installable here.
- `pip-audit`.
- Ubuntu 24.04 specifically (the build host is a different Linux image).
- The GitHub Actions workflows have never run.
- No PyPI upload was attempted; the package is not on PyPI.

## Deviations from the original specification

- Build backend is setuptools, not Hatchling.
- No required runtime dependencies; Typer, Rich, respx are not used. The CLI
  uses the standard library.
- `replay run` does not sandbox approved tests or deny network (documented in
  [limitations](limitations.md)).
- `replay run` uses exit codes 4-6 for timeout, runner error and no tests,
  where the specification reserves 4 for "not found". Other commands follow
  the 0-4 table. See the [CLI reference](cli-reference.md).
- Not an independent security audit ([security-review](security-review.md)).

0.1.0 is an alpha. It is not the specification's 1.0.
