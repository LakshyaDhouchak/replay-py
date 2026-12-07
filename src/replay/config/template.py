"""Render a configuration as TOML text (kept in sync with the defaults)."""

from __future__ import annotations

import json
from typing import Any

from replay.config.loader import _config_to_dict
from replay.config.models import ReplayConfig
from replay.config.validation import validate_config

_HEADER = (
    "# Replay configuration.\n"
    "# Precedence: built-in defaults < this file < REPLAY_* environment "
    "variables.\n"
    "# Snapshots can contain sensitive data: keep the storage directory out "
    "of version control.\n"
)


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        items = "".join(f"    {_value(item)},\n" for item in value)
        return "[\n" + items + "]"
    raise TypeError(f"unsupported TOML value: {type(value).__name__}")


def render_config_toml(config: ReplayConfig) -> str:
    """TOML text that ``load_config`` reads back into the same config."""
    data = _config_to_dict(validate_config(config))
    parts = [_HEADER]
    for section, values in data.items():
        lines = [f"[{section}]"]
        lines += [f"{key} = {_value(value)}" for key, value in values.items()]
        parts.append("\n".join(lines) + "\n")
    return "\n".join(parts)
