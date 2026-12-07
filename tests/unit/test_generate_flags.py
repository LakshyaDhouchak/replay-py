"""CLI behaviour of generate flags and of approve on incomplete candidates."""

from __future__ import annotations

import json

import pytest

from replay.capture.recorder import SnapshotRecorder
from replay.cli.main import build_parser, main
from replay.config.models import ReplayConfig, StorageConfig
from replay.sdk.configure import configure, reset_config
from replay.snapshots.storage import SnapshotStore


def record(recorder, body, path="/orders"):
    return recorder(
        {
            "capture_version": 1,
            "request_id": "r",
            "request": {
                "method": "POST",
                "url": f"https://example.test{path}",
                "headers": {"content-type": "application/json"},
                "body": {"kind": "json", "value": body},
                "body_started": True,
            },
            "response": {"status_code": 500, "headers": {}, "body": None, "started": True},
            "exception": None,
        }
    ).snapshot_id


@pytest.fixture
def env(tmp_path):
    config = ReplayConfig(storage=StorageConfig(directory=tmp_path / ".replay"))
    configure(config)
    project = tmp_path / "project"
    project.mkdir()
    recorder = SnapshotRecorder(SnapshotStore(config.storage))
    yield {
        "config": config,
        "project": project,
        "plain": record(recorder, {"item": "book"}),
        "negative": record(recorder, {"item": "book", "quantity": -5}, "/neg"),
    }
    reset_config()


def generated(env):
    directory = env["config"].storage.directory / "generated"
    return sorted(directory.glob("*.json"))


def metadata(env, index=0):
    return json.loads(generated(env)[index].read_text())


def gen(env, snap, *flags):
    return main(["generate", env[snap], "--app", "m.x:app", *flags])


def approve(env, name, *extra):
    return main(
        ["approve", name, "--project-root", str(env["project"]), "--reviewer", "alice", *extra]
    )


# --- parsing -------------------------------------------------------------


def test_parser_accepts_expectation_flags():
    args = build_parser().parse_args(
        [
            "generate",
            "s",
            "--expect-status",
            "422",
            "--expect-json-key",
            "detail",
            "--expect-json-key",
            "code",
            "--boundary",
        ]
    )
    assert args.expect_status == 422
    assert args.expect_json_key == ["detail", "code"]
    assert args.boundary is True


def test_parser_defaults_mean_no_expectation():
    args = build_parser().parse_args(["generate", "s"])
    assert (args.expect_status, args.expect_json_key, args.boundary) == (
        None,
        None,
        False,
    )


def test_non_numeric_status_is_a_usage_error(env, capsys):
    with pytest.raises(SystemExit) as raised:
        main(["generate", env["plain"], "--expect-status", "abc"])
    assert raised.value.code == 2


# --- complete vs incomplete ---------------------------------------------


def test_without_expect_status_the_candidate_is_incomplete(env, capsys):
    assert gen(env, "plain") == 0
    out = capsys.readouterr()
    assert "INCOMPLETE" in out.out + out.err
    assert "--expect-status 422" in out.out + out.err
    data = metadata(env)
    assert data["status"] == "generated"
    assert data["complete"] is False
    assert data["expected_behavior"] is None


def test_with_expect_status_the_candidate_needs_review(env, capsys):
    assert gen(env, "plain", "--expect-status", "422") == 0
    assert "needs_review" in capsys.readouterr().out
    data = metadata(env)
    assert data["status"] == "needs_review"
    assert data["expected_behavior"] == {"status_code": 422, "json_keys": []}


def test_expected_json_keys_are_stored_and_asserted(env):
    assert gen(env, "plain", "--expect-status", "422", "--expect-json-key", "detail") == 0
    assert metadata(env)["expected_behavior"]["json_keys"] == ["detail"]
    source = (generated(env)[0].with_suffix(".py")).read_text()
    assert "EXPECTED_JSON_KEYS = ('detail',)" in source
    assert "EXPECTED_STATUS = 422" in source


def test_generated_test_never_uses_a_weak_status_check(env):
    gen(env, "plain", "--expect-status", "422")
    gen(env, "plain", "--stdout")
    source = (generated(env)[0].with_suffix(".py")).read_text()
    assert "< 500" not in source
    assert "assert response.status_code == EXPECTED_STATUS" in source


@pytest.mark.parametrize("code", ["500", "503", "100", "0", "-3", "600"])
def test_bad_expected_status_is_refused_and_nothing_is_saved(env, capsys, code):
    assert gen(env, "plain", "--expect-status", code) == 2
    assert capsys.readouterr().err.strip()
    assert generated(env) == []


def test_json_key_without_status_is_refused(env, capsys):
    assert gen(env, "plain", "--expect-json-key", "detail") == 2
    assert "--expect-status" in capsys.readouterr().err
    assert generated(env) == []


def test_invalid_json_key_is_refused(env):
    assert gen(env, "plain", "--expect-status", "422", "--expect-json-key", "bad key") == 2
    assert generated(env) == []


def test_boundary_without_status_is_refused(env, capsys):
    assert gen(env, "negative", "--boundary") == 2
    assert "--expect-status" in capsys.readouterr().err
    assert generated(env) == []


