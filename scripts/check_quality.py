"""Run the same quality gates as the CI ``quality`` job.

Usage: ``python scripts/check_quality.py`` (add ``--fix`` to apply ruff fixes and formatting).
"""

from __future__ import annotations

import subprocess
import sys

GATES: list[tuple[str, list[str]]] = [
    ("ruff check", ["ruff", "check", "."]),
    ("ruff format --check", ["ruff", "format", "--check", "."]),
    ("mypy strict", ["mypy", "src/replay", "scripts"]),
]

FIXES: list[list[str]] = [
    ["ruff", "check", "--fix", "."],
    ["ruff", "format", "."],
]


def main(argv: list[str]) -> int:
    if "--fix" in argv:
        for command in FIXES:
            subprocess.run(command, check=False)
    failed: list[str] = []
    for name, command in GATES:
        print(f"==> {name}: {' '.join(command)}", flush=True)
        if subprocess.run(command, check=False).returncode != 0:
            failed.append(name)
    if failed:
        print(f"FAILED: {', '.join(failed)}", file=sys.stderr)
        return 1
    print("All quality gates passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
