"""Unit tests for the reproducibility spine (vivarium_workbench.lib.reproduce).

These are hermetic: the real rerun/grade/env pieces are monkeypatched so the
orchestration, reconcile logic, rollup, gate, and badge are tested without
running a simulation. The end-to-end rerun is proven against a real workspace
(spatio-flux) separately.
"""

from __future__ import annotations

import vivarium_workbench.lib.reproduce as R


# --------------------------------------------------------------------------- #
# Pure logic: _reconcile
# --------------------------------------------------------------------------- #
def test_reconcile_reproduced():
    reconcile, reproduced, passed, _ = R._reconcile("passing", "run", "passing")
    assert (reconcile, reproduced, passed) == ("reproduced", True, True)


def test_reconcile_regression_fails_gate():
    reconcile, reproduced, passed, detail = R._reconcile("passing", "run", "failing-bio")
    assert (reconcile, reproduced, passed) == ("regressed", False, False)
    assert "REGRESSION" in detail


def test_reconcile_changed_does_not_fail_gate():
    # A previously-failing study that now passes is a change, not a regression.
    reconcile, reproduced, passed, _ = R._reconcile("failing-bio", "run", "passing")
    assert (reconcile, reproduced, passed) == ("changed", False, True)


def test_reconcile_no_baseline_passes_through():
    reconcile, reproduced, passed, _ = R._reconcile("", "none", "passing")
    assert (reconcile, reproduced, passed) == ("no-baseline", False, True)


def test_reconcile_is_case_insensitive():
    reconcile, *_ = R._reconcile("Passing", "run", "passing")
    assert reconcile == "reproduced"


# --------------------------------------------------------------------------- #
# Pure logic: badge
# --------------------------------------------------------------------------- #
def test_badge_all_green():
    b = R.badge({"total": 43, "reproduced": 43})
    assert b == {"schemaVersion": 1, "label": "reproduces", "message": "43/43 today", "color": "brightgreen"}


def test_badge_regression_is_red():
    assert R.badge({"total": 43, "reproduced": 42, "regressed": ["x"]})["color"] == "red"


def test_badge_error_is_red():
    assert R.badge({"total": 2, "reproduced": 1, "errored": ["x"]})["color"] == "red"


def test_badge_changed_is_yellow():
    assert R.badge({"total": 43, "reproduced": 42, "changed": ["x"]})["color"] == "yellow"


def test_badge_no_studies():
    b = R.badge({"total": 0, "reproduced": 0})
    assert b["message"] == "no studies" and b["color"] == "lightgrey"


# --------------------------------------------------------------------------- #
# Orchestration: reproduce_study (rerun/grade/derive monkeypatched)
# --------------------------------------------------------------------------- #
def _wire(monkeypatch, *, before_verdict, after_verdict, run_rc=200, grade_rc=200,
          before_source="run", after_source="run"):
    """Stub the four composed pieces so reproduce_study runs without a simulator.

    ``_load_study_yaml`` is called twice (before the rerun, after the regrade);
    we return tagged specs and map each to a derived verdict."""
    specs = iter([
        {"_phase": "before", "verdict": before_verdict},
        {"_phase": "after", "verdict": after_verdict},
    ])
    monkeypatch.setattr(R, "_load_study_yaml", lambda ws, slug: next(specs))

    def fake_derive(spec):
        if spec.get("_phase") == "before":
            return {"verdict": before_verdict, "source": before_source, "counts": {}}
        return {"verdict": after_verdict, "source": after_source, "counts": {"PASS": 1},
                "run_id": "run-fresh", "run_age_seconds": 1.0}

    monkeypatch.setattr(R.sd, "run_derived_verdict", fake_derive)
    monkeypatch.setattr(R.cli_runs, "run_study", lambda ws, slug, **kw: ({"run_id": "run-fresh"}, run_rc))
    monkeypatch.setattr(R.study_grade, "grade_study", lambda ws, slug: ({"graded": True}, grade_rc))


def test_reproduce_study_reproduces(monkeypatch, tmp_path):
    _wire(monkeypatch, before_verdict="passing", after_verdict="passing")
    res = R.reproduce_study(tmp_path, "s1")
    assert res.reconcile == "reproduced"
    assert res.reproduced and res.passed
    assert res.recorded_verdict == "passing" and res.fresh_verdict == "passing"
    assert res.run_id == "run-fresh"


def test_reproduce_study_detects_regression(monkeypatch, tmp_path):
    _wire(monkeypatch, before_verdict="passing", after_verdict="failing-bio")
    res = R.reproduce_study(tmp_path, "s1")
    assert res.reconcile == "regressed"
    assert not res.passed


def test_err_detail_surfaces_subprocess_stderr():
    # run_study_canonical returns the subprocess stderr_tail + returncode on a 502;
    # a failing rerun must say WHY (the import error), not just "canonical run failed".
    out = {
        "error": "canonical run failed",
        "returncode": 1,
        "stderr_tail": "Traceback (most recent call last):\nModuleNotFoundError: No module named 'cobra'",
    }
    d = R._err_detail(out)
    assert "canonical run failed" in d
    assert "returncode=1" in d
    assert "No module named 'cobra'" in d


def test_reproduce_study_rerun_failure_is_error(monkeypatch, tmp_path):
    _wire(monkeypatch, before_verdict="passing", after_verdict="passing", run_rc=500)
    res = R.reproduce_study(tmp_path, "s1")
    assert res.reconcile == "error"
    assert not res.passed
    assert "rerun failed" in res.detail


