# Threat model

## Assets
1. Secrets and personal data in production requests.
2. The integrity of your test suite and CI.
3. Your development machine.

## Trust boundaries
- **Untrusted:** everything in a captured request and response, including
  method, path, query, headers, body and exception messages. An attacker who
  can send your app a request controls this data.
- **Trusted after review:** an approved test, once a person has read it.
- **Local trust:** whoever can write to your project directory (and
  `.replay/`) is trusted like any developer on the machine.

## Threats and mitigations

| Threat | Mitigation |
| --- | --- |
| Secrets persisted to disk | Redaction before write; 0600/0700 permissions; `.gitignore` entry; retention cleanup |
| Attacker-crafted request becomes code in a generated test (code injection) | Fixed template; data embedded only as literals; AST validation; human review; hostile-value tests |
| Attacker-crafted text attacks the reviewer's terminal | Control characters stripped from displayed data |
| Candidate or snapshot edited between generation and approval | Hash checks at approval; snapshot digest on read |
| Approved test edited after approval (e.g. in a PR) | Manifest hash check; `replay run` runs nothing on mismatch; `--strict` flags untracked `test_replay_*.py` |
| Audit log rewritten | Hash chain verified by `replay report` (detects edits; does not stop a user who rewrites the whole file) |
| Path traversal or symlink tricks in storage, approved directory or config | Resolved-path containment checks; symlinks refused |
| Redaction bug or missed field lets a secret reach disk | Final check on the finished snapshot rejects it; location-only messages |
| Capture failure breaks production | Capture errors are caught and logged; the app's own behavior wins |
| Slow disk stalls requests | Snapshot written in a worker thread with a timeout; the request never waits longer |
| Resource exhaustion by huge bodies | Body, header, snapshot and output limits; run timeout |
| Running replayed commands harms the host | `reproduce --execute` runs only in a sandbox (Docker with a pinned image, or the native Linux backend: namespaces, pivoted read-only root, seccomp, cgroups): no network, read-only workspace, no fallback |

## Out of scope
- A malicious developer or compromised machine with write access to the
  project and `.replay/`.
- A malicious dependency in your application environment (approved tests run
  in it).
- Data that redaction cannot recognize ([privacy](privacy.md)).
- Anyone who can read `.replay/` as your user.
