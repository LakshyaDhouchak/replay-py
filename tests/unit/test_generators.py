"""Tests for regression test generation."""

from __future__ import annotations

import ast
import copy
import subprocess
import sys

import pytest

from replay.exceptions import GenerationError
from replay.generators import (
    ConfidenceLevel,
    GeneratorOptions,
    PytestGenerator,
)
from replay.generators.expectation import ExpectedBehavior
from replay.generators.templates import literal
from replay.generators.validation import validate_generated_source


def make_snapshot(**overrides):
    snapshot = {
        "format": "replay.snapshot",
        "schema_version": 1,
        "snapshot_id": "snap-ABC_123",
        "captured_at": "2026-12-05T10:00:00+00:00",
        "request": {
            "method": "POST",
            "url": "https://example.test/orders",
            "headers": [
                ["content-type", "application/json"],
                ["authorization", "[REDACTED]"],
                ["x-api-key", "[REDACTED]"],
                ["x-trace", "abc"],
            ],
            "query": [["source", "api"]],
            "body": {"kind": "json", "value": {"item": "book", "qty": 2}},
        },
        "response": {"status_code": 500, "headers": [], "body": None},
        "failure": {
            "type": "ValueError",
            "message": "boom",
            "traceback": "Traceback ...",
        },
        "metadata": {},
    }
    snapshot.update(overrides)
    return snapshot


def generate(snapshot=None, **option_kwargs):
    return PytestGenerator().generate(
        snapshot or make_snapshot(),
        GeneratorOptions(**option_kwargs),
    )


def test_generates_valid_python_with_expected_content():
    candidate = generate(app_target="myapp.main:app", expected=ExpectedBehavior(422))

    ast.parse(candidate.source)
    assert candidate.filename == f"{candidate.test_name}.py"
    assert candidate.test_name.startswith("test_replay_snap_abc_123_")
    assert "REQUEST_METHOD = 'POST'" in candidate.source
    assert "REQUEST_PATH = '/orders'" in candidate.source
    assert "REQUEST_JSON = {'item': 'book', 'qty': 2}" in candidate.source
    assert "EXPECTED_STATUS = 422" in candidate.source
    assert "response.status_code == EXPECTED_STATUS" in candidate.source
    assert "< 500" not in candidate.source
    assert "APP_TARGET = 'myapp.main:app'" in candidate.source


def test_query_and_header_pairs_are_emitted_as_tuples():
    # Lists broke urlencode() in the generated test once; pairs must be tuples.
    source = generate(app_target="myapp.main:app").source
    query_line = next(line for line in source.splitlines() if line.startswith("REQUEST_QUERY"))

    assert "[(" in query_line and "[[" not in query_line


def test_never_copies_auth_or_redacted_headers():
    source = generate().source

    assert "authorization" not in source.lower()
    assert "x-api-key" not in source.lower()
    assert "[REDACTED]" not in source
    assert "x-trace" in source


def test_without_app_target_expects_client_fixture():
    source = generate().source

    assert "import_module" not in source
    assert "TestClient" not in source
    assert "def test_replay_" in source


def test_candidate_id_is_deterministic():
    assert generate().candidate_id == generate().candidate_id
    other = make_snapshot(snapshot_id="different")
    assert generate(other).candidate_id != generate().candidate_id


def test_high_confidence_for_complete_replayable_request():
    snapshot = make_snapshot()
    snapshot["request"]["headers"] = [["content-type", "application/json"]]
    candidate = generate(snapshot, app_target="myapp.main:app", expected=ExpectedBehavior(422))
    assert candidate.confidence.level is ConfidenceLevel.HIGH


def test_redacted_body_lowers_confidence_and_adds_assumption():
    snapshot = make_snapshot()
    snapshot["request"]["body"] = {
        "kind": "json",
        "value": {"password": "[REDACTED]"},
    }
    candidate = generate(snapshot, app_target="myapp.main:app")

    codes = {a.code.value for a in candidate.assumptions}
    assert "redacted_values" in codes
    assert candidate.confidence.level is not ConfidenceLevel.HIGH


def test_truncated_body_is_low_confidence_and_not_embedded():
    snapshot = make_snapshot()
    snapshot["request"]["body"] = {
        "kind": "json",
        "value": {"secret": "x"},
        "truncated": True,
    }
    candidate = generate(snapshot, app_target="myapp.main:app")

    assert candidate.confidence.level is ConfidenceLevel.LOW
    assert "REQUEST_JSON" not in candidate.source
    assert "body_not_replayable" in {a.code.value for a in candidate.assumptions}


