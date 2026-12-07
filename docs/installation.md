# Installation

Replay (distribution name `replay-py`) needs **Python 3.12 or newer** and has
no runtime dependencies.

It is not published to PyPI yet. Install from a checkout:

```bash
git clone <repository-url> replay-py
cd replay-py
python -m venv .venv && source .venv/bin/activate
pip install -e .
replay --version
```

Install into the **same environment as your application**. `replay run`
executes approved tests with that environment's Python, so your app and its
dependencies must be importable there.

## Optional extras

```bash
pip install -e ".[fastapi]"   # fastapi for instrument_fastapi
pip install -e ".[all]"       # fastapi + starlette + pytest
```

The generated tests use Starlette's `TestClient`, which comes with Starlette
(FastAPI depends on it). Depending on your Starlette version it may also
require `httpx`; if `pytest` reports a missing `httpx`, install it.

## Optional: Docker

Only `replay reproduce --execute` uses a sandbox: Docker (default) or the
native Linux backend (`--sandbox linux`, no Docker needed). Everything else
works without either. See [isolation](isolation.md).

## Developing Replay itself

```bash
pip install -e ".[dev]"
python -m pytest tests -q
```

Docker-dependent tests are skipped automatically when Docker is unavailable.

## Platform

Developed and tested on Linux. The core (capture, generate, approve, run)
is plain Python, but other platforms are untested.
