"""``vwb mcp`` spatial-frame tools — ``fetch_frames`` / ``render_movie`` and the
``simulation_status`` frame-progress fields (lib/spatial_frames.py).

Spatial simulators (Cellular Potts, COMETS, spatio-flux fields) are mostly
visual; the connector returned numbers only. These tools read the 2-D field
frames already persisted in the run store (the loom's per-tick SQLite history)
and turn them into a .npz / flipbook / GIF a chat caller can see — field-test
rec #5. The tool bodies are plain functions, so we test them directly against a
synthetic history DB written in the loom's ``SQLiteEmitter`` shape, no live run.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from vivarium_workbench.lib import composite_runs as cr
from vivarium_workbench.lib import mcp_server, smoke, spatial_frames


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return smoke.scaffold_workspace(tmp_path, name="spatial-ws")


def _write_spatial_run(ws: Path, run_id: str = "run-spatial", n_steps: int = 8) -> str:
    """Write a synthetic spatial run to ``.pbg/composite-runs.db``: a 2-D field
    (``fields.glucose``/``fields.acetate``) per tick, plus scalar + bulk leaves
    that must NOT be mistaken for fields."""
    db = spatial_frames._db_file(ws)
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = cr.connect(db)
    cr.ensure_history_table(conn)
    for step in range(n_steps):
        grid = np.zeros((10, 12), dtype=float)
        grid[4:6, 5:7] = float(step)  # a moving blob so frames differ
        state = {
            "fields": {
                "glucose": grid.tolist(),
                "acetate": (grid * 0.5).tolist(),
            },
            "global_time": float(step),
            "mass": 1.0 + step,                   # scalar leaf — ignored
            "bulk": [["GLC", 10.0], ["AC", 2.0]],  # name/value pairs — ignored
        }
        conn.execute(
            "INSERT INTO history (simulation_id, step, global_time, state) VALUES (?,?,?,?)",
            (run_id, step, float(step), json.dumps(state)),
        )
    conn.commit()
    conn.close()
    return run_id


def test_fetch_frames_rejects_missing_id(ws: Path):
    assert "error" in mcp_server.tool_fetch_frames(ws, "")


def test_render_movie_rejects_missing_id(ws: Path):
    assert "error" in mcp_server.tool_render_movie(ws, "")


def test_fetch_frames_unknown_run_is_a_clean_note(ws: Path):
    out = mcp_server.tool_fetch_frames(ws, "does-not-exist")
    assert out["fields"] == []
    assert "note" in out  # honest, not a raise or fabricated frames


def test_new_tools_are_registered(ws: Path):
    assert {"fetch_frames", "render_movie"} <= set(mcp_server.TOOLS)
    assert mcp_server.tool_names() == list(mcp_server.TOOLS)


def test_extract_groups_fields_and_skips_scalar_and_bulk(ws: Path):
    rid = _write_spatial_run(ws)
    ext = spatial_frames.extract_field_frames(ws, rid, max_frames=5)
    assert set(ext["fields"]) == {"fields.glucose", "fields.acetate"}
    g = ext["fields"]["fields.glucose"]
    assert g["shape"] == [10, 12]
    assert len(g["grids"]) == 5                       # decimated to <= max_frames + endpoints
    assert g["steps"][0] == 0 and g["steps"][-1] == 7  # first + last always kept
    assert all(isinstance(x, np.ndarray) and x.shape == (10, 12) for x in g["grids"])


def test_fetch_frames_writes_npz_and_inlines_small_lattice(ws: Path):
    rid = _write_spatial_run(ws)
    out = mcp_server.tool_fetch_frames(ws, rid, field="glucose", max_frames=4)
    assert [f["path"] for f in out["fields"]] == ["fields.glucose"]
    row = out["fields"][0]
    assert row["shape"] == [10, 12]
    # a small lattice (<= INLINE_CELL_BUDGET) is inlined as nested lists, not a blob
    assert "grids" in row and len(row["grids"]) == row["n_frames"]
    art = Path(out["artifact_path"])
    assert art.is_file() and art.suffix == ".npz"
    with np.load(art) as z:
        assert "glucose" in z and z["glucose"].ndim == 3  # (n_frames, ny, nx)


def test_fetch_frames_field_selector_matches_leaf(ws: Path):
    rid = _write_spatial_run(ws)
    out = mcp_server.tool_fetch_frames(ws, rid, field="acetate")
    assert [f["path"] for f in out["fields"]] == ["fields.acetate"]


def test_fetch_frames_large_lattice_is_artifact_only(ws: Path):
    """A lattice over the inline budget is returned by artifact path, never as a
    giant blob in the MCP result."""
    rid = "run-big"
    db = spatial_frames._db_file(ws)
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = cr.connect(db)
    cr.ensure_history_table(conn)
    big = np.ones((80, 80), dtype=float)  # 6400 cells > INLINE_CELL_BUDGET
    for step in range(3):
        conn.execute(
            "INSERT INTO history (simulation_id, step, global_time, state) VALUES (?,?,?,?)",
            (rid, step, float(step), json.dumps({"field": (big * step).tolist()})),
        )
    conn.commit()
    conn.close()
    out = mcp_server.tool_fetch_frames(ws, rid)
    row = out["fields"][0]
    assert "grids" not in row and "note" in row
    assert Path(out["artifact_path"]).is_file()


def test_render_movie_flipbook_is_self_contained_html(ws: Path):
    rid = _write_spatial_run(ws)
    out = mcp_server.tool_render_movie(ws, rid, field="glucose", fmt="flipbook")
    assert len(out["artifacts"]) == 1
    art = out["artifacts"][0]
    assert art["format"] == "flipbook"
    p = Path(art["artifact_path"])
    assert p.is_file() and p.suffix == ".html"
    html = p.read_text(encoding="utf-8")
    assert "<canvas" in html and "data:" not in html.split("<script>")[0]
    assert "<!DOCTYPE html>" in html  # opens straight in a browser


def test_render_movie_gif_or_graceful_fallback(ws: Path):
    rid = _write_spatial_run(ws)
    out = mcp_server.tool_render_movie(ws, rid, field="glucose", fmt="gif")
    art = out["artifacts"][0]
    p = Path(art["artifact_path"])
    assert p.is_file()
    if art["format"] == "gif":
        assert p.suffix == ".gif"           # [viz] extra present
    else:
        assert art["format"] == "flipbook"  # extra absent → documented fallback
        assert "viz" in out.get("note", "").lower()


def test_simulation_status_carries_frame_progress(ws: Path):
    rid = _write_spatial_run(ws)
    prog = spatial_frames.frame_progress(ws, rid)
    assert prog["history_rows"] == 8
    assert prog["latest_step"] == 7
    assert prog["has_spatial"] is True
    assert set(prog["spatial_fields"]) == {"fields.glucose", "fields.acetate"}


def _write_study_spatial_run(
    ws: Path, slug: str = "colony", run_id: str = "study-run-spatial", n_steps: int = 6
) -> str:
    """Write a synthetic spatial run to a STUDY's own ``studies/<slug>/runs.db`` —
    where study runs live, not the workspace composite store (``.pbg/composite-runs.db``)."""
    db = ws / "studies" / slug / "runs.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = cr.connect(db)
    cr.ensure_history_table(conn)
    for step in range(n_steps):
        grid = np.zeros((8, 8), dtype=float)
        grid[3:5, 3:5] = float(step)
        state = {"fields": {"biomass": grid.tolist()}}
        conn.execute(
            "INSERT INTO history (simulation_id, step, global_time, state) VALUES (?,?,?,?)",
            (run_id, step, float(step), json.dumps(state)),
        )
    conn.commit()
    conn.close()
    return run_id


def test_fetch_frames_finds_a_study_run_in_its_own_runs_db(ws: Path):
    """A study run's per-tick history lives in ``studies/<slug>/runs.db``, not the
    workspace composite store; fetch_frames must find it there instead of reporting a
    dead-end "no per-tick history" (friction note #2)."""
    rid = _write_study_spatial_run(ws)
    out = mcp_server.tool_fetch_frames(ws, rid, field="biomass")
    assert [f["path"] for f in out["fields"]] == ["fields.biomass"], out.get("note")
    # the resolver points at the owning study's db, not the composite store
    db = spatial_frames._resolve_run_db(ws, rid)
    assert db is not None and db.name == "runs.db" and db.parent.name == "colony"


def test_frame_progress_finds_a_study_run(ws: Path):
    rid = _write_study_spatial_run(ws)
    prog = spatial_frames.frame_progress(ws, rid)
    assert prog["history_rows"] == 6
    assert prog["has_spatial"] is True
    assert set(prog["spatial_fields"]) == {"fields.biomass"}


def test_composite_store_still_wins_and_unknown_run_is_a_clean_note(ws: Path):
    """The workspace composite store is still checked first, and a run in no DB is a
    clean note (not a crash) even with study DBs present."""
    comp_rid = _write_spatial_run(ws)
    _write_study_spatial_run(ws)
    assert spatial_frames._resolve_run_db(ws, comp_rid).name == "composite-runs.db"
    assert spatial_frames._resolve_run_db(ws, "nowhere-run") is None
    out = mcp_server.tool_fetch_frames(ws, "nowhere-run")
    assert out["fields"] == [] and "note" in out
