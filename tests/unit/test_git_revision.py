"""Reading HEAD without a subprocess."""

from __future__ import annotations

from replay.utils.git import read_git_revision

SHA = "0123456789abcdef0123456789abcdef01234567"


def _repo(tmp_path, head, refs=None, packed=None):
    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text(head)
    for name, value in (refs or {}).items():
        path = git / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
    if packed is not None:
        (git / "packed-refs").write_text(packed)
    return tmp_path


def test_detached_head(tmp_path):
    assert read_git_revision(_repo(tmp_path, SHA + "\n")) == SHA


def test_branch_ref(tmp_path):
    repo = _repo(tmp_path, "ref: refs/heads/main\n", {"refs/heads/main": SHA + "\n"})
    assert read_git_revision(repo) == SHA


def test_packed_ref(tmp_path):
    packed = f"# pack-refs\n{SHA} refs/heads/main\n"
    repo = _repo(tmp_path, "ref: refs/heads/main\n", packed=packed)
    assert read_git_revision(repo) == SHA


def test_found_from_a_subdirectory(tmp_path):
    repo = _repo(tmp_path, SHA)
    (repo / "a" / "b").mkdir(parents=True)
    assert read_git_revision(repo / "a" / "b") == SHA


def test_no_repository(tmp_path):
    assert read_git_revision(tmp_path) is None


def test_garbage_and_traversal_are_rejected(tmp_path):
    assert read_git_revision(_repo(tmp_path, "not a sha\n")) is None


def test_ref_with_parent_directory_is_rejected(tmp_path):
    repo = _repo(tmp_path, "ref: refs/../../secret\n")
    (tmp_path.parent / "secret").write_text(SHA)
    assert read_git_revision(repo) is None


def test_symlinked_head_is_ignored(tmp_path):
    git = tmp_path / ".git"
    git.mkdir()
    target = tmp_path / "elsewhere"
    target.write_text(SHA)
    (git / "HEAD").symlink_to(target)
    assert read_git_revision(tmp_path) is None
