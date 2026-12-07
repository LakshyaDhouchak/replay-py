# FastAPI example

A small orders service with one deliberate bug: `POST /orders` with a negative
`quantity` returns HTTP 500. `app.py` exposes `app`, the wrapped version of the
FastAPI app `api`; always serve `app`.

> Status: the end-to-end run is automated by `scripts/run_acceptance.py`
> (see below). Until that script has been run on a machine with FastAPI and
> uvicorn installed and its evidence kept, treat this example as unverified.

```bash
pip install -r requirements.txt && pip install -e "../..[fastapi]"
replay init
uvicorn app:app &
curl -X POST localhost:8000/orders -H 'content-type: application/json' \
     -d '{"item":"book","quantity":-3,"total":10}'
replay list
replay generate <snapshot-id> --app app:app --expect-status 422
replay review
replay approve <test-name>        # add --accept-low-confidence only if asked
replay run                        # fails while the bug exists
```

Fix: raise `HTTPException(422)` when `quantity <= 0` (at the
`REPLAY-FIX-POINT` comment), then `replay run` again. FastAPI validates the
body first, so the bad quantity reaches your code only because the model
allows it.

## Automated acceptance run

From the repository root, with `pip install -e ".[dev,fastapi]" uvicorn httpx`:

```bash
python scripts/run_acceptance.py
```

It starts uvicorn, sends a real HTTP request, captures the failure, generates
and approves a test, runs it (fails), applies the fix and runs it (passes),
reintroduces the bug and runs it (fails again), and writes the evidence to
`reports/acceptance/<timestamp>/`.
