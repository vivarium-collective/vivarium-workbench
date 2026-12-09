from vivarium_workbench.lib import study_derivations as D


def test_conclusion_verdicts_passed_gate_completed_runs_interp_finding():
    spec = {
        "pipeline_gate": {"gate_evaluator": {"result": "passed"}},
        "runs": [{"status": "completed"}, {"status": "complete"}],
        "findings": [{"tier": "interpretation", "statement": "X dominates"}],
        "conclusion_verdicts": {"biological_validation": {"basis": "b1"}},
    }
    cv = D.conclusion_verdicts(spec)
    assert cv["biological_validation"] == {"result": "PASS", "basis": "b1"}
    assert cv["regression_compatibility"]["result"] == "PASS"
    assert cv["explanatory_gain"]["result"] == "PASS"


def test_regression_fail_when_a_run_errored():
    spec = {"runs": [{"status": "completed"}, {"status": "errored"}]}
    assert D.conclusion_verdicts(spec)["regression_compatibility"]["result"] == "FAIL"


def test_regression_partial_when_mixed_and_pending_when_none():
    assert D.conclusion_verdicts({"runs": [{"status": "completed"}, {"status": "queued"}]})["regression_compatibility"]["result"] == "PARTIAL"
    assert D.conclusion_verdicts({})["regression_compatibility"]["result"] == "PENDING"


def test_explanatory_gap_then_partial_then_pass():
    assert D.conclusion_verdicts({})["explanatory_gain"]["result"] == "GAP"
    assert D.conclusion_verdicts({"findings": [{"statement": "plain"}]})["explanatory_gain"]["result"] == "PARTIAL"
    assert D.conclusion_verdicts({"findings": [{"mechanism_origin": "y"}]})["explanatory_gain"]["result"] == "PASS"


def test_bio_failed_and_pending_normalization():
    assert D.conclusion_verdicts({"gate_status": "failed"})["biological_validation"]["result"] == "FAIL"
    assert D.conclusion_verdicts({"gate_status": "needs_calibration"})["biological_validation"]["result"] == "PARTIAL"
    assert D.conclusion_verdicts({})["biological_validation"]["result"] == "PENDING"


def test_norm_gate_result_empty_is_pending():
    assert D.norm_gate_result(None) == "PENDING"
    assert D.norm_gate_result("") == "PENDING"
    assert D.norm_gate_result("   ") == "PENDING"


def test_norm_gate_result_recognized_values_map():
    assert D.norm_gate_result("passed") == "PASS"
    assert D.norm_gate_result("FAILED") == "FAIL"
    assert D.norm_gate_result("needs_calibration") == "PARTIAL"


def test_norm_gate_result_truthy_unrecognized_is_surfaced_not_hidden():
    # A real, unexpected status must NOT masquerade as PENDING ("not run
    # yet") — it's visibly flagged instead so it can't be mistaken for "no
    # data" when a run actually produced a status this mapping doesn't know.
    assert D.norm_gate_result("some_new_status") == "UNKNOWN:some_new_status"
    assert D.norm_gate_result("Skipped") == "UNKNOWN:skipped"


def test_verdict_insight_key_metrics():
    assert D.verdict({"gate_status": "passed"}) == "passing"
    assert D.verdict({}) == ""
    assert D.insight({"findings": [{"summary": "the insight"}]}) == "the insight"
    assert D.insight({}) == ""
    km = D.key_metrics({"runs": [{"outcomes": {"t1": {"result": "PASS", "observed": 1.2}}}]})
    assert km == [{"label": "t1", "value": 1.2, "status": "pass"}]


def test_findings_dict_entries_form_honored():
    # {entries:[...]} authoring form (e.g. mbp-06) — explanatory_gain must not be GAP
    spec = {"findings": {"entries": [{"statement": "a gap", "axis": "A"}]}}
    cv = D.conclusion_verdicts(spec)
    assert cv["explanatory_gain"]["result"] == "PARTIAL"   # findings exist, none interpretation-tier
    assert D.insight(spec) == "a gap"
    # interpretation-tier entry -> PASS
    spec2 = {"findings": {"entries": [{"statement": "x", "tier": "interpretation"}]}}
    assert D.conclusion_verdicts(spec2)["explanatory_gain"]["result"] == "PASS"


def test_derived_block_has_four_keys():
    b = D.derived_block({"gate_status": "passed"})
    assert set(b) == {"conclusion_verdicts", "verdict", "insight", "key_metrics"}


