"""Tests for the Replay command-line interface."""

import pytest

from replay.cli.main import build_parser


def test_parser_displays_help(capsys):
    parser = build_parser()

    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--help"])

    assert exc.value.code == 0

    output = capsys.readouterr().out
    assert "Capture, inspect, and safely replay" in output
    assert "list" in output
    assert "show" in output


def test_parser_accepts_version(capsys):
    parser = build_parser()

    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--version"])

    assert exc.value.code == 0
    assert "0.1.0" in capsys.readouterr().out


def test_parser_accepts_list_command():
    args = build_parser().parse_args(["list"])

    assert args.command == "list"


def test_parser_accepts_show_command():
    args = build_parser().parse_args(["show", "snapshot-123"])

    assert args.command == "show"
    assert args.snapshot_id == "snapshot-123"


def test_parser_rejects_unknown_command():
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["unknown"])

    assert exc.value.code == 2


def test_parser_accepts_reproduce_command():
    args = build_parser().parse_args(["reproduce", "snapshot-123"])

    assert args.command == "reproduce"
    assert args.snapshot_id == "snapshot-123"
