"""The reproducibility spine: rerun → regrade → fresh-vs-recorded verdict → env drift.

This is a *thin orchestrator* over machinery that already exists — it writes no new
run / grade / verdict / environment code. For each study it:

1. reads the **recorded** verdict committed in ``study.yaml``
   (:func:`study_derivations.run_derived_verdict` on the current spec),
2. **reruns** the study's canonical command
   (:func:`cli_runs.run_study` with ``canonical=True``),
3. **regrades** the fresh run, which writes the computed outcomes back into
   ``study.yaml`` (:func:`study_grade.grade_study`),
4. reads the **fresh** verdict the same way,
5. compares the baseline run's env fingerprint (``env_id``, committed in
   ``study.yaml``'s run entries) against the rerun's — a mismatch is flagged as
   ``env_drift`` (a WARNING, not a gate failure: the reproduction happened under a
   different simulator environment, which is weaker evidence), and
6. stamps the library versions + date the rerun ran under
   (:func:`env_fingerprint.compute_env`).

A study *reproduces* when its fresh verdict matches the recorded one. The headline
failure is a **regression**: a study that was ``passing`` when committed no longer
is. That — and an outright rerun error — fails the gate (exit 1); a merely *changed*
verdict (e.g. a previously-failing study that now passes) is surfaced but does not
fail by default (use ``--strict`` to fail on any non-reproduction).

The output is a JSON report (one :class:`ReproResult` per study + a workspace env
block + date) and a shields-style "reproduces" endpoint badge. The same call backs
``vwb reproduce`` (local + CI) so every workspace's reproducibility check is one
code path, not a bespoke per-repo script.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from vivarium_workbench.lib import (
    cli_runs,
    study_grade,
)
from viva_core import (
    env_fingerprint,
    study_derivations as sd,
)
from vivarium_workbench.lib.mcp_study import (
    _load_investigation_yaml,
    _load_study_yaml,
    _study_slugs,
)

# Verdicts (from run_derived_verdict) that count as a passing study.
_PASSING = {"passing"}


def _is_passing(verdict: str | None) -> bool:
    return (verdict or "").strip().lower() in _PASSING


def _err_detail(out: dict | None) -> str:
    """A debuggable one-line error from a failed rerun/grade response.

    ``run_study_canonical`` returns the subprocess ``stderr_tail`` / ``stdout_tail``
    and ``returncode`` on a 502 — surface them so a failing rerun says WHY it
    failed (an import error, a missing dep), not just "canonical run failed"."""
    o = out if isinstance(out, dict) else {}
    parts = [str(o.get("error", out))]
    if o.get("returncode") is not None:
        parts.append(f"returncode={o['returncode']}")
    tail = (o.get("stderr_tail") or o.get("stdout_tail") or "").strip()
    if tail:
        parts.append(tail[-800:])
    return " | ".join(parts)


@dataclass
class ReproResult:
    """One study's reproducibility outcome."""

    slug: str
    recorded_verdict: str = ""
    recorded_source: str = "none"  # run | file | none
    fresh_verdict: str = ""
    fresh_source: str = "none"
    reconcile: str = "error"  # reproduced | regressed | changed | no-baseline | error
    reproduced: bool = False
    passed: bool = False  # gate contribution: not (regressed | error)
    counts: dict[str, int] = field(default_factory=dict)
    run_id: str | None = None
    run_age_seconds: float | None = None
    # Environment drift (reproducibility spine): the baseline run's env fingerprint
    # vs the rerun's. A mismatch is a WARNING, not a gate failure — reproducing under
    # a drifted environment is weaker evidence, but the verdict still decides the gate.
    env_recorded: str | None = None
    env_fresh: str | None = None
    env_drift: bool = False
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _derive(spec: dict | None) -> dict:
    if not isinstance(spec, dict):
        return {"verdict": "", "source": "none", "counts": {}}
    try:
        return sd.run_derived_verdict(spec) or {}
    except Exception as exc:  # noqa: BLE001 — a bad spec must not abort the sweep
        return {"verdict": "", "source": "none", "counts": {}, "_error": str(exc)}