# --- boundary ------------------------------------------------------------


def test_boundary_adds_a_case_only_with_evidence(env, capsys):
    assert gen(env, "negative", "--expect-status", "422", "--boundary") == 0
    out = capsys.readouterr().out
    assert "Boundary cases added: 1" in out
    data = metadata(env)
    assert [(b["field"], b["value"]) for b in data["boundary_cases"]] == [("quantity", -1)]
    assert any("quantity" in a["message"] for a in data["assumptions"])


def test_boundary_with_no_evidence_says_so(env, capsys):
    assert gen(env, "plain", "--expect-status", "422", "--boundary") == 0
    assert "No boundary cases added" in capsys.readouterr().out
    assert metadata(env)["boundary_cases"] == []


def test_boundary_is_off_by_default(env):
    gen(env, "negative", "--expect-status", "422")
    assert metadata(env)["boundary_cases"] == []


# --- stdout / idempotence / force ---------------------------------------


def test_stdout_prints_and_saves_nothing(env, capsys):
    assert gen(env, "plain", "--expect-status", "422", "--stdout") == 0
    assert "EXPECTED_STATUS = 422" in capsys.readouterr().out
    assert generated(env) == []


def test_stdout_of_incomplete_candidate_warns(env, capsys):
    assert gen(env, "plain", "--stdout") == 0
    out = capsys.readouterr()
    assert "INCOMPLETE" in out.out
    assert "cannot be approved" in out.err


def test_identical_regeneration_changes_nothing(env, capsys):
    gen(env, "plain", "--expect-status", "422")
    capsys.readouterr()
    assert gen(env, "plain", "--expect-status", "422") == 0
    assert "nothing changed" in capsys.readouterr().out
    assert len(generated(env)) == 1


def test_finishing_an_incomplete_candidate_replaces_it(env):
    gen(env, "plain")
    assert metadata(env)["status"] == "generated"
    assert gen(env, "plain", "--expect-status", "422") == 0
    assert len(generated(env)) == 1
    assert metadata(env)["status"] == "needs_review"


def test_different_expectation_needs_force(env, capsys):
    gen(env, "plain", "--expect-status", "422")
    capsys.readouterr()
    assert gen(env, "plain", "--expect-status", "404") == 1
    assert "--force" in capsys.readouterr().err
    assert gen(env, "plain", "--expect-status", "404", "--force") == 0
    assert metadata(env)["expected_behavior"]["status_code"] == 404


# --- approve refuses incomplete candidates ------------------------------


def test_approve_refuses_incomplete_candidate(env, capsys):
    gen(env, "plain")
    name = generated(env)[0].stem
    capsys.readouterr()

    assert approve(env, name, "--yes") == 1
    out = capsys.readouterr()
    assert "incomplete" in out.err
    assert "--expect-status" in out.out
    assert not (env["project"] / "tests" / "replay").exists()
    assert metadata(env)["status"] == "generated"


def test_approve_by_candidate_id_also_refuses(env, capsys):
    gen(env, "plain")
    candidate_id = metadata(env)["candidate_id"]
    assert approve(env, candidate_id, "--yes") == 1
    assert not (env["project"] / "tests" / "replay").exists()


def test_incomplete_refusal_comes_before_any_prompt(env, capsys):
    gen(env, "plain")
    name = generated(env)[0].stem
    # No --yes and no terminal: a prompt would exit 2; a refusal exits 1.
    assert approve(env, name) == 1


def test_approve_works_after_the_candidate_is_completed(env):
    gen(env, "plain")
    name = generated(env)[0].stem
    assert approve(env, name, "--yes") == 1
    gen(env, "plain", "--expect-status", "422")
    assert approve(env, name, "--yes", "--accept-low-confidence") == 0
    assert (env["project"] / "tests" / "replay" / f"{name}.py").is_file()
    assert metadata(env)["status"] == "approved"


def test_approve_library_refuses_tampered_complete_flag(env):
    """A candidate whose metadata claims NEEDS_REVIEW but has no
    expectation cannot be approved."""
    from replay.exceptions import ReviewError
    from replay.generators.store import CandidateStore
    from replay.review.approval import approve_candidate
    from replay.review.audit import AuditLog

    gen(env, "plain", "--expect-status", "422")
    path = generated(env)[0]
    data = json.loads(path.read_text())
    data["expected_behavior"] = None
    path.write_text(json.dumps(data))

    with pytest.raises(ReviewError, match="no confirmed expected behaviour"):
        approve_candidate(
            CandidateStore(env["config"].storage),
            path.stem,
            reviewer="alice",
            project_root=env["project"],
            audit=AuditLog(env["config"].storage),
            acknowledge_low_confidence=True,
        )


def test_review_lists_incomplete_candidates_and_explains_next_step(env, capsys):
    gen(env, "plain")
    name = generated(env)[0].stem
    capsys.readouterr()
    assert main(["review"]) == 0
    assert name in capsys.readouterr().out
    assert main(["review", name]) == 0
    assert "--expect-status" in capsys.readouterr().out
    assert main(["review", "--status", "generated"]) == 0
    assert name in capsys.readouterr().out
