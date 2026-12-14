"""Spatial field-frame extraction + animation for the viva-local MCP connector.

Spatial simulators (Cellular Potts, COMETS, spatio-flux reaction–diffusion
fields) are mostly *visual*: their payload is a time series of 2-D lattices, not
scalar traces. The local connector's ``fetch_results`` returns only scalar
leaves, so a chat caller can't *see* a spatial run. This module closes that gap
(field-test recommendation #5) by reading the 2-D field frames that are already
persisted in a run's store and turning them into something a caller can hold: a
compact ``.npz`` artifact, a self-contained HTML flipbook, or (with the optional
``[viz]`` extra) an animated GIF.

Where the frames come from
--------------------------
A local composite run's durable artifact is ``.pbg/composite-runs.db``: the
loom's ``SQLiteEmitter`` writes **one full-state history row per tick** (see
``composite_runs.query_run`` / ``count_run_history_rows``). A spatial process
stores its lattice as a 2-D array store (e.g. spatio-flux's
``fields.<species>`` with ``_type: positive_array``, ``_shape: (ny, nx)``);
serialized into the history ``state`` JSON it is a nested list of lists. We walk
each step's state for numeric leaves that coerce to a 2-D array and group them by
their dotted store path — *reusing the run store*, not re-running the sim or
adding a capture process. This is the same per-site-lattice-per-tick shape
viva-cpm's ``_capture_spatial`` bakes and spatio-flux's ``FieldAnimationGif``
renders; here it is read back out of the SQLite store instead.

Simulators without SQLite history (a zarr/parquet run) expose no per-tick field
state here yet — ``count_run_history_rows`` returns 0 and the tools report that
honestly rather than fabricate frames.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

#: Default cap on frames returned / rendered in one call. A longer run is
#: stride-decimated to this many evenly-spaced frames (first + last kept), the
#: same bound philosophy as ``composite_runs.DEFAULT_MAX_TRAJECTORY_ROWS`` — an
#: MCP result is a picture to glance at, not a bulk export.
MAX_FRAMES_DEFAULT = 24

#: Inline a field's grids as nested lists in the tool result only when each frame
#: is at most this many cells; larger lattices are returned by artifact path only
#: (never a giant blob in the MCP payload).
INLINE_CELL_BUDGET = 48 * 48

#: Directories not worth walking when scanning a workspace for study ``runs.db`` files.
_PRUNE_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".pbg",
               ".mypy_cache", ".pytest_cache"}


def _db_file(ws_root: "Path | str") -> Path:
    from vivarium_workbench.lib.workspace_paths import WorkspacePaths

    return WorkspacePaths.load(Path(ws_root)).pbg / "composite-runs.db"


def _study_run_dbs(ws_root: "Path | str") -> "list[Path]":
    """Every study's ``runs.db`` in the workspace — flat ``studies/<slug>/`` or
    nested ``investigations/<inv>/studies/<slug>/`` — found by walking the tree with
    heavy/irrelevant dirs pruned. The workspace composite store
    (``.pbg/composite-runs.db``) is NOT included here; ``_resolve_run_db`` checks it
    first and ``.pbg`` is pruned from this walk."""
    import os

    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ws_root):
        dirnames[:] = [d for d in dirnames if d not in _PRUNE_DIRS]
        if "runs.db" in filenames:
            out.append(Path(dirpath) / "runs.db")
    return sorted(out)


def _resolve_run_db(ws_root: "Path | str", run_id: str) -> "Path | None":
    """The run-history DB that actually holds ``run_id``: the workspace composite
    store (``.pbg/composite-runs.db``) for a composite run, else the owning study's
    ``studies/<slug>/runs.db`` for a study run.

    A study run's per-tick history lives in its study DB, not the workspace store, so
    a movie tool that only looked in the latter reported "no per-tick history" for a
    run whose history plainly exists. Matching is by EXACT ``run_id`` (globally
    unique — composite id + timestamp + hash), so scanning study DBs cannot draw a
    false match the way config-fuzzy matching could. Returns ``None`` when no DB on
    disk holds the run."""
    from vivarium_workbench.lib import composite_runs as cr

    for db in [_db_file(ws_root), *_study_run_dbs(ws_root)]:
        if not db.is_file():
            continue
        try:
            conn = cr.connect(db)
            try:
                if cr.count_run_history_rows(conn, run_id=run_id) > 0:
                    return db
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 — a locked/corrupt DB must not block the rest
            continue
    return None


def _frames_dir(ws_root: "Path | str", run_id: str) -> Path:
    """``.pbg/frames/<run_id>/`` — where frame artifacts for a run land."""
    from vivarium_workbench.lib.path_safety import plain_name
    from vivarium_workbench.lib.workspace_paths import WorkspacePaths

    rid = plain_name(run_id, what="run_id")
    return WorkspacePaths.load(Path(ws_root)).pbg / "frames" / rid


def _as_grid(v: Any) -> "np.ndarray | None":
    """Coerce ``v`` to a finite 2-D float grid, or return None if it is not a
    numeric 2-D lattice (scalars, 1-D vectors, list-of-[name, number] bulk pairs,
    ragged/object data all return None)."""
    if v is None or isinstance(v, (str, bytes, bool, int, float)):
        return None
    try:
        arr = np.asarray(v, dtype=float)
    except (ValueError, TypeError):
        return None  # ragged, object, or non-numeric (e.g. bulk [name, value] pairs)
    if arr.ndim < 2:
        return None
    arr = np.squeeze(arr)
    if arr.ndim == 1:  # a genuine (1, n) / (n, 1) strip stays a one-row picture
        arr = arr[None, :]
    if arr.ndim != 2 or 0 in arr.shape:
        return None
    if not np.all(np.isfinite(arr)):
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    return arr


def _walk_fields(node: Any, prefix: str, out: "dict[str, np.ndarray]") -> None:
    """Collect 2-D numeric array leaves of ``node`` keyed by dotted store path."""
    grid = _as_grid(node)
    if grid is not None:
        out[prefix] = grid
        return
    if isinstance(node, dict):
        for k, v in node.items():
            _walk_fields(v, f"{prefix}.{k}" if prefix else str(k), out)


def _match(path: str, field: "str | None") -> bool:
    if not field:
        return True
    return path == field or path.endswith("." + field) or path.split(".")[-1] == field


def _decimate(indices: list[int], max_frames: int) -> list[int]:
    """~``max_frames`` evenly-spaced positions from ``indices`` (first + last kept)."""
    n = len(indices)
    if max_frames <= 0 or n <= max_frames:
        return indices
    stride = (n + max_frames - 1) // max_frames
    kept = indices[::stride]
    if kept[-1] != indices[-1]:
        kept.append(indices[-1])
    return kept


def extract_field_frames(
    ws_root: "Path | str",
    run_id: str,
    *,
    field: "str | None" = None,
    stride: int = 1,
    max_frames: int = MAX_FRAMES_DEFAULT,
) -> dict[str, Any]:
    """Read a run's SQLite history and group its 2-D field frames by store path.

    Returns ``{"run_id", "fields": {path: {"shape": [ny, nx], "steps": [...],
    "times": [...], "grids": [ndarray, ...]}}, "note"?}``. Empty ``fields`` with a
    ``note`` when the run has no SQLite history (e.g. a zarr/parquet run) or no
    2-D field leaves — never fabricated frames.
    """
    from vivarium_workbench.lib import composite_runs as cr

    db = _resolve_run_db(ws_root, run_id)
    if db is None:
        return {
            "run_id": run_id,
            "fields": {},
            "note": (
                "no per-tick SQLite history for this run in the workspace composite "
                "store or any study's runs.db — a zarr/parquet store does not expose "
                "2-D field frames to this tool yet"
            ),
        }
    conn = cr.connect(db)
    try:
        # Reuse the bounded trajectory reader (stride-decimated, final frame kept).
        trajectory = cr.query_run(conn, run_id=run_id, max_rows=None)
    finally:
        conn.close()

    stride = max(1, int(stride))
    trajectory = trajectory[:: stride]

    by_path: dict[str, list[tuple[int, Any, np.ndarray]]] = {}
    for row in trajectory:
        found: dict[str, np.ndarray] = {}
        _walk_fields(row.get("state") or {}, "", found)
        for path, grid in found.items():
            if _match(path, field):
                by_path.setdefault(path, []).append(
                    (row.get("step"), row.get("time"), grid)
                )

    fields: dict[str, Any] = {}
    for path, frames in by_path.items():
        keep = _decimate(list(range(len(frames))), int(max_frames))
        sel = [frames[i] for i in keep]
        grids = [g for _s, _t, g in sel]
        fields[path] = {
            "shape": list(grids[0].shape),
            "steps": [s for s, _t, _g in sel],
            "times": [t for _s, t, _g in sel],
            "grids": grids,
        }
    out: dict[str, Any] = {"run_id": run_id, "fields": fields}
    if not fields:
        out["note"] = (
            "no 2-D field frames found in this run's state"
            if field is None
            else f"no 2-D field frames matched field={field!r}"
        )
    return out


def frame_progress(ws_root: "Path | str", run_id: str) -> dict[str, Any]:
    """Cheap spatial-progress readout for ``simulation_status``.

    Reads only the row count, the max step, and the *latest* state (one
    ``json.loads``), so polling a long spatial run stays cheap. Returns
    ``{history_rows, latest_step, has_spatial, spatial_fields: {path: [ny, nx]}}``
    or ``{}`` when there is no run database. Never raises.
    """
    from vivarium_workbench.lib import composite_runs as cr

    try:
        db = _resolve_run_db(ws_root, run_id)
        if db is None:
            return {}
        conn = cr.connect(db)
        try:
            n = cr.count_run_history_rows(conn, run_id=run_id)
            if n == 0:
                return {"history_rows": 0, "has_spatial": False}
            row = conn.execute(
                "SELECT MAX(step) FROM history WHERE simulation_id=?", (run_id,)
            ).fetchone()
            latest = int(row[0]) if row and row[0] is not None else None
            last_state = (
                cr.query_run_state(conn, run_id=run_id, step=latest)
                if latest is not None
                else None
            )
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — status enrichment is best-effort
        return {}
    found: dict[str, np.ndarray] = {}
    if last_state:
        _walk_fields(last_state, "", found)
    return {
        "history_rows": n,
        "latest_step": latest,
        "has_spatial": bool(found),
        "spatial_fields": {p: list(g.shape) for p, g in found.items()},
    }


# ---------------------------------------------------------------------------
# Artifacts: .npz (fetch_frames), HTML flipbook + GIF (render_movie)
# ---------------------------------------------------------------------------

def write_npz(ws_root: "Path | str", run_id: str, fields: dict[str, Any]) -> Path:
    """Write the extracted frames to ``.pbg/frames/<run_id>/frames.npz`` and
    return the path. One stacked ``(n_frames, ny, nx)`` array per field (the key
    is the field's leaf name) plus a ``__steps__<leaf>`` index array."""
    out_dir = _frames_dir(ws_root, run_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "frames.npz"
    arrays: dict[str, np.ndarray] = {}
    for fpath, info in fields.items():
        leaf = fpath.split(".")[-1]
        arrays[leaf] = np.stack(info["grids"]) if info["grids"] else np.empty((0,))
        arrays[f"__steps__{leaf}"] = np.asarray(info["steps"])
    np.savez_compressed(str(path), **arrays)  # type: ignore[arg-type]  # numpy stub quirk on **kwds
    return path


# A compact viridis anchor table (perceptually-uniform, colour-blind-safe) so the
# self-contained flipbook needs no JS charting dep — the client interpolates it.
_VIRIDIS = [
    [68, 1, 84], [72, 40, 120], [62, 74, 137], [49, 104, 142],
    [38, 130, 142], [31, 158, 137], [53, 183, 121], [110, 206, 88],
    [181, 222, 43], [253, 231, 37],
]


def _flipbook_html(run_id: str, field_path: str, info: dict[str, Any], *, cell_px: int = 6) -> str:
    """A self-contained HTML flipbook: frames embedded as JSON, drawn to a
    <canvas> with a viridis colormap and a play/pause + scrubber. No network, no
    build step, no Python viz dep — opens straight in a browser (the same role as
    viva-cpm/viva-mcp's flipbook player)."""
    grids = [g.tolist() for g in info["grids"]]
    steps = info["steps"]
    payload = json.dumps(
        {"grids": grids, "steps": steps, "lut": _VIRIDIS}, separators=(",", ":")
    )
    ny, nx = info["shape"]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{field_path} — {run_id}</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 0; background: #0f1115; color: #e5e7eb; }}
  .wrap {{ max-width: 860px; margin: 0 auto; padding: 20px; text-align: center; }}
  h1 {{ font-size: 15px; font-weight: 600; margin: 0 0 4px; }}
  .meta {{ color: #9ca3af; font-size: 12px; margin-bottom: 14px; }}
  canvas {{ image-rendering: pixelated; border: 1px solid #374151; border-radius: 4px; background: #000; max-width: 100%; }}
  .ctl {{ margin-top: 12px; display: flex; gap: 10px; align-items: center; justify-content: center; }}
  button {{ background: #1f2937; color: #e5e7eb; border: 1px solid #374151; border-radius: 4px; padding: 5px 12px; cursor: pointer; }}
  input[type=range] {{ flex: 1; max-width: 420px; }}
  .lbl {{ font-variant-numeric: tabular-nums; font-size: 12px; min-width: 110px; }}
</style></head>
<body><div class="wrap">
  <h1>{field_path}</h1>
  <div class="meta">run {run_id} &middot; {len(grids)} frames &middot; {ny}&times;{nx} lattice</div>
  <canvas id="c"></canvas>
  <div class="ctl">
    <button id="play">Pause</button>
    <input type="range" id="scrub" min="0" max="{max(0, len(grids) - 1)}" value="0">
    <span class="lbl" id="lbl"></span>
  </div>
</div>
<script>
const D = {payload};
const CELL = {cell_px};
const cv = document.getElementById('c'), ctx = cv.getContext('2d');
const ny = {ny}, nx = {nx};
cv.width = nx * CELL; cv.height = ny * CELL;
let vmin = Infinity, vmax = -Infinity;
for (const g of D.grids) for (const row of g) for (const v of row) {{ if (v < vmin) vmin = v; if (v > vmax) vmax = v; }}
if (!(vmax > vmin)) vmax = vmin + 1;
function color(t) {{
  const lut = D.lut, x = Math.max(0, Math.min(1, t)) * (lut.length - 1);
  const i = Math.floor(x), f = x - i, a = lut[i], b = lut[Math.min(i + 1, lut.length - 1)];
  return [a[0]+(b[0]-a[0])*f, a[1]+(b[1]-a[1])*f, a[2]+(b[2]-a[2])*f];
}}
function draw(k) {{
  const g = D.grids[k];
  for (let y = 0; y < ny; y++) for (let x = 0; x < nx; x++) {{
    const c = color((g[y][x] - vmin) / (vmax - vmin));
    ctx.fillStyle = `rgb(${{c[0]|0}},${{c[1]|0}},${{c[2]|0}})`;
    ctx.fillRect(x * CELL, y * CELL, CELL, CELL);
  }}
  document.getElementById('lbl').textContent = `frame ${{k + 1}}/${{D.grids.length}} (step ${{D.steps[k]}})`;
  document.getElementById('scrub').value = k;
}}
let cur = 0, playing = true;
const scrub = document.getElementById('scrub'), playBtn = document.getElementById('play');
scrub.addEventListener('input', () => {{ cur = +scrub.value; draw(cur); }});
playBtn.addEventListener('click', () => {{ playing = !playing; playBtn.textContent = playing ? 'Pause' : 'Play'; }});
draw(0);
setInterval(() => {{ if (playing && D.grids.length) {{ cur = (cur + 1) % D.grids.length; draw(cur); }} }}, 250);
</script>
</body></html>
"""


def _write_gif(path: Path, info: dict[str, Any], *, field_path: str, fps: int = 4) -> None:
    """Render a field's frames to an animated GIF (matplotlib imshow + imageio),
    the ``[viz]``-extra path. Mirrors spatio-flux's ``FieldAnimationGif``: stable
    per-field vmin/vmax across frames, viridis, one colorbar."""
    import io

    import imageio.v2 as imageio
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    grids = info["grids"]
    steps = info["steps"]
    stacked = np.concatenate([g.flatten() for g in grids]) if grids else np.zeros(1)
    vmin, vmax = float(np.min(stacked)), float(np.max(stacked))
    frames = []
    for grid, step in zip(grids, steps):
        fig, ax = plt.subplots(figsize=(3.4, 3.0))
        im = ax.imshow(grid, cmap="viridis", vmin=vmin, vmax=vmax, origin="lower", aspect="auto")
        ax.set_title(f"{field_path} — step {step}", fontsize=10)
        ax.set_xticks([])
        ax.set_yticks([])
        fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=90)
        plt.close(fig)
        buf.seek(0)
        frames.append(imageio.imread(buf))
        buf.close()
    per_frame_ms = max(1, int(round(1000.0 / max(1, int(fps)))))
    imageio.mimsave(  # type: ignore[call-overload]  # imageio stub: path overload returns None
        str(path), frames, format="GIF", duration=per_frame_ms, loop=0
    )
