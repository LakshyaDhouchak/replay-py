"""Static safety checks for generated test source."""

from __future__ import annotations

import ast

from replay.exceptions import GenerationError
from replay.generators.expectation import (
    MAX_EXPECTED_STATUS,
    MIN_EXPECTED_STATUS,
)

_ALLOWED_IMPORTS = frozenset({"__future__", "pytest", "importlib", "starlette.testclient"})

_FORBIDDEN_NAMES = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "input",
        "os",
        "sys",
        "subprocess",
        "socket",
        "shutil",
        "ctypes",
        "pickle",
        "marshal",
        "builtins",
    }
)


_ORDERING_OPERATORS = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
_EXPECTED_NAME = "EXPECTED_STATUS"


def _is_status_check(node: ast.Compare) -> bool:
    """``<something>.status_code ==/!= EXPECTED_STATUS`` in either order."""
    if len(node.ops) != 1 or not isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
        return False
    sides = (node.left, node.comparators[0])
    has_attribute = any(
        isinstance(side, ast.Attribute) and side.attr == "status_code" for side in sides
    )
    has_name = any(isinstance(side, ast.Name) and side.id == _EXPECTED_NAME for side in sides)
    return has_attribute and has_name


def _expected_status_literal(tree: ast.Module) -> int:
    """The EXPECTED_STATUS constant, which must be a plain 200-499 integer."""
    found: list[ast.expr] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == _EXPECTED_NAME for target in node.targets
        ):
            found.append(node.value)

    if len(found) != 1:
        raise GenerationError(
            "the test does not assert a confirmed status: it needs exactly "
            f"one {_EXPECTED_NAME} constant"
        )

    value = found[0]
    if (
        not isinstance(value, ast.Constant)
        or isinstance(value.value, bool)
        or not isinstance(value.value, int)
        or not MIN_EXPECTED_STATUS <= value.value <= MAX_EXPECTED_STATUS
    ):
        raise GenerationError(
            f"{_EXPECTED_NAME} must be an integer from "
            f"{MIN_EXPECTED_STATUS} to {MAX_EXPECTED_STATUS}"
        )
    return value.value


def validate_generated_source(
    source: str,
    *,
    max_bytes: int,
    require_expectation: bool = False,
) -> None:
    """Raise GenerationError unless the source has the expected safe shape.

    Ordering comparisons (``<``, ``>``...) are never allowed: they are how
    a weak "status below 500" check is written. With
    ``require_expectation`` the test must also assert its confirmed status
    exactly, which is what approval demands.
    """
    if len(source.encode("utf-8")) > max_bytes:
        raise GenerationError("generated test exceeds the size limit")

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise GenerationError("generated test is not valid Python") from exc

    test_functions = 0

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in _ALLOWED_IMPORTS:
                    raise GenerationError(
                        f"generated test imports disallowed module {alias.name!r}"
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level or node.module not in _ALLOWED_IMPORTS:
                raise GenerationError(f"generated test imports disallowed module {node.module!r}")
        elif isinstance(node, ast.Assign):
            pass
        elif (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            pass
        elif isinstance(node, ast.FunctionDef):
            if node.name.startswith("test_"):
                test_functions += 1
                if [a.arg for a in node.args.args] != ["client"]:
                    raise GenerationError("generated test must take only the 'client' fixture")
        else:
            raise GenerationError(f"generated test has unexpected top-level {type(node).__name__}")

    if test_functions != 1:
        raise GenerationError("generated test must contain exactly one test function")

    for walked in ast.walk(tree):
        if isinstance(walked, ast.Compare) and any(
            isinstance(op, _ORDERING_OPERATORS) for op in walked.ops
        ):
            raise GenerationError(
                "generated test uses a range comparison; weak checks such "
                "as 'status below 500' are not allowed"
            )
        if isinstance(walked, ast.Name) and walked.id in _FORBIDDEN_NAMES:
            raise GenerationError(f"generated test uses forbidden name {walked.id!r}")
        if isinstance(walked, ast.Attribute) and (
            walked.attr in _FORBIDDEN_NAMES or walked.attr.startswith("__")
        ):
            raise GenerationError(f"generated test uses forbidden attribute {walked.attr!r}")

    if require_expectation:
        _expected_status_literal(tree)
        has_exact_check = any(
            isinstance(node, ast.Compare) and _is_status_check(node) for node in ast.walk(tree)
        )
        has_assert = any(isinstance(n, ast.Assert) for n in ast.walk(tree))
        if not (has_exact_check and has_assert):
            raise GenerationError(
                f"the test never asserts that the response status equals {_EXPECTED_NAME}"
            )
