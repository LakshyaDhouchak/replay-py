"""Replay command-line interface."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from replay import __version__
from replay.cli.commands import approve as approve_command
from replay.cli.commands import clean as clean_command
from replay.cli.commands import generate as generate_command
from replay.cli.commands import init as init_command
from replay.cli.commands import list as list_command
from replay.cli.commands import reject as reject_command
from replay.cli.commands import report as report_command
from replay.cli.commands import reproduce as reproduce_command
from replay.cli.commands import review as review_command
from replay.cli.commands import run as run_command
from replay.cli.commands import show as show_command
from replay.cli.output.console import error
from replay.config.discovery import resolve_cli_config
from replay.exceptions import ConfigurationError
from replay.review.models import CandidateStatus
from replay.sdk.configure import is_configured, use_config


def _add_snapshot_argument(parser: argparse.ArgumentParser, help_text: str) -> None:
    """Accept the snapshot ID positionally or as ``--snapshot ID``."""
    parser.add_argument("snapshot_id", nargs="?", help=help_text)
    parser.add_argument(
        "--snapshot",
        dest="snapshot_option",
        metavar="ID",
        help="Same as the positional snapshot ID.",
    )


def _resolve_snapshot_id(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if not hasattr(args, "snapshot_option"):
        return
    positional, option = args.snapshot_id, args.snapshot_option
    if positional is not None and option is not None and positional != option:
        parser.error("give the snapshot ID once: either positionally or with --snapshot")
    chosen = option if option is not None else positional
    if chosen is None:  # an empty string is left for the command to reject
        parser.error("a snapshot ID is required (positional or --snapshot ID)")
    args.snapshot_id = chosen


def build_parser() -> argparse.ArgumentParser:
    """Build the Replay command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="replay",
        description=("Capture, inspect, and safely replay production failures locally."),
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    parser.add_argument(
        "--config",
        type=Path,
        metavar="PATH",
        help="Use this configuration file instead of ./replay.toml.",
    )

    subparsers = parser.add_subparsers(
        dest="command",
        title="commands",
        metavar="COMMAND",
    )

    list_parser = subparsers.add_parser(
        "list",
        help="List locally stored failure snapshots.",
        description="List locally stored Replay snapshots.",
    )
    list_parser.set_defaults(handler=list_command.execute)

    show_parser = subparsers.add_parser(
        "show",
        help="Display a snapshot.",
        description="Display the details of one stored snapshot.",
    )
    _add_snapshot_argument(show_parser, "ID of the snapshot to display.")
    show_parser.set_defaults(handler=show_command.execute)

    reproduce_parser = subparsers.add_parser(
        "reproduce",
        help="Verify a snapshot for safe replay.",
        description=(
            "Run a read-only preflight on a stored snapshot. Nothing is "
            "executed unless you add --app (replay the request against your "
            "ASGI app in-process and classify the result) or --execute with "
            "a workspace and a command you have reviewed (runs in the Docker "
            "sandbox). Exit codes with --app: 0 reproduced, 1 partially or "
            "not reproduced, 2 usage, 3 could not decide (insufficient "
            "information, environment, dependency or security), 4 timeout."
        ),
    )
    _add_snapshot_argument(reproduce_parser, "ID of the snapshot to verify.")
    reproduce_parser.set_defaults(handler=reproduce_command.execute)

    reproduce_parser.add_argument(
        "--execute",
        action="store_true",
        help="Run the command given with --command in a sandbox "
        "(requires --workspace). Exit 0 if the command exits 0.",
    )

    reproduce_parser.add_argument(
        "--sandbox",
        choices=("docker", "linux"),
        default="docker",
        help="Isolation backend for --execute: 'docker' (default; pinned "
        "image) or 'linux' (native namespaces, seccomp and cgroups; needs "
        "Linux and writable cgroups). Never falls back automatically.",
    )

    reproduce_parser.add_argument(
        "--workspace",
        type=Path,
        help="Existing project workspace to mount read-only.",
    )

    reproduce_parser.add_argument(
        "--app",
        metavar="MODULE:ATTRIBUTE",
        help="Replay the captured request against this ASGI app in-process "
        "(for example 'myapp.main:app') and report whether the failure "
        "reproduces. This imports and runs your application code. Network "
        "and subprocesses are blocked unless allowed in [execution].",
    )
    reproduce_parser.add_argument(
        "--timeout",
        type=float,
        metavar="SECONDS",
        help="Time limit for the replay (default: execution.timeout_seconds).",
    )
    reproduce_parser.add_argument(
        "--report",
        metavar="PATH",
        help="Also write the reproduction result as JSON to this file.",
    )
    reproduce_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format for an --app replay (default: text).",
    )
    reproduce_parser.add_argument(
        "--project-root",
        type=Path,
        help="Directory put on the import path to find --app (default: current directory).",
    )

    reproduce_parser.add_argument(
        "--command",
        dest="sandbox_command",
        nargs=argparse.REMAINDER,
        help="Command and arguments to run in the sandbox. Must be the "
        "last option: everything after --command is the command.",
    )

    generate_parser = subparsers.add_parser(
        "generate",
        help="Generate a regression test candidate from a snapshot.",
        description=(
            "Generate a pytest regression test candidate from a stored "
            "snapshot. Say what the fixed application should do with "
            "--expect-status; without it the candidate is saved as "
            "incomplete and cannot be approved. The candidate is not "
            "added to your test suite and is not executed."
        ),
    )
    _add_snapshot_argument(generate_parser, "ID of the snapshot to generate a test from.")
    generate_parser.add_argument(
        "--app",
        metavar="MODULE:ATTRIBUTE",
        help=(
            "Import path of your ASGI app, such as 'myapp.main:app'. "
            "Without it, the test expects a 'client' pytest fixture."
        ),
    )
    generate_parser.add_argument(
        "--expect-status",
        type=int,
        metavar="CODE",
        help=(
            "The HTTP status the FIXED application should return for this "
            "request, such as 422 (200-499). Replay will not guess it: "
            "without this the candidate is incomplete and cannot be "
            "approved."
        ),
    )
    generate_parser.add_argument(
        "--expect-json-key",
        action="append",
        metavar="KEY",
        help=(
            "Also require this top-level key in the JSON response, such "
            "as 'detail'. Repeatable. Needs --expect-status."
        ),
    )
    generate_parser.add_argument(
        "--boundary",
        action="store_true",
        help=(
            "Add boundary requests next to the captured one, but only "
            "where the snapshot supports them (for example a field "
            "captured with a negative number). Needs --expect-status."
        ),
    )
    generate_parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print the generated test instead of saving it.",
    )
    generate_parser.add_argument(
        "--force",
        action="store_true",
        help="Replace a different unreviewed candidate for the same snapshot.",
    )
    generate_parser.set_defaults(handler=generate_command.execute)

    review_parser = subparsers.add_parser(
        "review",
        help="List test candidates, or show one in full.",
        description=(
            "Without an argument, list candidates that still need action "
            "(incomplete or awaiting review). With a test name or "
            "candidate ID, show its state, assumptions, evidence and "
            "source."
        ),
    )
    review_parser.add_argument(
        "identifier",
        nargs="?",
        help="Test name (test_replay_...) or candidate ID (cand_...).",
    )
    review_parser.add_argument(
        "--all",
        action="store_true",
        help="List candidates in every state.",
    )
    review_parser.add_argument(
        "--status",
        choices=[s.value for s in CandidateStatus],
        help="List only candidates in this state.",
    )
    review_parser.set_defaults(handler=review_command.execute)

    approve_parser = subparsers.add_parser(
        "approve",
        help="Approve a candidate and add it to your tests.",
        description=(
            "Show a candidate, ask for confirmation, then copy it into "
            "your test directory and record the decision."
        ),
    )
    approve_parser.add_argument(
        "identifier",
        help="Test name (test_replay_...) or candidate ID (cand_...).",
    )
    approve_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt (required when not interactive).",
    )
    approve_parser.add_argument(
        "--reviewer",
        help="Name recorded in the audit log (default: current user).",
    )
    approve_parser.add_argument(
        "--project-root",
        type=Path,
        help="Project root that approved tests must stay inside (default: current directory).",
    )
    approve_parser.add_argument(
        "--approved-dir",
        type=Path,
        help="Directory for approved tests, relative to the project root (default: tests/replay).",
    )
    approve_parser.add_argument(
        "--accept-low-confidence",
        action="store_true",
        help="Allow approving a low-confidence candidate.",
    )
    approve_parser.add_argument(
        "--allow-duplicate",
        action="store_true",
        help="Approve even if a similar test is already approved.",
    )
    approve_parser.set_defaults(handler=approve_command.execute)

    reject_parser = subparsers.add_parser(
        "reject",
        help="Reject a candidate.",
        description="Reject a candidate. A reason is required.",
    )
    reject_parser.add_argument(
        "identifier",
        help="Test name (test_replay_...) or candidate ID (cand_...).",
    )
    reject_parser.add_argument(
        "-r",
        "--reason",
        required=True,
        help="Why the candidate is being rejected.",
    )
    reject_parser.add_argument(
        "--reviewer",
        help="Name recorded in the audit log (default: current user).",
    )
    reject_parser.set_defaults(handler=reject_command.execute)

    run_parser = subparsers.add_parser(
        "run",
        help="Run approved regression tests.",
        description=(
            "Verify approved tests against the manifest, then run them "
            "with pytest in your own environment. If any approved file "
            "was modified, nothing is run. Exit codes: 0 success, "
            "1 tests failed, 2 usage, 3 integrity problem, 4 timeout, "
            "5 runner error, 6 no tests (only with --fail-on-no-tests)."
        ),
    )
    run_parser.add_argument(
        "tests",
        nargs="*",
        help="Approved test names to run (default: all).",
    )
    run_parser.add_argument(
        "--project-root",
        type=Path,
        help="Project root (default: current directory).",
    )
    run_parser.add_argument(
        "--approved-dir",
        type=Path,
        help="Approved tests directory, relative to the project root (default: tests/replay).",
    )
    run_parser.add_argument(
        "--timeout",
        type=float,
        metavar="SECONDS",
        help="Kill the test process after this long (default: 300).",
    )
    run_parser.add_argument(
        "--strict",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Fail (exit 3) if replay-named test files are not in the "
        "manifest. Default: on in CI, off otherwise.",
    )
    run_parser.add_argument(
        "--ci",
        action="store_true",
        help="CI mode: strict manifest checking (like --strict, unless "
        "--no-strict is given) and never prompts. Output stays plain text.",
    )
    run_parser.add_argument(
        "--fail-on-no-tests",
        action="store_true",
        help="Exit 6 when there are no approved tests.",
    )
    run_parser.add_argument(
        "--pass-env",
        action="append",
        metavar="NAME",
        help="Keep this environment variable even though its name looks "
        "like a credential. Repeatable.",
    )
    run_parser.add_argument(
        "--keep-env-secrets",
        action="store_true",
        help="Do not remove credential-looking environment variables.",
    )
    run_parser.add_argument(
        "--json-report",
        metavar="PATH",
        help="Also write a machine-readable JSON report here (no raw test output is included).",
    )
    run_parser.add_argument(
        "--show-output",
        action="store_true",
        help="Always print pytest output (default: only on problems).",
    )
    run_parser.set_defaults(handler=run_command.execute, needs_config=False)

    report_parser = subparsers.add_parser(
        "report",
        help="Summarize snapshots, candidates, approvals and audit health.",
        description=(
            "Show an overview of Replay's state for this project. Exits 1 "
            "if the audit log fails verification."
        ),
    )
    report_parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )
    report_parser.add_argument(
        "--output",
        metavar="PATH",
        help="Also write the JSON report to this file.",
    )
    report_parser.add_argument(
        "--project-root",
        type=Path,
        help="Project root (default: current directory).",
    )
    report_parser.add_argument(
        "--approved-dir",
        type=Path,
        help="Approved tests directory, relative to the project root (default: tests/replay).",
    )
    report_parser.set_defaults(handler=report_command.execute)

    init_parser = subparsers.add_parser(
        "init",
        help="Create replay.toml and the private storage directory.",
        description=(
            "Set up Replay in a project: write replay.toml, create the "
            "private storage directory, and add it to .gitignore."
        ),
    )
    init_parser.add_argument(
        "--storage-dir",
        metavar="DIR",
        help="Storage directory, relative to the project (default: .replay).",
    )
    init_parser.add_argument(
        "--project-root",
        type=Path,
        help="Project root (default: current directory).",
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing replay.toml that has different settings.",
    )
    init_parser.set_defaults(handler=init_command.execute, needs_config=False)

    clean_parser = subparsers.add_parser(
        "clean",
        help="Delete snapshots older than the retention period.",
        description=(
            "List snapshots older than the retention period "
            "(storage.retention_days). Nothing is deleted unless you pass "
            "--delete. Snapshots that fail integrity checks are never "
            "removed automatically."
        ),
    )
    clean_parser.add_argument(
        "--older-than-days",
        type=int,
        metavar="N",
        help="Override the configured retention period.",
    )
    clean_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only list what would be deleted (the default). Cannot be combined with --delete.",
    )
    clean_parser.add_argument(
        "--delete",
        action="store_true",
        help="Actually delete the expired snapshots (asks first).",
    )
    clean_parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt (needed when not interactive).",
    )
    clean_parser.set_defaults(handler=clean_command.execute)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Replay CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    _resolve_snapshot_id(parser, args)

    handler = getattr(args, "handler", None)

    if handler is None:
        parser.print_help()
        return 0

    needs_config = getattr(args, "needs_config", True)
    explicit = getattr(args, "config", None)

    if needs_config and (explicit is not None or not is_configured()):
        try:
            resolved = resolve_cli_config(explicit)
        except ConfigurationError as exc:
            error(f"Configuration problem: {exc}")
            return 2

        with use_config(resolved):
            return int(handler(args))

    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
