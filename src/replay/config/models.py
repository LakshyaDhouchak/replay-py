"""Typed configuration models."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class CaptureConfig:
    """Configuration for runtime failure capture."""

    enabled: bool = True
    capture_request_body: bool = True
    capture_response_body: bool = True
    max_request_body_bytes: int = 1_048_576
    max_response_body_bytes: int = 1_048_576
    max_headers: int = 100
    capture_timeout_seconds: float = 5.0


@dataclass(frozen=True, slots=True)
class PrivacyConfig:
    """Configuration for sensitive-data handling."""

    redact_headers: tuple[str, ...] = (
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
    )
    redact_query_parameters: tuple[str, ...] = (
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "password",
        "secret",
    )
    redact_body_fields: tuple[str, ...] = (
        "password",
        "secret",
        "token",
        "api_key",
        "access_token",
        "refresh_token",
    )
    redact_replacement: str = "[REDACTED]"
    redact_all_cookies: bool = True


@dataclass(frozen=True, slots=True)
class StorageConfig:
    """Configuration for local Replay storage."""

    directory: Path = Path(".replay")
    max_snapshot_bytes: int = 10_485_760
    retention_days: int = 30
    create_directory: bool = True


@dataclass(frozen=True, slots=True)
class ReplayExecutionConfig:
    """Configuration for replay execution."""

    timeout_seconds: float = 10.0
    allow_network: bool = False
    allow_subprocesses: bool = False
    max_output_bytes: int = 1_048_576


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Facts about the running application, stored in each snapshot.

    Empty strings mean "not set". The git revision is then looked up from
    the repository's ``.git`` directory (no subprocess is started).
    """

    environment: str = ""
    version: str = ""
    git_revision: str = ""


@dataclass(frozen=True, slots=True)
class ReplayConfig:
    """Top-level Replay configuration."""

    capture: CaptureConfig = field(default_factory=CaptureConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    execution: ReplayExecutionConfig = field(default_factory=ReplayExecutionConfig)
    app: AppConfig = field(default_factory=AppConfig)
