# Starlette example

A tiny orders service with one deliberate bug: `POST /orders` with
`"quantity": 0` divides by zero and returns HTTP 500. `app.py` wraps the app
with `instrument_starlette`.

Needs Replay installed (`pip install -e ../..`) and `pip install -r requirements.txt`.
Run everything from this directory, in a copy if you want to keep it clean:

```bash
git init -q                       # optional: lets `replay init` update .gitignore
replay init
python simulate_failure.py        # sends the failing request in-process
replay list                       # note the snapshot id
replay show <snapshot-id>         # token, cookie, bearer and password are [REDACTED]
replay generate <snapshot-id> --app app:app --expect-status 422
replay review                     # note the test name
replay approve <test-name>        # confirm at the prompt
replay run                        # exit 1: the bug is caught
```

The candidate is *medium* confidence (70/100): the request contained redacted
values. Read its assumptions with `replay review <test-name>` before approving.
The stored traceback is in `.replay/snapshots/<id>.json` under `failure`.

Fix the bug in `app.py`:

```python
if payload["quantity"] <= 0:
    return JSONResponse({"error": "quantity must be positive"}, status_code=422)
```

```bash
replay run                        # exit 0
```

To use a real server instead: `uvicorn app:app`, then
`curl -X POST localhost:8000/orders -H 'content-type: application/json' -d '{"item":"book","quantity":0,"total":10}'`.
