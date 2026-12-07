"""Set up Replay in a project."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path, PurePosixPath

from replay.cli.output.console import error, info, success, warning
from replay.config.discovery import CONFIG_FILENAME
from replay.config.models import ReplayConfig, StorageConfig
from replay.config.template import render_config_toml
from replay.constants import DEFAULT_APPROVED_TESTS_DIRECTORY
from replay.exceptions import ConfigurationError
from replay.utils.filesystem import atomic_write_bytes, ensure_directory

_IGNORE_COMMENT = "# Replay snapshots can contain sensitive data"


def _clean_storage_dir(value: str) -> Path:
    if not value or "\x00" in value:
        raise ConfigurationError("storage directory cannot be empty")
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or path == PurePosixPath("."):
        raise ConfigurationError("storage directory must be a relative path inside the project")
    return Path(*path.parts)


def _ensure_gitignored(root: Path, storage_dir: Path) -> str:
    """Add the storage directory to .gitignore. Returns a status message."""
    entry = storage_dir.as_posix().rstrip("/") + "/"
    gitignore = root / ".gitignore"

    if gitignore.is_symlink():
        return "skipped .gitignore (it is a symlink); ignore the folder yourself"

    if not gitignore.exists() and not (root / ".git").exists():
        return f"not a git project; if you use version control, ignore {entry}"

    existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    accepted = {entry, entry.rstrip("/"), "/" + entry, "/" + entry.rstrip("/")}
    if any(line.strip() in accepted for line in existing.splitlines()):
        return f"{entry} is already in .gitignore"

    prefix = "" if not existing or existing.endswith("\n") else "\n"
    addition = f"{prefix}{_IGNORE_COMMENT}\n{entry}\n"
    atomic_write_bytes(gitignore, (existing + addition).encode("utf-8"), mode=0o644)
    return f"added {entry} to .gitignore"


def execute(args: Namespace) -> int:
    root = Path(getattr(args, "project_root", None) or Path.cwd()).resolve()
    force = bool(getattr(args, "force", False))

    try:
        requested = getattr(args, "storage_dir", None)
        storage_dir = _clean_storage_dir(".replay" if requested is None else requested)
        text = render_config_toml(ReplayConfig(storage=StorageConfig(directory=storage_dir)))
    except ConfigurationError as exc:
        error(str(exc))
        return 2

    config_path = root / CONFIG_FILENAME
    storage_path = root / storage_dir

    try:
        if not root.is_dir():
            error(f"Project directory does not exist: {root}")
            return 1
        if config_path.is_symlink():
            error(f"Refusing to write through a symlink: {config_path.name}")
            return 1
        if storage_path.is_symlink() or any(
            p.is_symlink() for p in storage_path.parents if p != root and root in p.parents
        ):
            error("The storage directory must not be, or sit inside, a symlink.")
            return 1

        created_config = True
        if config_path.exists():
            if config_path.read_text(encoding="utf-8") == text:
                created_config = False
            elif not force:
                error(
                    f"{CONFIG_FILENAME} already exists with different "
                    "settings. Use --force to replace it."
                )
                return 1

        if created_config:
            atomic_write_bytes(config_path, text.encode("utf-8"), mode=0o644)

        ensure_directory(storage_path, mode=0o700)
        ignore_message = _ensure_gitignored(root, storage_dir)
    except OSError as exc:
        error(f"Could not set up Replay: {exc}")
        return 1

    if created_config:
        success(f"Created {CONFIG_FILENAME}.")
    else:
        info(f"{CONFIG_FILENAME} is already set up; nothing to change.")
    info(f"Storage directory: {storage_path} (private)")
    info(f"Git: {ignore_message}")
    warning(
        f"Do commit {DEFAULT_APPROVED_TESTS_DIRECTORY}/ (approved tests and "
        f"their manifest). Do not commit {storage_dir.as_posix()}/."
    )
    info("")
    info("Next steps:")
    info("  1. Add Replay's ASGI middleware to your app.")
    info("  2. After a failure is captured: replay list")
    info("  3. replay generate <snapshot-id> --app yourpkg.main:app")
    return 0
