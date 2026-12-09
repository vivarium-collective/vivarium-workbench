"""Canonical study derivations — the SINGLE source of the rules that the report,
the study page, and the investigation graph all consume. Pure (no I/O). Moved
out of single_study_report.py so the rules are defined once instead of being
hand-kept-identical in Python + two JS files."""
from __future__ import annotations

from viva_workspace.outcomes import canonical_run

GATE_TO_VERDICT = {
    "passed": "passing", "failed": "failing-bio",
    "needs_calibration": "calibrating", "blocked": "blocked",
    "not_started": "not-started",
}
GATE_RESULT_NORM = {
    "pass": "PASS", "passed": "PASS", "ok": "PASS",
    "fail": "FAIL", "failed": "FAIL",
    "partial": "PARTIAL", "mixed": "PARTIAL", "needs_calibration": "PARTIAL",
}
RUN_ERRORED = {"error", "errored", "failed", "crashed", "fail"}
RUN_COMPLETED = {"completed", "complete", "success", "succeeded", "ok", "done", "finished"}


def norm_gate_result(val) -> str:
    """Normalize a ``gate_evaluator.result`` / ``gate_status`` value.

    An empty value (``None``/``""``/whitespace) means "not evaluated yet" ->
    PENDING. A truthy value that ISN'T one of the recognized statuses is a
    real, unexpected result (e.g. a new gate_evaluator outcome this mapping
    hasn't been taught yet) — surface it as ``UNKNOWN:<val>`` rather than
    silently collapsing it to PENDING, which would read as "not run" when a
    run actually happened and produced something this code doesn't recognize.
    """
    s = str(val or "").strip().lower()
    if not s:
        return "PENDING"
    return GATE_RESULT_NORM.get(s, f"UNKNOWN:{s}")


def as_findings(v):
    """Normalize the findings field across authoring forms: a list as-is; a
    dict's `entries` list, else its values; anything else -> []."""
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        entries = v.get("entries")
        return entries if isinstance(entries, list) else list(v.values())
    return []


def verdict(spec: dict) -> str:
    ge = (spec.get("pipeline_gate") or {}).get("gate_evaluator") or {}
    return GATE_TO_VERDICT.get(ge.get("result") or spec.get("gate_status"), "")


def latest_outcomes(spec: dict) -> dict:
    """The outcomes the "Result" strip renders — resolved the SAME way the rest
    of the page (gate summary / behavior-test list / verdict) resolves "which
    run": via ``canonical_run`` (an explicit ``canonical: true`` wins — last one
    if several — else the newest completed run by timestamp). Positional
    newest-first scanning is kept ONLY as the fallback when ``canonical_run``
    yields nothing with outcomes (e.g. the canonical run is an ungraded sweep
    run), so the strip can't disagree with the verdict on a multi-run sweep.
    """
    canon = canonical_run(spec)
    if isinstance(canon, dict) and canon.get("outcomes"):
        return canon["outcomes"]
    for r in reversed(spec.get("runs") or []):
        if isinstance(r, dict) and r.get("outcomes"):
            return r["outcomes"]
    return {}


def run_derived_verdict(spec: dict) -> dict:
    """The study's verdict WITH provenance, preferring the latest graded run.

    A study's authored ``verdict`` / ``gate_status`` is a FILE value: it can
    disagree with what the runs actually show (a stale "passing" authored before
    a run that now fails its tests). This derives the verdict from the canonical
    run's graded ``outcomes`` when any are present, and reports where it came
    from so a caller can show "passing (from a run 2h ago)" vs "passing (authored
    in file)".

    Returns::

        {
          "verdict": <verdict str | authored value | "">,
          "source":  "run" | "file" | "none",
          "run_id":  <canonical run id | None>,
          "run_age_seconds": <float | None>,   # now - run timestamp, when known
          "counts":  {"PASS": n, "FAIL": n, "SKIP": n, "PARTIAL": n},
        }

    ``source`` ``"run"`` means the verdict was computed from graded outcomes;
    ``"file"`` means it fell back to the authored gate verdict (no graded run);
    ``"none"`` means neither was available.
    """
    file_verdict = verdict(spec) or spec.get("verdict") or ""
    canon = canonical_run(spec) if isinstance(spec, dict) else None
    outcomes = canon.get("outcomes") if isinstance(canon, dict) else None

    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0, "PARTIAL": 0}
    if isinstance(outcomes, dict):
        for o in outcomes.values():
            res = str((o or {}).get("result", "")).strip().upper() if isinstance(o, dict) else ""
            if res in counts:
                counts[res] += 1

    graded = sum(counts.values())
    if graded:
        if counts["FAIL"]:
            run_verdict = "failing-bio"
        elif counts["PARTIAL"]:
            run_verdict = "calibrating"
        elif counts["PASS"] and not counts["SKIP"]:
            run_verdict = "passing"
        else:
            # only skips (or pass+skip): ran but couldn't be concluded in code.
            run_verdict = "blocked"
        return {
            "verdict": run_verdict,
            "source": "run",
            "run_id": (canon.get("run_id") or canon.get("name")) if isinstance(canon, dict) else None,
            "run_age_seconds": _run_age_seconds(canon),
            "counts": counts,
        }

    return {
        "verdict": file_verdict,
        "source": "file" if file_verdict else "none",
        "run_id": None,
        "run_age_seconds": None,
        "counts": counts,
    }


