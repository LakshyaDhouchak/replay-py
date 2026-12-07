"""Package metadata and syntax agree with the supported Python versions."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _minimum() -> tuple[int, int]:
    match = re.match(r">=\s*(\d+)\.(\d+)", PYPROJECT["project"]["requires-python"])
    assert match, "requires-python must start with >=X.Y"
    return int(match[1]), int(match[2])


def test_running_python_is_supported():
    assert sys.version_info[:2] >= _minimum()


def test_classifiers_include_the_minimum_version():
    major, minor = _minimum()
    assert (
        f"Programming Language :: Python :: {major}.{minor}"
        in (PYPROJECT["project"]["classifiers"])
    )


def test_source_parses_at_the_minimum_version():
    major, minor = _minimum()
    for path in sorted((PROJECT_ROOT / "src" / "replay").rglob("*.py")):
        ast.parse(
            path.read_text(encoding="utf-8"),
            filename=str(path),
            feature_version=(major, minor),
        )


def test_runtime_has_no_third_party_dependencies():
    assert PYPROJECT["project"]["dependencies"] == []
