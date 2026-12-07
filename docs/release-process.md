# Release process

For maintainers.

## Before tagging

1. Update the version in `pyproject.toml` and `src/replay/constants.py`
   (a test checks they agree) and move the CHANGELOG entry from *Unreleased*
   to the new version with the date.
2. Run the whole suite, with Docker available so the sandbox tests run too:
   `python -m pytest tests -q`.
3. Run the same checks CI runs: `python scripts/check_quality.py` (ruff check,
   ruff format --check and strict mypy on `src/replay` and `scripts`).
4. Build and validate:
   ```bash
   python -m build
   python -m twine check dist/*
   ```
5. Install the wheel into a clean virtual environment and smoke test it:
   `replay --version`, `replay init`, and the
   [starlette example](../examples/starlette-app) end to end.

## Publishing

`.github/workflows/publish.yml` publishes to PyPI with trusted publishing
when a GitHub release is **published** (environment `pypi`, no stored token).
Tag `vX.Y.Z`, create the release from the tag, and approve the `pypi`
environment if protection rules are on.

Other workflows: `tests.yml` (a `quality` job with ruff, ruff format and strict mypy, plus the test job, on every push and PR),
`build.yml` (build and `twine check`), `security.yml` (security scans).

## After release

Verify `pip install replay-py==X.Y.Z` in a fresh environment and bump the
version to the next development number.

## Helper scripts

`scripts/run_acceptance.py` runs the real FastAPI acceptance test (needs
`fastapi`, `uvicorn` and `httpx`; run it before every release and keep the
`reports/acceptance/<timestamp>/` evidence). `verify_package.py`,
`verify_cli.py` and `collect_release_evidence.py` are reserved for automating
the remaining checks and are currently empty.
