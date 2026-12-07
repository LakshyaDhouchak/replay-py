"""Find approved tests and verify them against the manifest."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from replay.exceptions import ReviewError, SecurityPolicyError
from replay.review.manifest import ManifestEntry, read_manifest
from replay.review.safe_writer import resolve_approved_directory
from replay.runner.results import IntegrityIssue, IssueKind

_REPLAY_FILE = re.compile(r"^test_replay_[a-z0-9_]{1,120}\.py$")
_MAX_TEST_BYTES = 1_000_000


@dataclass(frozen=True, slots=True)
class ApprovedTest:
    filename: str
    relative_path: str  # relative to the project root, POSIX style
    entry: ManifestEntry


@dataclass(frozen=True, slots=True)
class ApprovedSet:
    verified: tuple[ApprovedTest, ...]
    issues: tuple[IntegrityIssue, ...]

    @property
    def blocking(self) -> tuple[IntegrityIssue, ...]:
        """Issues that make running unsafe (anything that could add code)."""
        return tuple(
            i
            for i in self.issues
            if i.kind
            in {
                IssueKind.MODIFIED,
                IssueKind.MANIFEST_INVALID,
                IssueKind.UNSAFE_PATH,
            }
        )


def discover_approved_tests(
    project_root: Path,
    approved_directory: Path,
) -> ApprovedSet:
    """Verify every manifest entry; report files the manifest doesn't list."""
    try:
        root, directory = resolve_approved_directory(project_root, approved_directory)
    except SecurityPolicyError as exc:
        return ApprovedSet((), (IntegrityIssue(IssueKind.UNSAFE_PATH, "", str(exc)),))

    try:
        manifest = read_manifest(project_root, approved_directory)
    except (ReviewError, SecurityPolicyError) as exc:
        return ApprovedSet((), (IntegrityIssue(IssueKind.MANIFEST_INVALID, "", str(exc)),))

    verified: list[ApprovedTest] = []
    issues: list[IntegrityIssue] = []

    for filename, entry in sorted(manifest.items()):
        path = directory / filename

        if path.is_symlink():
            issues.append(IntegrityIssue(IssueKind.UNSAFE_PATH, filename, "file is a symlink"))
            continue
        if not path.is_file():
            issues.append(
                IntegrityIssue(IssueKind.MISSING, filename, "listed in the manifest but not found")
            )
            continue
        if path.stat().st_size > _MAX_TEST_BYTES:
            issues.append(
                IntegrityIssue(IssueKind.MODIFIED, filename, "file is unexpectedly large")
            )
            continue

        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != entry.sha256:
            issues.append(
                IntegrityIssue(
                    IssueKind.MODIFIED, filename, "content differs from what was approved"
                )
            )
            continue

        verified.append(
            ApprovedTest(
                filename=filename,
                relative_path=path.relative_to(root).as_posix(),
                entry=entry,
            )
        )

    if directory.is_dir():
        for path in sorted(directory.glob("test_replay_*.py")):
            if path.name not in manifest and _REPLAY_FILE.fullmatch(path.name):
                issues.append(
                    IntegrityIssue(
                        IssueKind.UNTRACKED, path.name, "not in the manifest, so it was not run"
                    )
                )

    return ApprovedSet(tuple(verified), tuple(issues))
