"""Limits and environment rules for running approved tests."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

_SENSITIVE_PARTS = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "API_KEY",
    "APIKEY",
    "PRIVATE_KEY",
    "CREDENTIAL",
    "ACCESS_KEY",
)

# Environment variables that can change how pytest behaves or inject code.
_ALWAYS_REMOVED = frozenset({"PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONSTARTUP", "PYTHONINSPECT"})

_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class ExecutionPolicy:
    """Settings for ``ReplayRunner``.

    Approved tests run in the caller's own Python environment, because they
    must import the real application and its dependencies. The policy
    limits time and output, scrubs credential-looking environment
    variables, and decides how strictly unlisted files are treated.
    """

    timeout_seconds: float = 300.0
    max_output_bytes: int = 1_048_576
    scrub_secrets: bool = True
    pass_env: tuple[str, ...] = ()
    fail_on_untracked: bool = False
    fail_on_no_tests: bool = False

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        if self.max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be greater than zero")
        for name in self.pass_env:
            if not _ENV_NAME.fullmatch(name):
                raise ValueError(f"invalid environment variable name: {name!r}")


def build_environment(
    policy: ExecutionPolicy,
    base: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Environment for the test process."""
    source = dict(os.environ if base is None else base)
    allowed = set(policy.pass_env)
    result: dict[str, str] = {}

    for name, value in source.items():
        if name.upper() in _ALWAYS_REMOVED:
            continue
        if (
            policy.scrub_secrets
            and name not in allowed
            and any(part in name.upper() for part in _SENSITIVE_PARTS)
        ):
            continue
        result[name] = value

    result["PYTHONDONTWRITEBYTECODE"] = "1"
    result["REPLAY_RUN"] = "1"
    return result
