"""Native-analysis gallery for a study's Results tab.

A study's baseline run goes through the same run path as the Composite Explorer
(``run_runner.execute``), which renders the composite's declared
``ParquetAnalysisView`` visualizations (mass fractions, cell mass, replication,
ribosome usage, ...) into ``<run_dir>/viz.json``. The Composite Explorer shows
that ``viz.json`` in its Visualizations tab; the study Results tab uses a
different (SVG) chart path and so never surfaced it.

This module bridges the gap: it locates a study's most recent *completed* run and
returns that run's ``viz.json`` panels, so the study Results tab can embed the
same live figure gallery. No re-rendering — the run already produced the HTML.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from vivarium_workbench.lib.study_spec import read_runs_db_for_study

_RASTER_EXTS = (".png", ".gif", ".jpg", ".jpeg", ".webp")


def _is_error_panel(html: str) -> bool:
    """A ParquetAnalysisView 'missing prerequisite' / render-error stub, not a
    real figure — dropped so the gallery shows only rendered panels."""
    return (
        "Could not render" in html
        or "Run this composite" in html
        or "Failed to render" in html
        or "not generated yet" in html
    )


def _panel_html(value) -> str | None:
    """Normalize a viz.json panel value to an HTML string, or None to drop it.

    Canonical visualizations record a bare HTML string. Inline ``Visualization``
    *step* instances (the spatio-flux / spatial-snapshot pattern) are rendered by
    ``run_runner._render_viz`` via ``render_results``, which yields the step's
    output dict ``{'html': '<rendered>'}`` — so accept that shape too and pull
    the HTML out, otherwise a composite's embedded spatial-snapshot viz would be
    silently dropped here."""
    if isinstance(value, dict):
        value = value.get("html")
    if isinstance(value, str) and value.strip() and not _is_error_panel(value):
        return value
    return None


def _wrap_responsive(inner: str) -> str:
    """Put panel content in a tiny document that forces figures to fit the card.

    The gallery embeds each panel in a ``width:100%`` iframe. Raw SVG/image panels
    carry their intrinsic ``width`` and so overflow and clip. This scales them to
    the card width (shrink-only, aspect preserved) and zeroes the body margin."""
    return (
        '<!doctype html><meta charset="utf-8">'
        "<style>html,body{margin:0;padding:0}"
        "svg,img{max-width:100%;height:auto;display:block}</style>" + inner
    )


def _normalize_panel(html: str) -> str:
    """Make a viz.json panel render correctly in its iframe.

    Two real-world shapes need help (the rest — full HTML docs like Plotly — size
    themselves and pass through untouched):

    * A **bare data URI** (a raster figure recorded as just the ``data:image/...``
      string, no tag) renders as literal *text*. Wrap it in a scaled ``<img>``.
    * **Raw SVG / XML-SVG markup** carries an intrinsic ``width`` and overflows
      the card. Wrap it so CSS can shrink it to fit.
    """
    s = html.strip()
    low = s[:64].lstrip().lower()
    if s.startswith("data:image/"):
        return _wrap_responsive(f'<img src="{s}" alt="figure">')
    if low.startswith("<?xml") or low.startswith("<svg"):
        return _wrap_responsive(s)
    return html


def build_study_native_gallery(ws_root: Path, slug: str) -> dict:
    """``{run_id, panels: {name: html}}`` from the study's latest completed run.

    ``panels`` is ordered as ``viz.json`` recorded them (the declared
    visualization order) and excludes error/placeholder stubs. Returns
    ``{"run_id": None, "panels": {}}`` when the study has no completed run or the
    run left no ``viz.json`` (e.g. a legacy run predating the gallery wiring).
    """
    ws_root = Path(ws_root)
    runs = read_runs_db_for_study(ws_root, slug)
    completed = [r for r in runs if (r.get("status") == "completed") and r.get("run_id")]
    if not completed:
        return {"run_id": None, "panels": {}}
    # read_runs_db_for_study returns newest-first.
    run_id = completed[0]["run_id"]
    viz = ws_root / ".pbg" / "runs" / run_id / "viz.json"
    if not viz.is_file():
        return {"run_id": run_id, "panels": {}}
    try:
        data = json.loads(viz.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — a corrupt viz.json must not 500 the page
        return {"run_id": run_id, "panels": {}}
    # A vector (.svg) panel wins over a same-stem raster (.png/.gif/...): the run
    # records both, and the raster is a redundant, worse-scaling duplicate (often
    # a bare data-URI). Drop the raster so the gallery shows each figure once.
    svg_stems = {
        os.path.splitext(k)[0] for k in data if str(k).lower().endswith(".svg")
    }
    panels = {}
    for k, v in data.items():
        name = str(k)
        ext = os.path.splitext(name)[1].lower()
        if ext in _RASTER_EXTS and os.path.splitext(name)[0] in svg_stems:
            continue
        html = _panel_html(v)
        if html is not None:
            panels[k] = _normalize_panel(html)
    return {"run_id": run_id, "panels": panels}
