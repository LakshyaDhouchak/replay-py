# Test generation

`replay generate SNAPSHOT_ID --expect-status CODE [--app MODULE:ATTRIBUTE]`
turns a snapshot into a *candidate*: a pytest file plus metadata, saved in
`.replay/generated/`.

## You say what "fixed" means

A failure tells Replay what went wrong, not what is right. Replay therefore
never guesses the expected behaviour:

- `--expect-status 422` is the HTTP status the **fixed** application should
  return for this request (200-499). The generated test asserts exactly that
  status.
- `--expect-json-key detail` (repeatable, needs `--expect-status`) also
  requires that top-level key in the JSON response.
- A 5xx expectation is refused. A test that expects the server to fail locks
  the bug in, and a vague "status below 500" check cannot tell a fix from a
  different bug. Replay never writes that check.

Without `--expect-status` the candidate is still saved, but it is
**incomplete**: its state is `generated`, its confidence is forced to *low*,
its test body only calls `pytest.fail("INCOMPLETE ...")`, and
`replay approve` refuses it. Finish it by running `generate` again with
`--expect-status`; that replaces the incomplete candidate without `--force`.

## What the test does

1. Builds the original request from the snapshot (method, path, query,
   headers that are safe to send, JSON or text body).
2. Sends it to your app through Starlette's `TestClient`
   (`raise_server_exceptions=False`, so a crash becomes a 500 response).
3. Asserts `response.status_code == EXPECTED_STATUS` and, if given, that each
   `EXPECTED_JSON_KEYS` entry is present in the JSON object returned.

Where the app comes from:
- `--app myapp.main:app`: the test imports it with `importlib`.
- no `--app`: the test expects a `client` fixture from your `conftest.py`.

If the expected status equals the status that was captured, the candidate
carries an assumption saying the test may already pass on the unfixed app.

## Boundary cases (`--boundary`)

`--boundary` adds requests next to the captured one, but only where the
snapshot itself shows a value at an edge. Replay does not invent inputs.
Today there is one rule: a **top-level integer field of a JSON body that was
captured negative** also gets the nearest negative integer, `-1` (skipped if
the capture was already `-1`). Floats, strings, booleans, nested fields,
redacted values and query strings are never used; at most 5 cases are added.

Each neighbouring request must produce the **same expected response** you
confirmed. Replay cannot know that, so the candidate lists it as an
assumption, and costs 5 confidence points. Remove any case that does not hold
before approving. `--boundary` needs `--expect-status`. When the snapshot
gives no evidence, no case is added and the command says so.

## Lifecycle

```
GENERATED ──expected behaviour confirmed──▶ NEEDS_REVIEW ──approve──▶ APPROVED
    │                                            │                        │
    └──────────────reject─────────────▶ REJECTED ◀──reject                │
                                                         replay run ──────┤
                                                    EXECUTED ◀──pass/fail──▶ FAILED
```

`replay generate` stores a candidate as `generated` (no expectation) or
`needs_review` (expectation given). See [approval](approval.md) for the
rest. Each candidate keeps a `history` of its states.

## Confidence

Each candidate gets a score and a level: **high** (75+), **medium** (45+),
**low**. Deductions: expected behaviour not confirmed (40, forces low),
redacted values (30), request body not replayable (35, forces low), request
limitations (10), boundary cases (5), no traceback (10), no app target (10).
Low candidates need `--accept-low-confidence` to approve. Confidence says how
faithfully the test reproduces the request; it does not say the test is
correct.

## Assumptions and evidence

`replay review NAME` lists what Replay assumed (the app is importable, backing
services are prepared, redacted values may matter, credentials are not copied,
boundary cases hold) and the evidence it used (request shape, body kind,
failure type, which fields triggered a boundary case).

## Candidate files

- `<test_name>.py`, test names look like `test_replay_<snapshot>_<hash>`.
- `<test_name>.json` (metadata version 2): candidate ID (`cand_` + 16 hex),
  status, `complete`, `expected_behavior`, `boundary_cases`, `history`,
  confidence, source hash, snapshot ID and a request fingerprint.

Candidates written by an earlier version (`pending_review`, metadata version
1) have no confirmed expectation, so they load as `generated` (incomplete).
Run `replay generate` again with `--expect-status` to finish them.

Generation is idempotent for the same snapshot and options. `--force`
replaces a different unreviewed candidate; approved, rejected, executed and
failed candidates are never overwritten. `--stdout` previews without saving.

## Safety

The source comes from a fixed template; captured data appears only as
literals; the result is AST-validated (allowed imports: `__future__`,
`pytest`, `importlib`, `starlette.testclient`; no `eval`, `open`, `os`,
`subprocess`, ...) and size limited. The validator also rejects a weak
"status below 500" assertion in a complete test. Generation never runs the
test. See [security](security.md).
