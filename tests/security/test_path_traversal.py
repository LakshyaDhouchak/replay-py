"""Path traversal: identifiers and filenames can never leave their folder."""

from __future__ import annotations

import pytest

from replay.cli.main import main
from replay.config.models import ReplayConfig, StorageConfig
from replay.exceptions import (
    GenerationError,
    ReplayError,
    ReviewError,
    SecurityPolicyError,
    SnapshotValidationError,
)
from replay.generators.store import CandidateStore
from replay.review.lifecycle import load_candidate
from replay.review.safe_writer import write_approved_test
from replay.sdk.configure import configure, reset_config
from replay.snapshots.storage import SnapshotStore

BAD_IDS = [
    "../x",
    "..",
    ".",
    "a/b",
    "a\\b",
    "/etc/passwd",
    "C:\\Windows\\x",
    "x/../../y",
    "id\x00.json",
    "id\n",
    " id",
    "id ",
    "",
    "a" * 129,
    "%2e%2e%2fx",
    "..%2f",
    "ｉｄ",
    "id.json/..",
    "~root",
]


@pytest.fixture
def storage(tmp_path):
    return StorageConfig(directory=tmp_path / "store")


@pytest.mark.parametrize("bad", BAD_IDS)
def test_snapshot_store_rejects_bad_ids(storage, bad):
    store = SnapshotStore(storage)
    for operation in (store.path_for, store.load, store.delete):
        with pytest.raises(SnapshotValidationError):
            operation(bad)


def test_snapshot_paths_stay_inside_the_store(storage):
    store = SnapshotStore(storage)
    for good in ("abc", "A-b_9", "a" * 128):
        path = store.path_for(good)
        assert path.parent == store.directory
        assert path.name == f"{good}.json"


@pytest.mark.parametrize("bad", BAD_IDS)
def test_cli_never_touches_files_for_bad_ids(tmp_path, bad):
    configure(ReplayConfig(storage=StorageConfig(directory=tmp_path / "s")))
    try:
        outside = tmp_path / "x.json"
        outside.write_text("keep")
        for argv in (["show", bad], ["reproduce", bad], ["generate", bad]):
            main(argv)  # any outcome but a crash or a file change is fine
        assert outside.read_text() == "keep"
    finally:
        reset_config()


@pytest.mark.parametrize(
    "bad",
    [
        "../x",
        "a/b",
        "..",
        "test_replay_../x",
        "TEST_REPLAY_x",
        "test_replay_a b",
        "x",
        "test_replay_" + "a" * 200,
    ],
)
def test_candidate_store_rejects_bad_names(storage, bad):
    store = CandidateStore(storage)
    with pytest.raises((GenerationError, ReviewError)):
        store.load_metadata(bad)
    with pytest.raises(ReviewError):
        load_candidate(store, bad)


@pytest.mark.parametrize(
    "bad",
    [
        "../x.py",
        "a/b.py",
        "..\\x.py",
        "x.py",
        "conftest.py",
        "test_replay_a.py/../../x.py",
        "test_replay_A.py",
        "test_replay_a.pyc",
        "test_replay_a.py\x00",
        ".test_replay_a.py",
    ],
)
def test_writer_rejects_bad_filenames(tmp_path, bad):
    project = tmp_path / "p"
    project.mkdir()
    with pytest.raises(SecurityPolicyError):
        write_approved_test(
            project_root=project,
            approved_directory=__import__("pathlib").Path("tests/replay"),
            filename=bad,
            source="x",
        )
    assert not list(tmp_path.rglob("x.py"))


@pytest.mark.parametrize("directory", ["..", "../x", "a/../../x", "/", "/tmp"])
def test_writer_rejects_directories_outside_project(tmp_path, directory):
    from pathlib import Path

    project = tmp_path / "p"
    project.mkdir()
    with pytest.raises(SecurityPolicyError):
        write_approved_test(
            project_root=project,
            approved_directory=Path(directory),
            filename="test_replay_a.py",
            source="x",
        )


def test_symlinked_snapshot_is_never_read_or_deleted(storage, tmp_path):
    store = SnapshotStore(storage)
    secret = tmp_path / "secret.json"
    secret.write_text('{"not": "yours"}')
    store.path_for("evil").symlink_to(secret)

    with pytest.raises(ReplayError):
        store.load("evil")
    with pytest.raises(ReplayError):
        store.delete("evil")
    assert secret.read_text() == '{"not": "yours"}'
    assert "evil" not in store.list_ids()


def test_show_and_list_survive_corrupt_and_tampered_snapshots(tmp_path, capsys):
    import json

    config = ReplayConfig(storage=StorageConfig(directory=tmp_path / "s"))
    configure(config)
    try:
        from replay.snapshots.models import (
            Snapshot,
            SnapshotFailure,
            SnapshotRequest,
            SnapshotResponse,
        )

        store = SnapshotStore(config.storage)

        def snap(snapshot_id):
            return Snapshot(
                snapshot_id=snapshot_id,
                captured_at="2026-12-05T10:00:00+00:00",
                request=SnapshotRequest(method="GET", url="https://x.test/a"),
                response=SnapshotResponse(status_code=500),
                failure=SnapshotFailure(type="E", message="m"),
            )

        store.save(snap("good"))
        path = store.save(snap("tampered"))
        data = json.loads(path.read_text())
        data["failure"]["message"] = "edited"
        path.write_text(json.dumps(data))
        store.path_for("garbage").write_text("{not json")

        capsys.readouterr()
        assert main(["list"]) == 0  # one bad file must not hide the rest
        out = capsys.readouterr().out
        assert "good" in out and "Skipping unreadable snapshot tampered" in out
        assert "Skipping unreadable snapshot garbage" in out

        for bad in ("tampered", "garbage", "../x"):
            assert main(["show", bad]) == 1  # a clean error, never a traceback
        assert main(["show", "good"]) == 0
    finally:
        reset_config()