def _latest_env_id(spec: dict | None) -> str | None:
    """The env_id of a study's newest committed run — its recorded simulator
    environment. ``study.yaml`` run entries carry ``env_id`` (the run-recording path
    commits it); the newest one is the environment the recorded verdict was produced
    under. ``None`` when no committed run carries an env_id (older studies)."""
    runs = [
        r for r in ((spec or {}).get("runs") or [])
        if isinstance(r, dict) and r.get("env_id")
    ]
    if not runs:
        return None
    runs.sort(key=lambda r: r.get("timestamp") or 0, reverse=True)
    return runs[0].get("env_id")


def reproduce_study(ws_root: Path, slug: str, *, steps: int | None = None) -> ReproResult:
    """Rerun one study's canonical command, regrade it, compare the fresh verdict to
    the one recorded in ``study.yaml``, and flag simulator-environment drift between
    the baseline run and the rerun."""
    ws_root = Path(ws_root)
    res = ReproResult(slug=slug)

    # 1. Recorded baseline — read BEFORE the rerun/regrade overwrites outcomes.
    before = _load_study_yaml(ws_root, slug) or {}
    rec = _derive(before)
    res.recorded_verdict = rec.get("verdict") or ""
    res.recorded_source = rec.get("source") or "none"

    # 2. Rerun the canonical command.
    try:
        out, rc = cli_runs.run_study(ws_root, slug, canonical=True, steps=steps)
    except Exception as exc:  # noqa: BLE001
        res.reconcile, res.detail = "error", f"rerun raised: {exc}"
        return res
    if rc not in (200, 0):
        res.reconcile = "error"
        res.detail = f"rerun failed (rc={rc}): {_err_detail(out)}"
        return res

    # 3. Regrade the fresh run (writes computed outcomes back into study.yaml).
    try:
        grade_out, grc = study_grade.grade_study(ws_root, slug)
    except Exception as exc:  # noqa: BLE001
        res.reconcile, res.detail = "error", f"grade raised: {exc}"
        return res
    if grc not in (200, 0):
        res.reconcile = "error"
        res.detail = f"grade failed (rc={grc}): {_err_detail(grade_out)}"
        return res

    # 4. Fresh verdict, read the same way the dashboard/connector do.
    after = _load_study_yaml(ws_root, slug) or {}
    fresh = _derive(after)
    res.fresh_verdict = fresh.get("verdict") or ""
    res.fresh_source = fresh.get("source") or "none"
    res.counts = fresh.get("counts") or {}
    res.run_id = fresh.get("run_id")
    res.run_age_seconds = fresh.get("run_age_seconds")

    # 5. Environment drift — the baseline run's env fingerprint vs the rerun's. Both
    # env_ids are computed by the same run-recording path (committed into study.yaml's
    # run entries), so they are directly comparable. A mismatch is surfaced as a
    # WARNING: the reproduction happened under a DIFFERENT simulator environment
    # (package/version/commit), which is weaker evidence — but it does not fail the
    # gate (the verdict reconcile below does).
    res.env_recorded = _latest_env_id(before)
    res.env_fresh = _latest_env_id(after)
    res.env_drift = bool(
        res.env_recorded and res.env_fresh and res.env_recorded != res.env_fresh
    )

    # 6. Reconcile fresh vs recorded.
    res.reconcile, res.reproduced, res.passed, res.detail = _reconcile(
        res.recorded_verdict, res.recorded_source, res.fresh_verdict
    )
    if res.env_drift:
        res.detail = (
            f"{res.detail} [env drift: baseline {res.env_recorded} != rerun {res.env_fresh}]"
        )
    return res


