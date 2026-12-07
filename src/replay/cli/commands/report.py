"""Show or export a summary of Replay's state for this project."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from replay.cli.output.console import error, info, write
from replay.config.models import ReplayConfig
from replay.constants import DEFAULT_APPROVED_TESTS_DIRECTORY
from replay.exceptions import ReplayError
from replay.reporting.json_report import report_to_json, write_json_report
from replay.reporting.summary import build_project_summary
from replay.reporting.terminal import render_summary
from replay.sdk.configure import get_config


def execute(
    args: Namespace,
    *,
    config: ReplayConfig | None = None,
) -> int:
    selected = config if config is not None else get_config()
    project_root = Path(getattr(args, "project_root", None) or Path.cwd())
    approved_dir = Path(getattr(args, "approved_dir", None) or DEFAULT_APPROVED_TESTS_DIRECTORY)

    try:
        summary = build_project_summary(selected, project_root, approved_dir)

        output = getattr(args, "output", None)
        if output:
            written = write_json_report(Path(output), summary)
            info(f"JSON report written to {written}")

        if getattr(args, "format", "text") == "json":
            write(report_to_json(summary))
        else:
            write(render_summary(summary))
    except (ReplayError, OSError, ValueError) as exc:
        error(f"Could not build the report: {exc}")
        return 1

    # A broken audit log is a failure so CI notices.
    return 0 if summary.audit_intact else 1
