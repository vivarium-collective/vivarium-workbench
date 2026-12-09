"""Build a provenance digest of a workspace's recent activity ("session report").

A session report is grounded in data that already exists — it adds no new
session tracking. For each study it walks the durable run metadata
(``studies/<slug>/runs.db``, read through :mod:`cli_runs`) and the study's own
``study.yaml`` ``runs:`` list (which carries the grader's
``computed_outcomes``/``outcomes``), and emits, per run: run id, timestamp,
composite, variant, effective params, status, and — when present — the graded
verdict and per-test results.

The two sources are complementary and both reused rather than hand-rolled:

* ``runs.db`` (via :func:`cli_runs.list_study_runs` → ``composite_runs.query_all_runs``)
  is the authoritative, durable record of a run — it carries the ``spec_id``
  (composite), the recorded ``label`` (variant), the effective ``params``, the
  ``started_at``/``completed_at`` timestamps, and the ``status``.
* ``study.yaml`` ``runs:`` (reconciled from runs.db by
  ``discovery_engine.study.outcomes.record_runs``/``sync``) is where the graded
  outcomes live. Per-run grades are read through the engine's single source,
  ``discovery_engine.study.outcomes.graded_outcomes_for_run`` (computed-first:
  ``computed_outcomes`` wins, falling back to authored ``outcomes``), matched to
  a runs.db row by run id (``study.yaml`` ``name`` == runs.db ``run_id``).

Everything is best-effort per study: a malformed study.yaml, a missing runs.db,
or an unreadable grade never crashes the whole report — that study just
contributes whatever could be read.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from vivarium_workbench.lib import cli_runs
from vivarium_workbench.lib.workspace_paths import WorkspacePaths
from vivarium_workbench.lib.yaml_io import load_yaml

# Status tokens that count as a finished run (mirrors
# ``discovery_engine.study.outcomes._COMPLETE_STATES``).
_RESULT_TOKENS = ("PASS", "FAIL", "SKIP", "PARTIAL")

_RELATIVE_SINCE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([smhdw])\s*$", re.IGNORECASE)
_SINCE_UNIT_SECONDS = {
    "s": 1.0,
    "m": 60.0,
    "h": 3600.0,
    "d": 86400.0,
    "w": 604800.0,
}


def _now_epoch() -> float:
    return datetime.now(timezone.utc).timestamp()


def parse_since(since: Optional[str], *, now: Optional[float] = None) -> Optional[float]:
    """Resolve a ``--since`` value to an epoch cutoff (seconds), or ``None``.

    Accepts a relative span (``"7d"``, ``"24h"``, ``"30m"``, ``"90s"``, ``"2w"``)
    or an absolute ISO timestamp/date (``"2026-12-01"``,
    ``"2026-12-01T10:00:00"``, trailing ``Z`` allowed). Defensive: anything that
    cannot be parsed returns ``None`` (no filtering) rather than raising.
    """
    if since is None:
        return None
    text = str(since).strip()
    if not text:
        return None
    m = _RELATIVE_SINCE.match(text)
    if m:
        amount = float(m.group(1))
        unit = m.group(2).lower()
        base = now if now is not None else _now_epoch()
        return base - amount * _SINCE_UNIT_SECONDS[unit]
    return _iso_to_epoch(text)


def _iso_to_epoch(text: str) -> Optional[float]:
    """Best-effort ISO-8601 (date or datetime) -> epoch seconds, or ``None``."""
    raw = text.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        try:
            dt = datetime.strptime(text.strip(), "%Y-%m-%d")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _run_epoch(value: Any) -> Optional[float]:
    """Coerce a timestamp field (epoch float/int or ISO string) to epoch seconds."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return _iso_to_epoch(s)
    return None