def _reconcile(
    recorded: str, recorded_source: str, fresh: str
) -> tuple[str, bool, bool, str]:
    """(reconcile, reproduced, passed, detail) from recorded vs fresh verdicts.

    ``passed`` is the gate contribution: a regression or error fails; a changed or
    no-baseline verdict is surfaced but does not fail (see module docstring)."""
    rec_n = (recorded or "").strip().lower()
    fr_n = (fresh or "").strip().lower()

    if not rec_n or recorded_source == "none":
        return (
            "no-baseline",
            False,
            True,
            f"no recorded verdict to reproduce; fresh run is '{fresh or 'n/a'}'",
        )
    if fr_n == rec_n:
        return "reproduced", True, True, f"reproduces recorded '{recorded}'"
    if _is_passing(recorded) and not _is_passing(fresh):
        return (
            "regressed",
            False,
            False,
            f"REGRESSION: recorded '{recorded}' but fresh run is '{fresh or 'n/a'}'",
        )
    return (
        "changed",
        False,
        True,
        f"changed: recorded '{recorded}', fresh run is '{fresh or 'n/a'}'",
    )


def _resolve_slugs(
    ws_root: Path, slugs: list[str] | None, investigation: str | None
) -> list[str]:
    """Target studies: explicit ``slugs`` → an investigation's members → all."""
    if slugs:
        return list(slugs)
    if investigation:
        inv = _load_investigation_yaml(ws_root, investigation) or {}
        members = inv.get("studies")
        if isinstance(members, list):
            return [str(s) for s in members]
        return []
    return _study_slugs(ws_root)


def reproduce_workspace(
    ws_root: Path,
    *,
    slugs: list[str] | None = None,
    investigation: str | None = None,
    steps: int | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Reproduce every target study and roll the results into one report with a
    shields-style badge. ``strict`` fails the gate on any non-reproduction
    (changed / no-baseline), not just regressions and errors."""
    ws_root = Path(ws_root)
    targets = _resolve_slugs(ws_root, slugs, investigation)

    results = [reproduce_study(ws_root, slug, steps=steps).to_dict() for slug in targets]
    env = env_fingerprint.compute_env(ws_root=ws_root)
    date = datetime.now(timezone.utc).isoformat()

    reproduced = sum(1 for r in results if r["reproduced"])
    regressed = [r["slug"] for r in results if r["reconcile"] == "regressed"]
    errored = [r["slug"] for r in results if r["reconcile"] == "error"]
    changed = [r["slug"] for r in results if r["reconcile"] == "changed"]
    no_baseline = [r["slug"] for r in results if r["reconcile"] == "no-baseline"]
    # Env drift is a WARNING, not a gate input — it never affects `ok`.
    env_drifted = [r["slug"] for r in results if r.get("env_drift")]

    if strict:
        ok = all(r["reproduced"] for r in results)
    else:
        ok = not regressed and not errored

    summary = {
        "total": len(results),
        "reproduced": reproduced,
        "regressed": regressed,
        "errored": errored,
        "changed": changed,
        "no_baseline": no_baseline,
        "env_drifted": env_drifted,
        "ok": ok,
        "strict": strict,
    }
    report = {
        "workspace": ws_root.name,
        "date": date,
        "env": env,
        "summary": summary,
        "results": results,
        "badge": badge(summary),
    }
    return report


def badge(summary: dict[str, Any]) -> dict[str, Any]:
    """A shields.io endpoint-JSON badge ("reproduces: N/M today")."""
    total = summary.get("total") or 0
    reproduced = summary.get("reproduced") or 0
    if summary.get("errored") or summary.get("regressed"):
        color = "red"
    elif summary.get("changed") or summary.get("no_baseline"):
        color = "yellow"
    elif total and reproduced == total:
        color = "brightgreen"
    else:
        color = "lightgrey"
    message = f"{reproduced}/{total} today" if total else "no studies"
    return {
        "schemaVersion": 1,
        "label": "reproduces",
        "message": message,
        "color": color,
    }
