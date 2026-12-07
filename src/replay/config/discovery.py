"""Find and load the configuration a CLI command should use."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from replay.config.loader import load_config
from replay.config.models import ReplayConfig
from replay.exceptions import ConfigurationError

CONFIG_FILENAME = "replay.toml"


def find_config_file(directory: Path | None = None) -> Path | None:
    """Return ``replay.toml`` in ``directory`` (default: cwd), if any.

    Only the given directory is checked, never its parents, so a stray
    file higher up the tree cannot silently change behavior. A symlinked
    config file is refused.
    """
    path = (directory or Path.cwd()) / CONFIG_FILENAME

    if path.is_symlink():
        raise ConfigurationError(f"{CONFIG_FILENAME} must not be a symlink: {path}")

    return path if path.is_file() else None


def resolve_cli_config(
    explicit: Path | None = None,
    *,
    directory: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ReplayConfig:
    """Config for a CLI run: defaults < replay.toml < REPLAY_* variables.

    An explicit ``--config`` path must exist. Without one, ``replay.toml``
    in the working directory is used when present.
    """
    if explicit is not None:
        return load_config(explicit, environ=environ)

    return load_config(find_config_file(directory), environ=environ)
