"""Read-only surfaces over discovery-engine outputs the UI previously ignored:
the per-cycle ``discovery_delta`` and the evidence-integrity ledger."""
from __future__ import annotations

from pathlib import Path


def _inputs(ws_root, slug: str):
    from discovery_engine import discover
    _, inv_spec, studies = discover.load_cycle_inputs(Path(ws_root), slug)
    try:
        runs_by = discover._load_runs_by_study(Path(ws_root), slug, studies)
    except Exception:
        runs_by = {}
    return inv_spec, studies, runs_by


def _ev_state(inv_spec, studies, runs_by):
    from discovery_engine.phases import evidence_integrity
    return evidence_integrity.reconcile_evidence_state(inv_spec, studies, runs_by)


def build_discovery_delta(ws_root, slug: str) -> dict:
    try:
        from discovery_engine.phases import evaluation
        inv_spec, studies, runs_by = _inputs(ws_root, slug)
    except Exception as e:
        return {"available": False, "error": f"{type(e).__name__}: {e}"}
    prev = ((inv_spec or {}).get("cycle_state") or {}).get("evaluation_snapshot")
    ev = _ev_state(inv_spec, studies, runs_by)
    d = evaluation.discovery_delta(inv_spec, studies, ev, prev)
    if not isinstance(prev, dict):
        d["unchanged"] = True
        d["first_cycle"] = True
    else:
        d["first_cycle"] = False
    d["available"] = True
    return d


def build_engine_activity(ws_root, slug: str, *, limit: int = 60) -> dict:
    """Read-only projection of the engine's own closed-loop HISTORY — the surfaces
    the Cycle tab did not show: the decision trail (``decision_log[]``, the audit of
    *why* each gated op ran) and the discovery pipeline (``discovery_ledger[]``,
    candidate → promoted → held). Complements the existing frontier/gate inspector
    (what's *next*) with what the engine *did* and what it *found*. Reads fields the
    engine already writes to ``investigation.yaml`` — no engine call, no new state."""
    try:
        from discovery_engine import discover
        _, inv_spec, _ = discover.load_cycle_inputs(Path(ws_root), slug)
    except Exception as e:  # noqa: BLE001 — a surface, never fatal to the tab
        return {"available": False, "error": f"{type(e).__name__}: {e}"}
    inv_spec = inv_spec or {}

    # --- decision trail (reverse-chronological, capped) ---
    raw = inv_spec.get("decision_log")
    log = [r for r in (raw if isinstance(raw, list) else []) if isinstance(r, dict)]
    decisions = [{
        "at": r.get("at"),
        "target": r.get("target"),
        "consequence": r.get("consequence"),
        "rationale": r.get("rationale"),
        "actor": r.get("actor"),
    } for r in reversed(log)][:limit]

    # --- discovery pipeline (candidate / promoted / held) ---
    rows = []
    try:
        from discovery_engine.discover.discovery_ledger import discovery_ledger_view
        rows = discovery_ledger_view(inv_spec) or []
    except Exception:  # noqa: BLE001 — fall back to the raw container
        raw_led = inv_spec.get("discovery_ledger")
        rows = [r for r in (raw_led if isinstance(raw_led, list) else []) if isinstance(r, dict)]
    discoveries = []
    for r in rows:
        disc = r.get("discovery") if isinstance(r.get("discovery"), dict) else {}
        discoveries.append({
            "id": r.get("id"),
            "phase": r.get("phase"),
            "label": disc.get("statement") or disc.get("finding") or r.get("discovery_id") or r.get("id"),
        })
    counts = {"candidate": 0, "promoted": 0, "held": 0}
    for d in discoveries:
        if d["phase"] in counts:
            counts[d["phase"]] += 1

    return {
        "available": True,
        "decisions": decisions,
        "decisions_total": len(log),
        "discoveries": discoveries,
        "discovery_counts": counts,
    }


def build_evidence_integrity(ws_root, slug: str) -> dict:
    try:
        inv_spec, studies, runs_by = _inputs(ws_root, slug)
        ev = _ev_state(inv_spec, studies, runs_by)
    except Exception as e:
        return {"available": False, "error": f"{type(e).__name__}: {e}"}
    ledger = [{
        "study": r.get("study"), "finding": r.get("finding"), "measure": r.get("measure"),
        "observed": r.get("observed"), "status": r.get("status"), "reason": r.get("reason"),
        "run_ids": r.get("run_ids") or [],
    } for r in (ev.get("ledger") or [])]
    return {"available": True, "ledger": ledger,
            "summary": ev.get("summary") or {}, "by_study": ev.get("by_study") or {}}
