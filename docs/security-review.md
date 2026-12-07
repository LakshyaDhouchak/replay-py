# Security review (0.1.0)

**This is a maintainer self-review, not an independent audit.** No external
party has reviewed Replay. Treat the sandbox as unaudited.

## What was done

- Searched the source for dangerous patterns (`shell=True`, `os.system`,
  `eval`/`exec`, `pickle`/`marshal`, unsafe YAML or archive extraction,
  `mktemp`). None are used in the product code. The generated-test validator
  allows only a short list of imports and rejects names such as `eval`,
  `exec`, `open`, `os`, `sys`, `subprocess`, `socket`, `pickle` and `__import__`.
- Subprocesses are launched with argument lists, never through a shell.
- Snapshot and audit files are created with modes 0600 and directories 0700.
  The audit log opens with `O_NOFOLLOW`. Snapshot IDs are validated before
  any path is built.
- The security test suite (path traversal, permissions, redaction, snapshot
  validation, sandbox backends) passed: see `reports/0.1.0/pytest-output.txt`.
- The native Linux sandbox probe verified end to end on the build host
  (namespaces, seccomp, cgroup limits), and the native-sandbox tests ran and
  passed there. Docker-backend tests were **skipped** because no Docker daemon
  was available (16 tests).
- Strict `mypy` is clean over `src/replay` and `scripts` (151 files).

## Not done

- No independent or external review.
- `pip-audit` was not run (no network). The package has no required runtime
  dependencies; optional extras (FastAPI, Starlette, pytest) are not audited.
- Docker backend not exercised in this environment.
- The sandbox was tested on one kernel and one host. Other kernels, container
  runtimes and cgroup layouts are unverified.
- No fuzzing, and no formal verification of the seccomp filter.

## Known limitations that affect security

- `replay run` executes approved tests with the user's permissions, with no
  sandbox and no network denial. Approval is the control. The manifest check
  detects modification after approval, not a malicious approved test.
- `reproduce --app` runs your app in-process; its guards stop accidents, not
  hostile code.
- Redaction is name and pattern based and cannot catch every secret.
- Snapshots are not encrypted at rest.
- The native sandbox is x86-64 only.
- A sandbox is not a guarantee against host or kernel compromise.

Report vulnerabilities as described in [SECURITY.md](../SECURITY.md).
