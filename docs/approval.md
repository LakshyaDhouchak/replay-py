# Review and approval

A candidate becomes part of your test suite only through `replay approve`.

## States

```
generated ──(--expect-status given)──▶ needs_review ──approve──▶ approved
    │                                       │                        │
    └─────────────── reject ────────────────┴──▶ rejected (final)   │
                                                                     ▼
                                  executed ◀──── replay run ────▶ failed
```

| State | Meaning |
| --- | --- |
| `generated` | Created, but nobody confirmed what the fixed app should return. Incomplete: it cannot be approved. |
| `needs_review` | Complete (expectation confirmed), waiting for a human decision. |
| `approved` | A human approved it; the test is in your suite. |
| `rejected` | A human rejected it, with a reason. Final. |
| `executed` | The approved test ran and passed. |
| `failed` | The approved test ran and failed. |

`replay run` moves approved tests between `executed` and `failed` (a fixed
bug turns `failed` back into `executed`; a regression does the opposite).
Only approved tests move, and only when pytest actually completed: a blocked,
timed-out or crashed run, a skipped test, or a test that has no local
candidate record (for example in a CI checkout) changes nothing. A state
change is written to the audit log; a repeat run in the same state only
updates `last_run` in the candidate metadata.

`replay review` lists `generated` and `needs_review` candidates by default;
use `--all` or `--status STATE` for others.

## Approving

`replay approve NAME` first refuses a `generated` candidate and tells you to
regenerate it with `--expect-status`. Otherwise it shows the candidate:
confidence, expected behaviour, assumptions, evidence. It asks for
confirmation (`--yes` when there is no terminal) and then:

1. checks the candidate file still matches its recorded hash and passes the
   safety validation again (including that the test asserts the confirmed
   status);
2. refuses low confidence without `--accept-low-confidence`;
3. refuses a duplicate (same snapshot or same request fingerprint as an
   already approved test) without `--allow-duplicate`;
4. writes `tests/replay/<name>.py` (override with `--approved-dir`, which
   must stay inside `--project-root`); an existing file with different
   content is never overwritten;
5. adds an entry to `tests/replay/replay_manifest.json` (name, file hash,
   candidate and snapshot IDs);
6. appends an entry to `.replay/logs/audit.jsonl` with the reviewer
   (`--reviewer`, default your OS user) and the expected status.

## Rejecting

`replay reject NAME -r "why"` records the reason in the audit log and marks the
candidate rejected. This works on `generated` and `needs_review` candidates.
A rejected candidate cannot be approved later; generate again with `--force`
after changing the snapshot or options if you need a new one.

## The audit log

One JSON object per line; each entry includes the hash of the previous one.
`replay report` verifies the chain and exits 1 if it is broken. This detects
edits and deletions in the middle of the log. It cannot prevent someone with
write access from replacing the whole log, so keep important history in git
too.

## What to check before approving

- Is the expected status what the fixed application *should* return?
- Does the request still make sense with redacted values replaced?
- If you used `--boundary`: does the same expectation really hold for each
  neighbouring value? Remove any case that does not.
- Does the test need data, fixtures or services the app expects?
- Commit `tests/replay/` including the manifest. Both are needed for `replay run`.
