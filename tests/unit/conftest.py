"""Unit-test isolation: no ambient REPLAY_*/CI settings, clean SDK state."""

from __future__ import annotations

import os

import pytest

from replay.sdk.configure import reset_config

_CI_VARIABLES = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "JENKINS_URL")


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("REPLAY_") or name in _CI_VARIABLES:
            monkeypatch.delenv(name, raising=False)

    reset_config()
    yield
    reset_config()