def _run_age_seconds(run: dict | None) -> float | None:
    """Seconds since a run's recorded timestamp (float epoch), or None.

    Run entries carry a float epoch ``timestamp`` (composite_runs writes
    ``time.time()``); an ISO-string timestamp is parsed best-effort. Returns
    None when no usable timestamp is present or it is in the future by more than
    a small clock-skew margin."""
    if not isinstance(run, dict):
        return None
    ts = run.get("timestamp")
    epoch: float | None = None
    if isinstance(ts, (int, float)):
        epoch = float(ts)
    elif isinstance(ts, str) and ts.strip():
        from datetime import datetime
        try:
            epoch = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except ValueError:
            epoch = None
    if epoch is None:
        return None
    import time
    age = time.time() - epoch
    return age if age >= -60.0 else None


def key_metrics(spec: dict) -> list[dict]:
    """Behavior-test outcomes as metric chips (PASS/FAIL + the observed value)."""
    metrics = []
    for name, o in latest_outcomes(spec).items():
        if not isinstance(o, dict):
            continue
        res = str(o.get("result", "")).upper()
        observed = o.get("observed")
        metrics.append({
            "label": name,
            "value": observed if observed is not None else res,
            "status": "pass" if res == "PASS" else ("fail" if res == "FAIL" else "warn"),
        })
    return metrics


def insight(spec: dict) -> str:
    """Headline insight: the first finding's statement/summary."""
    for f in as_findings(spec.get("findings")):
        if isinstance(f, dict):
            s = f.get("statement") or f.get("summary")
            if s:
                return s
    return ""


def conclusion_verdicts(spec: dict) -> dict:
    """Three verdict-track results computed from canonical fields (read-only).
    biological_validation ← gate_evaluator.result / gate_status;
    regression_compatibility ← run statuses; explanatory_gain ← finding tiers.
    The authored `basis` free-text is carried through per track."""
    # `conclusion_verdicts` has two authoring forms: the 3-track dict
    # {track: {basis}} (the per-track basis source) and a free-form list
    # [{claim, verdict, basis}] (e.g. param-uq/showcase studies). Only the dict
    # form carries per-track basis; a list (or anything non-dict) yields no
    # per-track basis. Guarding here keeps `_basis` from calling .get on a list.
    authored = spec.get("conclusion_verdicts")
    if not isinstance(authored, dict):
        authored = {}
    ge = (spec.get("pipeline_gate") or {}).get("gate_evaluator") or {}
    bio = norm_gate_result(ge.get("result") or spec.get("gate_status"))

    runs = [r for r in (spec.get("runs") or []) if isinstance(r, dict)]
    if not runs:
        reg = "PENDING"
    else:
        statuses = [str(r.get("status", "")).strip().lower() for r in runs]
        if any(s in RUN_ERRORED for s in statuses):
            reg = "FAIL"
        elif all(s in RUN_COMPLETED for s in statuses):
            reg = "PASS"
        else:
            reg = "PARTIAL"

    findings = [f for f in as_findings(spec.get("findings")) if isinstance(f, dict)]
    if not findings:
        exp = "GAP"
    elif any((f.get("tier") == "interpretation") or f.get("mechanism_origin") for f in findings):
        exp = "PASS"
    else:
        exp = "PARTIAL"

    def _basis(track):
        t = authored.get(track)
        return (t.get("basis", "") if isinstance(t, dict) else "")

    return {
        "biological_validation":    {"result": bio, "basis": _basis("biological_validation")},
        "regression_compatibility": {"result": reg, "basis": _basis("regression_compatibility")},
        "explanatory_gain":         {"result": exp, "basis": _basis("explanatory_gain")},
    }


def derived_block(spec: dict) -> dict:
    """The full derived study-content block embedded into payloads/surfaces."""
    return {
        "conclusion_verdicts": conclusion_verdicts(spec),
        "verdict": verdict(spec),
        "insight": insight(spec),
        "key_metrics": key_metrics(spec),
    }