@pytest.mark.parametrize("captured", [500, 502, 422, 400])
@pytest.mark.parametrize("expected", [None, ExpectedBehavior(422)])
def test_generator_never_writes_a_weak_status_check(captured, expected):
    snapshot = make_snapshot()
    snapshot["response"]["status_code"] = captured
    source = generate(snapshot, expected=expected).source

    assert "< 500" not in source
    assert "!= REPLAY_CAPTURED_STATUS" not in source
    assert not any(
        isinstance(node, ast.Compare)
        and any(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops)
        for node in ast.walk(ast.parse(source))
    )


def test_hostile_values_are_embedded_as_literals_only():
    snapshot = make_snapshot()
    evil = "x'\"\n__import__('os').system('echo pwned')  #"
    snapshot["request"]["query"] = [["q", evil]]
    snapshot["request"]["body"] = {"kind": "text", "value": evil}
    snapshot["failure"]["message"] = evil
    candidate = generate(snapshot)

    tree = ast.parse(candidate.source)
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "__import__"
    ]
    assert calls == []
    assert "pwned" not in candidate.source.split("REQUEST_QUERY")[0]


def test_hostile_snapshot_id_makes_safe_names():
    # The store only allows [A-Za-z0-9_-], but the generator must not
    # depend on that.
    snapshot = make_snapshot(snapshot_id="a-b")
    candidate = generate(snapshot)
    assert candidate.test_name.isidentifier()


def test_invalid_snapshot_raises_generation_error():
    snapshot = copy.deepcopy(make_snapshot())
    del snapshot["request"]
    with pytest.raises(GenerationError):
        generate(snapshot)


def test_unsafe_url_scheme_is_rejected():
    snapshot = make_snapshot()
    snapshot["request"]["url"] = "file:///etc/passwd"
    with pytest.raises(GenerationError):
        generate(snapshot)


@pytest.mark.parametrize(
    "target",
    ["", "no_colon", "a:b:c", "a.b:c d", "os:system; x", "../x:y"],
)
def test_invalid_app_target_rejected(target):
    with pytest.raises(ValueError):
        GeneratorOptions(app_target=target)


@pytest.mark.parametrize(
    "source",
    [
        "import os\ndef test_x(client):\n    pass\n",
        "def test_x(client):\n    eval('1')\n",
        "def test_x(client):\n    open('f')\n",
        "def test_x(client):\n    client.__class__\n",
        "x = 1\n",
        "def test_a(client):\n    pass\ndef test_b(client):\n    pass\n",
        "def test_x(client, other):\n    pass\n",
        "print('hi')\n",
        "def test_x(client:\n",
    ],
)
def test_validation_rejects_unsafe_source(source):
    with pytest.raises(GenerationError):
        validate_generated_source(source, max_bytes=10_000)


def test_validation_enforces_size_limit():
    with pytest.raises(GenerationError):
        validate_generated_source("def test_x(client):\n    pass\n", max_bytes=5)


def test_literal_rejects_unsupported_types():
    with pytest.raises(GenerationError):
        literal(object())
    with pytest.raises(GenerationError):
        literal(float("nan"))
    with pytest.raises(GenerationError):
        literal({1: "x"})


def _run_generated(tmp_path, candidate):
    (tmp_path / candidate.filename).write_text(candidate.source)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            str(tmp_path / candidate.filename),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(tmp_path), "PATH": ""},
    )


def test_generated_test_runs_against_a_real_app(tmp_path):
    pytest.importorskip("httpx")
    pytest.importorskip("starlette")

    (tmp_path / "demo_app.py").write_text(
        "from starlette.applications import Starlette\n"
        "from starlette.responses import JSONResponse\n"
        "from starlette.routing import Route\n"
        "async def orders(request):\n"
        "    return JSONResponse({'ok': True})\n"
        "app = Starlette(routes=[Route('/orders', orders, "
        "methods=['POST'])])\n"
    )

    # The app answers 200 with an "ok" key: a matching expectation is green.
    green = _run_generated(
        tmp_path,
        generate(
            app_target="demo_app:app",
            expected=ExpectedBehavior(200, ("ok",)),
        ),
    )
    assert green.returncode == 0, green.stdout + green.stderr

    # A different expectation must fail: the test checks the exact status.
    red = _run_generated(
        tmp_path,
        generate(app_target="demo_app:app", expected=ExpectedBehavior(422)),
    )
    assert red.returncode == 1, red.stdout + red.stderr

    # An unconfirmed candidate fails loudly instead of passing weakly.
    incomplete = _run_generated(tmp_path, generate(app_target="demo_app:app"))
    assert incomplete.returncode == 1
    assert "INCOMPLETE" in incomplete.stdout
