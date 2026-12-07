"""Every module imports cleanly, and the version is consistent."""

from __future__ import annotations

import importlib
import pkgutil
import tomllib
from pathlib import Path

import pytest

import replay

PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Modules that legitimately need an optional framework.
_OPTIONAL = {"replay.integrations.fastapi"}


def _module_names() -> list[str]:
    return sorted(
        info.name
        for info in pkgutil.walk_packages(replay.__path__, prefix="replay.")
        if not info.name.endswith("__main__")
    )


@pytest.mark.parametrize("name", _module_names())
def test_module_imports(name):
    try:
        importlib.import_module(name)
    except ImportError:
        if name in _OPTIONAL:
            pytest.skip(f"{name} needs an optional dependency")
        raise


def test_version_matches_pyproject():
    data = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert replay.__version__ == data["project"]["version"]
