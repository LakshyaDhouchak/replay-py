# Contributing

Thanks for helping. Replay handles captured production data and generates code
that people run, so changes are judged first on safety, then on usefulness.

## Setup

```bash
git clone <repository-url> && cd replay-py
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests -q
```

Docker tests skip automatically when Docker is unavailable.

## Before you open a pull request

- Add or update tests. Bug fixes need a test that fails without the fix.
- Run `python -m pytest tests -q`, `ruff check .`,
  `ruff format --check .` (run `ruff format .` to fix) and `mypy src/replay scripts`, or run them all with
  `python scripts/check_quality.py` (`--fix` applies ruff fixes and formatting).
- Update the docs in `docs/` and the CHANGELOG when behavior changes.
- Keep runtime dependencies at zero. Optional integrations go in an extra.

## Ground rules

- **Fail closed.** If something cannot be verified, refuse; don't guess.
- **No code from data.** Captured data may only reach generated tests as
  validated literals.
- **No network access** from Replay itself.
- **Redact before write.** Nothing unredacted touches disk.
- **Humans approve.** Don't add automatic promotion of candidates.
- Test with hostile input: control characters, huge values, symlinks, `..`.

## Layout

See [docs/architecture.md](docs/architecture.md). Tests mirror the layout under
`tests/` (`unit`, `integration`, `security`, `e2e`, `performance`,
`compatibility`); shared ASGI helpers are in `tests/asgi_helpers.py`.

## Security issues

Do not open a public issue. Follow [SECURITY.md](SECURITY.md).

## Conduct

Participation is governed by the [Code of Conduct](CODE_OF_CONDUCT.md).

Small starter tasks are listed in [docs/good-first-issues.md](docs/good-first-issues.md).