def test_latest_outcomes_resolves_canonical_not_positional():
    # A later run flagged `canonical: true` (a PASS) must win over the
    # positional newest-first scan, which would land on the other run (a FAIL)
    # — the strip would otherwise disagree with the verdict/gate on a sweep.
    spec = {"runs": [
        {"name": "r1", "status": "completed", "timestamp": "2026-01-01",
         "canonical": True,
         "outcomes": {"growth": {"result": "PASS", "observed": 2.0}}},
        {"name": "r2", "status": "completed", "timestamp": "2026-02-01",
         "outcomes": {"growth": {"result": "FAIL", "observed": 0.1}}},
    ]}
    assert D.latest_outcomes(spec)["growth"]["result"] == "PASS"
    km = D.key_metrics(spec)
    assert km == [{"label": "growth", "value": 2.0, "status": "pass"}]


def test_latest_outcomes_falls_back_to_positional_without_canonical():
    # No `canonical` flag anywhere and canonical_run yields a run without
    # outcomes (last run, un-graded) -> positional newest-first fallback finds
    # the graded run.
    spec = {"runs": [
        {"name": "r1", "outcomes": {"growth": {"result": "PASS"}}},
        {"name": "r2"},  # last run, no outcomes, no status, no canonical flag
    ]}
    assert D.latest_outcomes(spec)["growth"]["result"] == "PASS"


def test_latest_outcomes_empty_when_no_runs():
    assert D.latest_outcomes({}) == {}
    assert D.latest_outcomes({"runs": []}) == {}


def test_list_form_conclusion_verdicts_does_not_crash():
    # param-uq/showcase studies author conclusion_verdicts as a LIST, not the
    # 3-track dict. derived_block must not crash (regression: study page 500).
    spec = {"gate_status": "passed", "runs": [{"status": "completed"}],
            "conclusion_verdicts": [{"claim": "X dominates", "verdict": "supported", "basis": "Sobol 0.97"}]}
    cv = D.conclusion_verdicts(spec)
    assert cv["biological_validation"]["result"] == "PASS"
    assert cv["biological_validation"]["basis"] == ""   # no per-track basis from list form
    assert set(D.derived_block(spec)) == {"conclusion_verdicts", "verdict", "insight", "key_metrics"}


# --- run-derived verdict + provenance (P2: stale authored verdict) ----------
import time as _time  # noqa: E402


def test_run_derived_verdict_prefers_failing_run_over_stale_authored():
    """A study authored 'passed' whose latest run FAILS a test must surface a
    run-derived 'failing-bio' with source='run' and a run age — not the stale
    file value (vivarium-workbench field test: list_studies showed a passing
    study whose fresh run failed its growth tests)."""
    spec = {
        "pipeline_gate": {"gate_evaluator": {"result": "passed"}},
        "runs": [{
            "name": "r1", "run_id": "r1", "status": "completed",
            "timestamp": _time.time() - 3600,
            "outcomes": {"growth": {"result": "FAIL"}, "persist": {"result": "PASS"}},
        }],
    }
    assert D.verdict(spec) == "passing"  # the stale authored/file value
    dv = D.run_derived_verdict(spec)
    assert dv["verdict"] == "failing-bio"
    assert dv["source"] == "run"
    assert dv["run_id"] == "r1"
    assert 3500 < dv["run_age_seconds"] < 3700
    assert dv["counts"] == {"PASS": 1, "FAIL": 1, "SKIP": 0, "PARTIAL": 0}


def test_run_derived_verdict_all_pass_is_passing_from_run():
    spec = {"runs": [{"name": "r", "run_id": "r", "status": "completed",
                      "timestamp": _time.time(),
                      "outcomes": {"a": {"result": "PASS"}, "b": {"result": "PASS"}}}]}
    dv = D.run_derived_verdict(spec)
    assert (dv["verdict"], dv["source"]) == ("passing", "run")


def test_run_derived_verdict_falls_back_to_authored_file_value():
    """No graded run → the authored gate verdict, labelled source='file'."""
    dv = D.run_derived_verdict({"pipeline_gate": {"gate_evaluator": {"result": "passed"}}})
    assert dv["verdict"] == "passing"
    assert dv["source"] == "file"
    assert dv["run_id"] is None and dv["run_age_seconds"] is None


def test_run_derived_verdict_only_skips_is_blocked_from_run():
    spec = {"runs": [{"name": "r", "run_id": "r", "status": "completed",
                      "timestamp": _time.time(),
                      "outcomes": {"a": {"result": "SKIP"}}}]}
    dv = D.run_derived_verdict(spec)
    assert (dv["verdict"], dv["source"]) == ("blocked", "run")


def test_run_derived_verdict_nothing_is_none():
    dv = D.run_derived_verdict({"name": "s"})
    assert dv["source"] == "none" and dv["verdict"] == ""
