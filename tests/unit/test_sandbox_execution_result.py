"""Tests for structured sandbox execution results."""

import pytest

from replay.sandbox.backend import SandboxExecutionResult


def test_result_stores_exit_code_and_output() -> None:
    result = SandboxExecutionResult(
        exit_code=3,
        stdout=b"output",
        stderr=b"error",
        duration_seconds=1.25,
    )

    assert result.exit_code == 3
    assert result.stdout == b"output"
    assert result.stderr == b"error"
    assert result.duration_seconds == 1.25


def test_result_defaults_to_empty_output() -> None:
    result = SandboxExecutionResult(exit_code=0)

    assert result.stdout == b""
    assert result.stderr == b""
    assert result.duration_seconds == 0.0


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("exit_code", "0", "exit_code"),
        ("stdout", "text", "stdout"),
        ("stderr", "text", "stderr"),
        ("duration_seconds", -1.0, "duration_seconds"),
    ],
)
def test_result_rejects_invalid_values(
    field: str,
    value: object,
    message: str,
) -> None:
    values: dict[str, object] = {"exit_code": 0}
    values[field] = value

    with pytest.raises(ValueError, match=message):
        SandboxExecutionResult(**values)
