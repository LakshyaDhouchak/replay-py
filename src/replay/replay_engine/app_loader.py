"""Import an ASGI application from a ``module:attribute`` target."""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path
from typing import Any

from replay.exceptions import ReplayExecutionError

_TARGET = re.compile(
    r"^(?P<module>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)"
    r":(?P<attribute>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)$"
)


class AppImportError(ReplayExecutionError):
    """The application could not be imported (an environment problem)."""


def parse_target(target: str) -> tuple[str, str]:
    """Split ``package.module:attribute`` after strict validation."""
    if not isinstance(target, str) or not (match := _TARGET.fullmatch(target)):
        raise ReplayExecutionError("app target must look like 'package.module:attribute'")
    return match["module"], match["attribute"]


def load_app(target: str, *, project_root: Path | None = None) -> Any:
    """Import and return the ASGI app named by ``target``.

    Importing runs your application's module-level code, exactly as
    starting your server or running your tests does. The project root is
    placed on ``sys.path`` only for the duration of the import.
    """
    module_name, attribute = parse_target(target)
    root = str((project_root or Path.cwd()).resolve())

    added = root not in sys.path
    if added:
        sys.path.insert(0, root)

    try:
        module = importlib.import_module(module_name)
        value: Any = module
        for part in attribute.split("."):
            value = getattr(value, part)
    except ImportError as exc:
        raise AppImportError(f"cannot import {module_name!r}: {type(exc).__name__}: {exc}") from exc
    except AttributeError as exc:
        raise AppImportError(f"module {module_name!r} has no attribute {attribute!r}") from exc
    except Exception as exc:  # the app's import-time code failed
        raise AppImportError(
            f"importing {module_name!r} raised {type(exc).__name__}: {exc}"
        ) from exc
    finally:
        if added and root in sys.path:
            sys.path.remove(root)

    if not callable(value):
        raise AppImportError(f"{target!r} is not callable, so it is not an ASGI app")

    return value
