# Good first issues

Small, well-bounded tasks for new contributors. Open an issue to claim one.

- Add more default secret patterns to `privacy/secrets.py` with tests for
  each pattern and for false positives.
- Add a `--format json` option to `replay list` (it currently has no options), with a stable schema.
- Improve the error message when `--app module:app` cannot be imported.
- Add a troubleshooting entry for each documented `SandboxBackend` unavailable reason.
- Add a Starlette example test that exercises the capture-to-run workflow.
- Document `REPLAY_*` environment variables in a single table in docs/configuration.md.
- Add tests for unusual but valid HTTP methods in request reconstruction.
