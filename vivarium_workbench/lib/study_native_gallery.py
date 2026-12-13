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
import urllib.parse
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


def _wrap_responsive(img_src: str) -> str:
    """Put a figure IMAGE in a tiny document that scales it to the card.

    The gallery embeds each panel in a ``width:100%`` iframe. The image is always
    an ``<img>`` (never inline SVG — see ``_normalize_panel``), so ``max-width``
    shrinks it to the card width, aspect preserved, body margin zeroed."""
    return (
        '<!doctype html><meta charset="utf-8">'
        "<style>html,body{margin:0;padding:0}"
        "img{max-width:100%;height:auto;display:block}</style>"
        f'<img src="{img_src}" alt="figure">'
    )


def _normalize_panel(html: str) -> str:
    """Make a viz.json panel render correctly in its iframe.

    Two real-world shapes need help (the rest — full HTML docs like Plotly — size
    themselves and pass through untouched); BOTH are rendered as a scaled
    ``<img>``:

    * A **bare data URI** (a raster figure recorded as just the ``data:image/...``
      string, no tag) renders as literal *text* — wrap it in an ``<img>``.
    * **Raw SVG / XML-SVG markup** carries an intrinsic ``width`` and overflows.
      It is *not* inlined: a loom SVG embeds its nodes as ``<foreignObject>`` HTML,
      which the browser lays out at intrinsic size (ignoring the viewBox→viewport
      scale), so an inline ``<svg max-width:100%>`` shrinks the frame but the
      foreignObject content still paints past it and is clipped on the right.
      Rendered as ``<img src="data:image/svg+xml,...">`` the browser rasterizes the
      whole document (foreignObject included) and scales it with plain
      ``max-width`` — correct in every engine. (Mirrors ``study-detail.js``
      ``_svgImg`` for declared figures.)
    """
    s = html.strip()
    low = s[:64].lstrip().lower()
    if s.startswith("data:image/"):
        return _wrap_responsive(s)
    if low.startswith("<?xml") or low.startswith("<svg"):
        return _wrap_responsive("data:image/svg+xml," + urllib.parse.quote(s, safe=""))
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
    # The run records a figure as BOTH a vector (.svg) and a raster (.png/...).
    # Pick ONE per figure so the gallery shows it once, choosing the copy that
    # SCALES correctly to the card/window:
    #   * A pure-vector .svg scales cleanly, so it wins over its raster duplicate.
    #   * A bigraph-loom .svg embeds its node cards as <foreignObject> HTML, which
    #     WebKit RE-LAYS-OUT when the SVG is scaled (labels truncate, the figure
    #     clips) — a bitmap scales uniformly, so here the RASTER wins instead.
    # Classify each stem's .svg, then drop the loser.
    svg_foreign: set = set()   # stems whose .svg uses <foreignObject>
    svg_vector: set = set()    # stems whose .svg is pure vector
    for k, v in data.items():
        if not str(k).lower().endswith(".svg"):
            continue
        stem = os.path.splitext(str(k))[0]
        body = _panel_html(v) or ""
        if "foreignobject" in body.lower():
            svg_foreign.add(stem)
        else:
            svg_vector.add(stem)
    raster_stems = {
        os.path.splitext(str(k))[0]
        for k in data
        if os.path.splitext(str(k))[1].lower() in _RASTER_EXTS
    }
    panels = {}
    for k, v in data.items():
        name = str(k)
        stem, dot_ext = os.path.splitext(name)
        ext = dot_ext.lower()
        # foreignObject .svg with a raster sibling → the raster scales better.
        if ext == ".svg" and stem in svg_foreign and stem in raster_stems:
            continue
        # raster with a pure-vector .svg sibling → the vector wins.
        if ext in _RASTER_EXTS and stem in svg_vector:
            continue
        html = _panel_html(v)
        if html is not None:
            panels[k] = _normalize_panel(html)
    return {"run_id": run_id, "panels": panels}