def _epoch_to_iso(epoch: Optional[float]) -> Optional[str]:
    if epoch is None:
        return None
    try:
        return datetime.fromtimestamp(epoch, timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _tests_from_graded(graded: dict) -> list[dict]:
    """Flatten the engine's graded-outcomes map to ``[{name, result}]``.

    ``graded_outcomes_for_run`` returns ``{test_name: {result, ...}}`` or a bare
    result string; a bare numeric/other value is a raw observable (not a test) —
    skip it, matching ``study_spec``'s rollup logic.
    """
    tests: list[dict] = []
    for name, outcome in (graded or {}).items():
        if str(name).startswith("_"):
            continue
        if isinstance(outcome, dict):
            result = outcome.get("result")
        elif isinstance(outcome, str):
            result = outcome
        else:
            continue
        tests.append({"name": str(name), "result": result})
    return tests


def _verdict_from_tests(tests: list[dict]) -> Optional[str]:
    """Roll graded per-test results up into one coarse verdict token, or ``None``.

    ``fail`` if any test FAILed; else ``partial`` if any PARTIAL; else ``pass``
    if at least one PASS and the rest are PASS/SKIP; else ``pending`` (tests
    exist but none is conclusively graded).
    """
    results = [str(t.get("result")).upper() for t in tests if t.get("result")]
    if not results:
        return None
    if "FAIL" in results:
        return "fail"
    if "PARTIAL" in results:
        return "partial"
    graded = [r for r in results if r in _RESULT_TOKENS]
    if graded and all(r in ("PASS", "SKIP") for r in graded) and "PASS" in graded:
        return "pass"
    return "pending"


def _baseline_composite(spec: dict) -> Optional[str]:
    """The study's baseline composite id, used as the per-run composite fallback
    when a runs.db row is absent (an authored-only run)."""
    baseline = spec.get("baseline")
    if isinstance(baseline, list):
        for entry in baseline:
            if isinstance(entry, dict) and entry.get("composite"):
                return str(entry["composite"])
    elif isinstance(baseline, dict) and baseline.get("composite"):
        return str(baseline["composite"])
    comp = spec.get("composite")
    return str(comp) if comp else None


def _variant_of(label: Any) -> Optional[str]:
    """A recorded ``label`` is a variant unless it is empty or "baseline"."""
    if not label:
        return None
    s = str(label).strip()
    if not s or s.lower() == "baseline":
        return None
    return s


def _study_runs(ws_root: Path, slug: str, spec: dict) -> list[dict]:
    """The merged per-run records for one study (newest first, pre-filter).

    Union of runs.db rows (authoritative provenance) and study.yaml ``runs:``
    entries (graded outcomes), keyed by run id.
    """
    try:
        from discovery_engine.study.outcomes import graded_outcomes_for_run as _graded_run
    except Exception:  # noqa: BLE001 — grading is optional; report stays well-formed without it
        _graded_run = None  # type: ignore[assignment]

    # study.yaml runs[], keyed by run id (`name`, else `run_id`).
    spec_runs: dict[str, dict] = {}
    for r in spec.get("runs") or []:
        if not isinstance(r, dict):
            continue
        rid = str(r.get("name") or r.get("run_id") or "").strip()
        if rid:
            spec_runs[rid] = r

    # runs.db rows, keyed by run_id.
    db_runs: dict[str, dict] = {}
    try:
        for row in cli_runs.list_study_runs(ws_root, slug):
            rid = str(row.get("run_id") or "").strip()
            if rid:
                db_runs[rid] = row
    except Exception:  # noqa: BLE001 — a missing/locked runs.db must not crash the study
        db_runs = {}

    baseline_comp = _baseline_composite(spec)
    out: list[dict] = []
    for rid in list(db_runs) + [k for k in spec_runs if k not in db_runs]:
        db = db_runs.get(rid) or {}
        sy = spec_runs.get(rid) or {}

        epoch = _run_epoch(db.get("completed_at")) or _run_epoch(db.get("started_at"))
        if epoch is None:
            epoch = _run_epoch(sy.get("timestamp"))

        composite = db.get("spec_id") or sy.get("composite") or baseline_comp
        variant = _variant_of(db.get("label")) or sy.get("variant")
        params = db.get("params") or sy.get("params") or {}
        status = db.get("status") or sy.get("status")

        graded = _graded_run(sy) if (_graded_run and sy) else {}
        tests = _tests_from_graded(graded) if isinstance(graded, dict) else []

        out.append({
            "run_id": rid,
            "_epoch": epoch,
            "timestamp": _epoch_to_iso(epoch),
            "composite": composite,
            "variant": variant,
            "params": params if isinstance(params, dict) else {},
            "status": status,
            "verdict": _verdict_from_tests(tests),
            "tests": tests,
        })

    out.sort(key=lambda r: (r["_epoch"] is None, -(r["_epoch"] or 0.0)))
    return out


def _published_pages(study_dir: Path) -> list[str]:
    """Best-effort: names of any published-report artifacts beside the study.

    Cheap detection only — a ``publish.yaml`` and/or rendered report-card HTML
    under ``viz/``. Absence is normal and never an error.
    """
    pages: list[str] = []
    try:
        if (study_dir / "publish.yaml").is_file():
            pages.append("publish.yaml")
        viz = study_dir / "viz"
        if viz.is_dir():
            for p in sorted(viz.glob("report_card/*.html")):
                pages.append(f"viz/report_card/{p.name}")
    except OSError:
        pass
    return pages


def _workspace_name(ws_root: Path) -> str:
    try:
        data = load_yaml(ws_root / "workspace.yaml")
        if isinstance(data, dict) and data.get("name"):
            return str(data["name"])
    except Exception:  # noqa: BLE001
        pass
    return ws_root.name


def build_session_report(
    ws_root: "str | Path",
    *,
    since: Optional[str] = None,
    limit: Optional[int] = None,
) -> dict:
    """A provenance digest of recent activity across a workspace's studies.

    ``since`` filters runs by timestamp (an ISO date/datetime or a relative span
    like ``"7d"``; unparseable values are ignored). ``limit`` caps the number of
    runs reported per study (newest first). Best-effort per study: a malformed
    study never crashes the whole report.

    Returns::

        {
          "workspace": str,
          "generated_at": ISO-8601 str,
          "studies": [
            {"slug", "title", "runs": [
               {"run_id", "timestamp", "composite", "variant", "params",
                "status", "verdict", "tests": [{"name", "result"}, ...],
                "published_pages": [...]},
               ...
            ]},
            ...
          ],
          "totals": {"studies": int, "runs": int, "by_status": {status: count}},
        }
    """
    ws_root = Path(ws_root).resolve()
    cutoff = parse_since(since)
    cap = int(limit) if limit is not None else None

    studies_out: list[dict] = []
    by_status: dict[str, int] = {}
    total_runs = 0

    try:
        wp = WorkspacePaths.load(ws_root)
        study_dirs = list(wp.iter_study_dirs())
    except Exception:  # noqa: BLE001 — a broken workspace still yields a well-formed empty report
        study_dirs = []

    for sd in study_dirs:
        slug = sd.name
        try:
            spec = load_yaml(sd / "study.yaml")
            if not isinstance(spec, dict):
                spec = {}
            title = str(spec.get("title") or spec.get("name") or slug)

            runs = _study_runs(ws_root, slug, spec)
            if cutoff is not None:
                runs = [r for r in runs if r["_epoch"] is not None and r["_epoch"] >= cutoff]
            if cap is not None:
                runs = runs[:cap]

            published = _published_pages(sd)
            for r in runs:
                r.pop("_epoch", None)
                if published:
                    r["published_pages"] = published
                else:
                    r["published_pages"] = []
                status = r.get("status") or "unknown"
                by_status[status] = by_status.get(status, 0) + 1
                total_runs += 1

            studies_out.append({"slug": slug, "title": title, "runs": runs})
        except Exception as exc:  # noqa: BLE001 — one bad study must not sink the report
            studies_out.append({
                "slug": slug,
                "title": slug,
                "runs": [],
                "error": f"{type(exc).__name__}: {exc}",
            })

    return {
        "workspace": _workspace_name(ws_root),
        "generated_at": _epoch_to_iso(_now_epoch()),
        "studies": studies_out,
        "totals": {
            "studies": len(studies_out),
            "runs": total_runs,
            "by_status": by_status,
        },
    }


def _fmt_params(params: dict) -> str:
    if not params:
        return "—"
    parts = [f"{k}={v}" for k, v in params.items()]
    text = ", ".join(parts)
    return text if len(text) <= 60 else text[:57] + "…"


def _fmt_tests(tests: list[dict]) -> str:
    if not tests:
        return "—"
    counts: dict[str, int] = {}
    for t in tests:
        res = str(t.get("result") or "?")
        counts[res] = counts.get(res, 0) + 1
    return ", ".join(f"{n} {res}" for res, n in sorted(counts.items()))


def render_markdown(report: dict) -> str:
    """Render a session report dict as a readable Markdown digest."""
    lines: list[str] = []
    ws = report.get("workspace", "?")
    lines.append(f"# Session report — {ws}")
    lines.append("")
    lines.append(f"_Generated: {report.get('generated_at', '?')}_")
    lines.append("")

    totals = report.get("totals") or {}
    by_status = totals.get("by_status") or {}
    status_str = ", ".join(f"{k}: {v}" for k, v in sorted(by_status.items())) or "none"
    lines.append(
        f"**{totals.get('studies', 0)} studies · {totals.get('runs', 0)} runs** "
        f"({status_str})"
    )
    lines.append("")

    studies = report.get("studies") or []
    if not studies:
        lines.append("_No studies found in this workspace._")
        lines.append("")
        return "\n".join(lines)

    for study in studies:
        slug = study.get("slug", "?")
        title = study.get("title", slug)
        heading = f"## {slug}" + (f" — {title}" if title and title != slug else "")
        lines.append(heading)
        if study.get("error"):
            lines.append(f"> could not read study: {study['error']}")
            lines.append("")
            continue
        runs = study.get("runs") or []
        if not runs:
            lines.append("_No runs recorded._")
            lines.append("")
            continue
        lines.append("")
        lines.append("| run | timestamp | composite | variant | status | verdict | tests |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for r in runs:
            lines.append(
                "| {run} | {ts} | {comp} | {var} | {status} | {verdict} | {tests} |".format(
                    run=r.get("run_id", "?"),
                    ts=r.get("timestamp") or "—",
                    comp=r.get("composite") or "—",
                    var=r.get("variant") or "—",
                    status=r.get("status") or "—",
                    verdict=r.get("verdict") or "—",
                    tests=_fmt_tests(r.get("tests") or []),
                )
            )
        pages = {p for r in runs for p in (r.get("published_pages") or [])}
        if pages:
            lines.append("")
            lines.append("Published: " + ", ".join(sorted(pages)))
        lines.append("")

    return "\n".join(lines)
