"""The native gallery makes figures fit the card and drops raster duplicates.

Two real viz.json shapes used to render badly in the Visualizations tab:

* a figure recorded as a **bare ``data:image/...`` URI** showed the URI as text;
* **raw SVG** markup carried its intrinsic ``width`` and overflowed/clipped;

and the run records BOTH ``<name>.svg`` and ``<name>.png`` for one figure, so the
gallery showed each figure twice (the raster being the broken one). This pins the
fix: the vector wins over a same-stem raster, and every raw SVG / bare image panel
is wrapped so CSS can shrink it to the card width.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from vivarium_workbench.lib.study_native_gallery import (
    _normalize_panel,
    build_study_native_gallery,
)


def _study_with_viz_json(tmp_path: Path, panels: dict) -> tuple[Path, str]:
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "workspace.yaml").write_text("name: ws\n", encoding="utf-8")
    study_dir = ws / "studies" / "demo"
    study_dir.mkdir(parents=True)
    conn = sqlite3.connect(study_dir / "runs.db")
    conn.execute(
        "CREATE TABLE runs_meta (run_id TEXT PRIMARY KEY, spec_id TEXT, label TEXT, "
        "params_json TEXT, started_at REAL, completed_at REAL, n_steps INTEGER, "
        "status TEXT, sim_name TEXT)")
    conn.execute(
        "INSERT INTO runs_meta VALUES (?,?,?,?,?,?,?,?,?)",
        ("r1", "demo", "", "{}", time.time() - 10, time.time() - 1, 10, "completed", "demo"))
    conn.commit()
    conn.close()
    run_dir = ws / ".pbg" / "runs" / "r1"
    run_dir.mkdir(parents=True)
    (run_dir / "viz.json").write_text(json.dumps(panels), encoding="utf-8")
    return ws, "demo"


def test_bare_data_uri_is_wrapped_as_scaled_image() -> None:
    uri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="
    out = _normalize_panel(uri)
    assert f'<img src="{uri}"' in out
    assert "max-width:100%" in out  # scaled, not shown as text


def test_raw_svg_is_wrapped_to_fit() -> None:
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="857" height="1486" viewBox="0 0 857 1486"></svg>'
    out = _normalize_panel(svg)
    assert out.lstrip().lower().startswith("<!doctype")
    assert "max-width:100%" in out and svg in out


def test_xml_declared_svg_is_wrapped() -> None:
    doc = '<?xml version="1.0"?>\n<svg width="500"></svg>'
    out = _normalize_panel(doc)
    assert out.lstrip().lower().startswith("<!doctype") and "max-width:100%" in out


def test_full_html_panel_passes_through_untouched() -> None:
    plotly = "<!doctype html><html><body><div class='plotly'>...</div></body></html>"
    assert _normalize_panel(plotly) == plotly  # self-sizing doc left alone


def test_svg_wins_over_same_stem_raster(tmp_path: Path) -> None:
    ws, name = _study_with_viz_json(tmp_path, {
        "fig01a.svg": '<svg width="857" viewBox="0 0 857 1"></svg>',
        "fig01a.png": "data:image/png;base64,AAAA",
        "fig01b.png": "data:image/png;base64,BBBB",  # no sibling svg — kept
    })
    panels = build_study_native_gallery(ws, name)["panels"]
    assert "fig01a.svg" in panels
    assert "fig01a.png" not in panels          # raster duplicate dropped
    assert "fig01b.png" in panels              # standalone raster kept
    # ...and the kept raster is rendered as an image, not raw text.
    assert '<img src="data:image/png;base64,BBBB"' in panels["fig01b.png"]
    # the surviving svg is wrapped so it fits the card.
    assert "max-width:100%" in panels["fig01a.svg"]