def test_reproduce_study_grade_failure_is_error(monkeypatch, tmp_path):
    _wire(monkeypatch, before_verdict="passing", after_verdict="passing", grade_rc=404)
    res = R.reproduce_study(tmp_path, "s1")
    assert res.reconcile == "error"
    assert not res.passed


# --------------------------------------------------------------------------- #
# Orchestration: reproduce_workspace rollup, gate, badge
# --------------------------------------------------------------------------- #
def test_reproduce_workspace_rolls_up_and_gates(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "_study_slugs", lambda ws: ["a", "b", "c"])
    monkeypatch.setattr(R.env_fingerprint, "compute_env", lambda **kw: {"python": "3.12"})

    canned = {
        "a": R.ReproResult(slug="a", reconcile="reproduced", reproduced=True, passed=True),
        "b": R.ReproResult(slug="b", reconcile="changed", reproduced=False, passed=True),
        "c": R.ReproResult(slug="c", reconcile="regressed", reproduced=False, passed=False),
    }
    monkeypatch.setattr(R, "reproduce_study", lambda ws, slug, **kw: canned[slug])

    report = R.reproduce_workspace(tmp_path)
    s = report["summary"]
    assert s["total"] == 3
    assert s["reproduced"] == 1
    assert s["regressed"] == ["c"]
    assert s["changed"] == ["b"]
    assert s["ok"] is False  # a regression fails the gate
    assert report["badge"]["color"] == "red"
    assert report["env"] == {"python": "3.12"}


def test_reproduce_workspace_strict_fails_on_change(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "_study_slugs", lambda ws: ["a", "b"])
    monkeypatch.setattr(R.env_fingerprint, "compute_env", lambda **kw: {})
    canned = {
        "a": R.ReproResult(slug="a", reconcile="reproduced", reproduced=True, passed=True),
        "b": R.ReproResult(slug="b", reconcile="changed", reproduced=False, passed=True),
    }
    monkeypatch.setattr(R, "reproduce_study", lambda ws, slug, **kw: canned[slug])

    lenient = R.reproduce_workspace(tmp_path)
    assert lenient["summary"]["ok"] is True  # change alone does not fail by default

    strict = R.reproduce_workspace(tmp_path, strict=True)
    assert strict["summary"]["ok"] is False  # --strict fails on any non-reproduction


def test_resolve_slugs_prefers_explicit(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "_study_slugs", lambda ws: ["all1", "all2"])
    assert R._resolve_slugs(tmp_path, ["x", "y"], None) == ["x", "y"]


def test_resolve_slugs_investigation_members(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "_load_investigation_yaml", lambda ws, name: {"studies": ["m1", "m2"]})
    assert R._resolve_slugs(tmp_path, None, "inv") == ["m1", "m2"]


def test_resolve_slugs_defaults_to_all(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "_study_slugs", lambda ws: ["all1", "all2"])
    assert R._resolve_slugs(tmp_path, None, None) == ["all1", "all2"]


# --- P3: environment-drift detection (hermetic, rerun monkeypatched) --------- #
def _wire_env(monkeypatch, *, before_env, after_env, verdict="passing"):
    specs = iter([
        {"_phase": "before", "verdict": verdict,
         "runs": [{"name": "r1", "timestamp": 2, "env_id": before_env}] if before_env else []},
        {"_phase": "after", "verdict": verdict,
         "runs": [{"name": "r2", "timestamp": 3, "env_id": after_env}] if after_env else []},
    ])
    monkeypatch.setattr(R, "_load_study_yaml", lambda ws, slug: next(specs))

    def fake_derive(spec):
        base = {"verdict": spec["verdict"], "source": "run", "counts": {}}
        if spec.get("_phase") == "after":
            base.update(run_id="run-fresh", run_age_seconds=1.0)
        return base

    monkeypatch.setattr(R.sd, "run_derived_verdict", fake_derive)
    monkeypatch.setattr(R.cli_runs, "run_study", lambda ws, slug, **kw: ({"run_id": "run-fresh"}, 200))
    monkeypatch.setattr(R.study_grade, "grade_study", lambda ws, slug: ({"graded": True}, 200))


def test_latest_env_id_picks_newest_run_with_env():
    assert R._latest_env_id({"runs": [
        {"env_id": "old", "timestamp": 1}, {"env_id": "new", "timestamp": 9}, {"env_id": "mid", "timestamp": 5},
    ]}) == "new"
    assert R._latest_env_id({"runs": [{"name": "r", "timestamp": 1}]}) is None  # no env_id
    assert R._latest_env_id({}) is None


def test_reproduce_study_flags_env_drift_as_a_warning(monkeypatch, tmp_path):
    _wire_env(monkeypatch, before_env="AAAA", after_env="BBBB")
    res = R.reproduce_study(tmp_path, "s1")
    assert res.reconcile == "reproduced"                 # the verdict still reproduces
    assert res.env_recorded == "AAAA" and res.env_fresh == "BBBB"
    assert res.env_drift is True
    assert "env drift" in res.detail
    assert res.passed is True                            # drift does NOT fail the gate


def test_reproduce_study_no_drift_when_env_matches(monkeypatch, tmp_path):
    _wire_env(monkeypatch, before_env="SAME", after_env="SAME")
    res = R.reproduce_study(tmp_path, "s1")
    assert res.env_drift is False and res.env_recorded == "SAME"


def test_reproduce_study_no_drift_when_baseline_has_no_env(monkeypatch, tmp_path):
    # older study with no committed env_id — nothing to compare, no false warning
    _wire_env(monkeypatch, before_env=None, after_env="BBBB")
    res = R.reproduce_study(tmp_path, "s1")
    assert res.env_recorded is None and res.env_drift is False
