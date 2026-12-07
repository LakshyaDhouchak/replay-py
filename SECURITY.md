# Security policy

## Supported versions

Only the latest 0.x release receives security fixes.

## Reporting a vulnerability

Please report privately, not in a public issue or pull request. Use GitHub's
"Report a vulnerability" (private security advisory) on the repository's
Security tab.

Include what you found, the Replay version, steps to reproduce, and the
impact you expect. Do not include real secrets or personal data; use fake ones.

We aim to acknowledge a report within 5 working days and to tell you what we
plan to do within 14 days. Please allow time for a fix before disclosing.

## What counts

Examples we want to hear about: secrets that survive redaction in a documented
case, a captured value that becomes executable code in a generated test, a way
to run an unapproved or modified test through `replay run`, path traversal or
symlink escapes, sandbox escapes in `reproduce --execute`, terminal control
characters that reach the screen.

Known gaps are listed in [docs/limitations.md](docs/limitations.md) and the
design in [docs/threat-model.md](docs/threat-model.md).
