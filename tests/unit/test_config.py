"""Configuration loading, precedence and validation."""

from __future__ import annotations

import tomllib
from dataclasses import asdict
from pathlib import Path

import pytest

from replay.config import ReplayConfig, load_config
from replay.exceptions import ConfigurationError

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "replay.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults():
    config = load_config(environ={})

    assert config.capture.enabled is True
    assert config.capture.max_request_body_bytes == 1_048_576
    assert config.capture.max_headers == 100
    assert config.privacy.redact_replacement == "[REDACTED]"
    assert config.privacy.redact_all_cookies is True
    assert config.storage.directory == Path(".replay")
    assert config.storage.retention_days == 30
    assert config.execution.allow_network is False
    assert config.execution.allow_subprocesses is False


def test_shipped_replay_toml_matches_defaults():
    shipped = load_config(PROJECT_ROOT / "replay.toml", environ={})

    assert asdict(shipped) == asdict(ReplayConfig())


def test_file_overrides_defaults(tmp_path):
    path = _write(tmp_path, "[capture]\nmax_headers = 7\n[storage]\nretention_days = 3\n")

    config = load_config(path, environ={})

    assert config.capture.max_headers == 7
    assert config.storage.retention_days == 3
    assert config.capture.enabled is True


def test_environment_overrides_file(tmp_path):
    path = _write(tmp_path, "[capture]\nmax_headers = 7\n")

    config = load_config(path, environ={"REPLAY_CAPTURE_MAX_HEADERS": "9"})

    assert config.capture.max_headers == 9


@pytest.mark.parametrize("raw", ["true", "1", "yes", "TRUE"])
def test_environment_true_values(raw):
    config = load_config(environ={"REPLAY_EXECUTION_ALLOW_NETWORK": raw})

    assert config.execution.allow_network is True


@pytest.mark.parametrize("raw", ["false", "0", "no"])
def test_environment_false_values(raw):
    config = load_config(environ={"REPLAY_CAPTURE_ENABLED": raw})

    assert config.capture.enabled is False


@pytest.mark.parametrize(
    "variable,raw",
    [
        ("REPLAY_CAPTURE_ENABLED", "maybe"),
        ("REPLAY_CAPTURE_MAX_HEADERS", "many"),
        ("REPLAY_CAPTURE_MAX_HEADERS", "0"),
        ("REPLAY_STORAGE_RETENTION_DAYS", "-1"),
    ],
)
def test_invalid_environment_values_are_rejected(variable, raw):
    with pytest.raises(ConfigurationError):
        load_config(environ={variable: raw})


@pytest.mark.parametrize(
    "text",
    [
        "[nonsense]\nx = 1\n",
        "[capture]\nnonsense = 1\n",
        "[capture]\nmax_headers = true\n",
        "[capture]\nmax_headers = 0\n",
        '[capture]\nmax_headers = "5"\n',
        "[capture]\ncapture_timeout_seconds = inf\n",
        "[capture\n",
    ],
)
def test_invalid_files_are_rejected(tmp_path, text):
    with pytest.raises(ConfigurationError):
        load_config(_write(tmp_path, text), environ={})


def test_missing_explicit_file_is_rejected(tmp_path):
    with pytest.raises(ConfigurationError):
        load_config(tmp_path / "absent.toml", environ={})


def test_shipped_file_is_valid_toml():
    tomllib.loads((PROJECT_ROOT / "replay.toml").read_text(encoding="utf-8"))


def test_app_section_defaults_and_overrides(tmp_path):
    assert load_config(environ={}).app.environment == ""

    path = _write(tmp_path, '[app]\nenvironment = "staging"\nversion = "2.0"\n')
    config = load_config(path, environ={"REPLAY_APP_VERSION": "3.0"})

    assert config.app.environment == "staging"
    assert config.app.version == "3.0"


@pytest.mark.parametrize(
    "text",
    [
        '[app]\ngit_revision = "not-hex"\n',
        '[app]\ngit_revision = "abc"\n',
        '[app]\nenvironment = "bad\\nvalue"\n',
        "[app]\nversion = 3\n",
    ],
)
def test_invalid_app_values_are_rejected(tmp_path, text):
    with pytest.raises(ConfigurationError):
        load_config(_write(tmp_path, text), environ={})
