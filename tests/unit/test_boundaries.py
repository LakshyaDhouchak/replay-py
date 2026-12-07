"""Boundary derivation: only from evidence in the captured request."""

from __future__ import annotations

import ast

from _candidate_helpers import json_body, snapshot

from replay.generators import GeneratorOptions, PytestGenerator
from replay.generators.boundaries import (
    MAX_BOUNDARY_CASES,
    derive_boundary_cases,
)
from replay.generators.expectation import ExpectedBehavior
from replay.replay_engine.request_builder import ReplayRequest


def request(body, *, kind="json", replayable=True):
    return ReplayRequest(
        method="POST",
        url="https://example.test/orders",
        headers=(),
        query=(),
        body=body,
        body_kind=kind,
        body_replayable=replayable,
    )


def test_negative_integer_field_gets_minus_one():
    cases = derive_boundary_cases(request({"quantity": -5, "item": "book"}))
    assert [(c.field, c.value) for c in cases] == [("quantity", -1)]


def test_reason_names_the_field_but_never_the_captured_value():
    (case,) = derive_boundary_cases(request({"quantity": -987654}))
    assert "quantity" in case.reason
    assert "987654" not in case.reason


def test_field_already_minus_one_adds_nothing():
    assert derive_boundary_cases(request({"quantity": -1})) == ()


def test_non_negative_integers_add_nothing():
    assert derive_boundary_cases(request({"a": 0, "b": 1, "c": 10})) == ()


def test_floats_strings_booleans_and_none_are_ignored():
    body = {"f": -2.5, "s": "-3", "b": True, "n": None, "l": [-1, -2]}
    assert derive_boundary_cases(request(body)) == ()


def test_nested_fields_are_ignored():
    assert derive_boundary_cases(request({"order": {"quantity": -5}})) == ()


def test_unsafe_field_names_are_ignored():
    assert derive_boundary_cases(request({"bad-name": -5, "1abc": -5})) == ()


def test_non_json_empty_or_unreplayable_bodies_give_nothing():
    assert derive_boundary_cases(request("-5", kind="text")) == ()
    assert derive_boundary_cases(request(None, kind="empty")) == ()
    assert derive_boundary_cases(request({"q": -5}, replayable=False)) == ()
    assert derive_boundary_cases(request([-5, -6])) == ()


def test_number_of_cases_is_capped():
    body = {f"f{i}": -(i + 2) for i in range(MAX_BOUNDARY_CASES + 4)}
    cases = derive_boundary_cases(request(body))
    assert len(cases) == MAX_BOUNDARY_CASES


def test_generator_adds_cases_only_with_expectation_and_flag():
    snap = snapshot(body=json_body({"quantity": -5, "item": "book"}))
    gen = PytestGenerator()

    with_flag = gen.generate(
        snap,
        GeneratorOptions(
            app_target="m.x:app",
            expected=ExpectedBehavior(422),
            boundary_cases=True,
        ),
    )
    assert [(c.field, c.value) for c in with_flag.boundary_cases] == [("quantity", -1)]
    assert "BOUNDARY_VALUES = [('quantity', -1)]" in with_flag.source
    ast.parse(with_flag.source)
    assert any("boundary" in a.message.lower() for a in with_flag.assumptions)

    without_flag = gen.generate(
        snap,
        GeneratorOptions(app_target="m.x:app", expected=ExpectedBehavior(422)),
    )
    assert without_flag.boundary_cases == ()
    assert "BOUNDARY_VALUES" not in without_flag.source


def test_generator_without_evidence_adds_no_cases():
    snap = snapshot(body=json_body({"item": "book"}))
    candidate = PytestGenerator().generate(
        snap,
        GeneratorOptions(
            app_target="m.x:app",
            expected=ExpectedBehavior(422),
            boundary_cases=True,
        ),
    )
    assert candidate.boundary_cases == ()
    assert "BOUNDARY_VALUES" not in candidate.source


def test_boundary_option_requires_an_expectation():
    import pytest

    with pytest.raises(ValueError, match="--expect-status"):
        GeneratorOptions(boundary_cases=True)
