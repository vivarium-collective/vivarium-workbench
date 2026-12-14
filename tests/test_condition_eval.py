"""Runtime condition conformance (lib/condition_eval) — the bounded interpreter over
bigraph-schema's safe ``contract_expr`` AST, evaluating a ProcessContract's declared
pre/post/invariant conditions on one update's (inputs, delta)."""
from __future__ import annotations

from bigraph_schema import contract as C

from vivarium_workbench.lib import condition_eval as ce


def _by_kind(rows):
    return {r["kind"]: r for r in rows}


def test_pre_condition_checks_inputs():
    k = C.narrow_condition(C.ProcessContract(summary="x"), "pre", "inputs.prey > 0")
    assert _by_kind(ce.evaluate_conditions(k, {"prey": 10.0}, {}))["pre"]["ok"] is True
    assert _by_kind(ce.evaluate_conditions(k, {"prey": 0.0}, {}))["pre"]["ok"] is False


def test_post_condition_checks_reconstructed_output_state():
    # post is checked on inputs + delta: prey 10 + (-7) = 3  (>= 0 holds)
    k = C.narrow_condition(C.ProcessContract(summary="x"), "post", "outputs.prey >= 0")
    assert _by_kind(ce.evaluate_conditions(k, {"prey": 10.0}, {"prey": -7.0}))["post"]["ok"] is True
    # prey 10 + (-20) = -10  (>= 0 violated)
    violated = _by_kind(ce.evaluate_conditions(k, {"prey": 10.0}, {"prey": -20.0}))["post"]
    assert violated["ok"] is False
    assert violated["reason"]


def test_reducer_and_tol_expression():
    # abs(sum(outputs.mass) - sum(inputs.mass)) <= tol — conservation within tol
    k = C.narrow_condition(
        C.ProcessContract(summary="x"), "invariant",
        "abs(outputs.mass - inputs.mass) <= tol", tol=0.5)
    # mass 100 + 0.2 delta = 100.2; |100.2 - 100| = 0.2 <= 0.5 -> holds
    assert _by_kind(ce.evaluate_conditions(k, {"mass": 100.0}, {"mass": 0.2}))["invariant"]["ok"] is True
    # delta 1.0 -> |1.0| > 0.5 -> violated
    assert _by_kind(ce.evaluate_conditions(k, {"mass": 100.0}, {"mass": 1.0}))["invariant"]["ok"] is False


def test_validity_is_skipped_not_failed():
    k = C.narrow_condition(C.ProcessContract(summary="x"), "validity", "config.rate > 0")
    row = _by_kind(ce.evaluate_conditions(k, {}, {}))["validity"]
    assert row["ok"] is None
    assert "not checked" in row["reason"]


def test_unknown_path_degrades_to_none_not_a_raise():
    k = C.narrow_condition(C.ProcessContract(summary="x"), "pre", "inputs.missing > 0")
    row = _by_kind(ce.evaluate_conditions(k, {"prey": 1.0}, {}))["pre"]
    assert row["ok"] is None
    assert "no value for" in row["reason"]


def test_no_conditions_is_empty():
    assert ce.evaluate_conditions(C.ProcessContract(summary="x"), {"a": 1}, {}) == []


def test_non_numeric_delta_is_omitted_from_post_state():
    # a string delta can't reconstruct a post value; the post check over it degrades
    k = C.narrow_condition(C.ProcessContract(summary="x"), "post", "outputs.tag >= 0")
    row = _by_kind(ce.evaluate_conditions(k, {"tag": "a"}, {"tag": "b"}))["post"]
    assert row["ok"] is None  # outputs.tag not in env → unknown, not a crash
