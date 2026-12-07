"""Scrubbed environment for sandboxed commands.

Nothing from the host environment is inherited: tokens, cloud credentials and
proxy settings never reach the command.
"""

from __future__ import annotations

SANDBOX_PATH = "/usr/local/bin:/usr/bin:/bin"


def sandbox_environment() -> dict[str, str]:
    return {
        "PATH": SANDBOX_PATH,
        "HOME": "/tmp",
        "TMPDIR": "/tmp",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONHASHSEED": "0",
    }
