"""Text helpers."""

from __future__ import annotations

import re
from typing import Any

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def safe_text(value: Any) -> str:
    """Replace terminal control characters (including ESC) with '?'.

    Newlines and tabs are kept. Use on any stored or captured text before
    printing it.
    """
    return _CONTROL.sub("?", str(value))
