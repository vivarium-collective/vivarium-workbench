"""Comparative time-series visualizations across multiple runs.

The dashboard's existing chart pipeline (study_charts.py) reads ONE
runs.db per study. For investigation-level comparisons — e.g., the
dnaa-05 three-way comparison of standalone ITv2 vs v2ecoli baseline vs
v2ecoli-with-FXJ-params — we need to overlay traces from N runs.db
files on the same chart.

This module reads the latest run from each named db and emits a
self-contained Plotly HTML file. The output is auto-discovered by the
dashboard's ``_discover_viz_html_files`` when written under
``investigations/<inv>/viz/`` or ``studies/<slug>/viz/``.

Public API
----------

``render_comparative_time_series(
        runs:            list[{"label": str, "db_path": Path}],
        observable_path: str,        # dotted path into state, e.g. "listeners.itv2.volume"
        title:           str,
        y_label:         str,
        output_path:     Path,
        subsample:       int = 200,  # max points per trace
        observable_index: int | None = None,  # for list-valued paths
    ) -> Path``

Each run's latest simulation_id is selected; its history is subsampled
to ``subsample`` points evenly across the time axis; the observable is
extracted via SQLite's ``json_extract`` (fast — same trick as the v4
test-driven chart pipeline). The resulting HTML carries the Plotly CDN
inline so it works offline.
"""
from __future__ import annotations

import json
import re
import sqlite3
from html import escape
from pathlib import Path

from vivarium_workbench.lib.agents0 import agents0_json_extract_pair


_PLOTLY_CDN = (
    # jsdelivr mirror (not cdn.plot.ly) so the figure renders in Claude's
    # previews too — see lib/plotly_cdn.py.
    '<script src="https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.27.0/plotly.min.js" charset="utf-8"></script>'
)


def _extract_trace(db_path: Path,
                   observable_path: str,
                   observable_index: int | None,
                   subsample: int,
                   sim_name: str | None = None,
                   sim_id: str | None = None) -> tuple[list[float], list[float]]:
    """Pull (times, values) for one observable from one run db.

    Uses SQLite's json_extract to avoid the cost of materialising every
    state blob. Returns ([], []) on any error so a missing path doesn't
    sink the whole multi-run chart.

    When ``sim_id`` is given and truthy, it is used directly as the
    simulation_id — no name/latest lookup is performed. This is the
    run-aware path used by the Analyses Data Explorer when the caller
    already knows the exact run_id.

    When ``sim_name`` is given (and ``sim_id`` is None), selects the
    latest simulation_id whose ``simulations.name == sim_name``. This is
    the per-study comparative pattern — multiple variants share one
    ``studies/<slug>/runs.db`` and are disambiguated by their sim name.
    When both are None falls back to the most-recently-started simulation
    in the db.
    """
    if not db_path.exists():
        return [], []
    # Validate path: dotted alphanumeric + underscore only. Bracket-style
    # bulk-id paths aren't supported here (see study_charts._extract_paths_from_db).
    if not re.match(r"^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*$", observable_path):
        return [], []
    try:
        conn = sqlite3.connect(str(db_path))
    except sqlite3.OperationalError:
        return [], []
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        if "history" not in tables:
            return [], []
        if sim_id:
            # Caller supplied the exact simulation_id — use it directly,
            # skipping the name/latest lookup entirely. (This is also the only
            # path a remote-run db can take: it has runs_meta + history but no
            # emitter ``simulations`` table.)
            pass
        elif "simulations" not in tables:
            return [], []
        else:
            row = None
            if sim_name:
                # ``simulations.name`` is written by the SQLiteEmitter but is
                # typically empty for runs produced by the dashboard's
                # _post_study_run_variant path — the sim's label lives in
                # ``runs_meta.sim_name`` instead. Try simulations.name first
                # (in case future emit pipelines set it), then fall back to
                # runs_meta which is what the dashboard's run-variant path
                # populates. simulation_id in history == run_id in runs_meta.
                row = conn.execute(
                    "SELECT simulation_id FROM simulations WHERE name=? "
                    "ORDER BY started_at DESC LIMIT 1", (sim_name,)
                ).fetchone()
                if row is None and "runs_meta" in tables:
                    row = conn.execute(
                        "SELECT run_id FROM runs_meta WHERE sim_name=? "
                        "ORDER BY started_at DESC LIMIT 1", (sim_name,)
                    ).fetchone()
            else:
                row = conn.execute(
                    "SELECT simulation_id FROM simulations ORDER BY started_at DESC LIMIT 1"
                ).fetchone()
            if row is None:
                return [], []
            sim_id = row[0]
        n_rows = conn.execute(
            "SELECT COUNT(*) FROM history WHERE simulation_id=?", (sim_id,)
        ).fetchone()[0] or 0
        if n_rows == 0:
            return [], []
        # Ceil, not floor: floor made `subsample` a lower bound, so e.g. 201 rows
        # at subsample=101 gave stride=1 (201//101) and returned all 201 points.
        # Ceil makes `subsample` the documented upper bound (here: stride=2 → ~101).
        stride = max(1, -(-n_rows // subsample)) if subsample > 0 else 1
        # v2ecoli single-cell composites scope listener stores under agents/0/,
        # so the emitter captures the observable at agents/0/<path>. Try the
        # literal path first, fall back to the per-agent path — the declared-
        # path emitter nests captured state to mirror the path, so one resolves.
        sql_path, ag_path = agents0_json_extract_pair(observable_path, observable_index)
        cursor = conn.execute(
            "SELECT global_time, json_extract(state, ?), json_extract(state, ?), step "
            "FROM history WHERE simulation_id=? AND (step % ?) = 0 ORDER BY step ASC",
            (sql_path, ag_path, sim_id, stride),
        )
        def _num(x):
            # json_extract returns '{}'/'[]' (text) for a path that resolves
            # to an empty container — the literal listeners/<...> wire captures
            # an empty store, so it must NOT shadow the agent-scoped value.
            if x is None or x in ("{}", "[]"):
                return None
            try:
                return float(x)
            except (TypeError, ValueError):
                return None

        times: list[float] = []
        values: list[float] = []
        for tm, v, v_ag, step in cursor:
            val = _num(v)
            if val is None:
                val = _num(v_ag)
            if val is None:
                continue
            values.append(val)
            # A remote snapshot row carries no global_time; its step index is
            # the only x-axis it has.
            times.append(float(tm if tm is not None else step))
        return times, values
    finally:
        conn.close()


def _extract_trace_from_zarr(zarr_path: Path,
                             observable_path: str,
                             subsample: int = 200,
                             observable_index: int | None = None,
                             ) -> tuple[list[float], list[float]]:
    """Pull (times, values) for one observable from one XArrayEmitter run.

    The XArray run path emits per-generation partitions to a zarr store at
    ``<study>/runs.<run_id>.zarr/experiment_id=<id>/variant=<v>/lineage_seed=<s>/``
    with arrays like ``number_of_oric`` (one per declared view leaf) dimensioned
    by ``emitstep_gen=<N>`` per generation, and per-generation time coords
    ``time_gen=<N>``. Concatenates across generations into a single trace.

    ``observable_index`` selects within a vector leaf's coord dimension
    (``id_<leaf>``) — e.g. ``listeners.monomer_counts`` with
    ``observable_index=3861`` extracts the DnaA count from the 4309-element
    monomer-count vector. Required for vector observables; ignored for scalar
    leaves.

    Returns ``([], [])`` on any error so a missing path doesn't sink the chart.
    """
    if not zarr_path.exists():
        return [], []
    # observable_path may be dotted ("listeners.replication_data.number_of_oric")
    # or slash-separated, with an optional agents/<id>/ prefix. The zarr leaf
    # name is just the LAST component (set as "path" in the view config).
    parts = [p for p in str(observable_path).replace(".", "/").split("/") if p]
    if not parts:
        return [], []
    if parts[0] == "agents" and len(parts) >= 3:
        parts = parts[2:]
    leaf = parts[-1]

    try:
        import xarray as xr
    except ImportError:
        return [], []
    try:
        dt = xr.open_datatree(str(zarr_path), engine="zarr")
    except Exception:
        return [], []

    times: list[float] = []
    values: list[float] = []
    # XArrayEmitter store layout:
    #   .../lineage_seed=<s>/                      ← partition; has time_gen=<N> data_vars
    #   .../lineage_seed=<s>/<store>/.../<leaf>/   ← LEAF NODE (named after observable)
    #     data_vars: generation=1, generation=2, ...   ← per-generation value arrays
    # Both leaf data_vars and partition time_gen=<N> share dim emitstep_gen=<N>.
    # NOTE: the leaf is NOT necessarily a direct child of the partition node —
    # the emitter mirrors the full store path, so an observable like
    # ``counter_store/value`` (or v2ecoli's ``listeners/monomer_counts``) nests
    # one or more intermediate store groups between the ``lineage_seed=<s>``
    # partition (which carries ``time_gen=<N>``) and the leaf. So the matching
    # time series lives on an ANCESTOR, not always the immediate parent — walk up
    # to find it. (The old flat layout, leaf directly under the partition, is the
    # first ancestor checked, so this stays backward-compatible.)
    def _time_var_for(node, t_name):
        anc = node.parent
        while anc is not None:
            if t_name in (anc.data_vars or {}):
                return anc[t_name]
            anc = anc.parent
        return None

    try:
        for node in dt.subtree:
            if node.name != leaf:
                continue
            if node.parent is None:
                continue
            # Per-generation pairs; sort by N for time-ordered concat.
            gen_keys: list[tuple[int, str]] = []
            for var_name in (node.data_vars or {}):
                if not var_name.startswith("generation="):
                    continue
                try:
                    gen_n = int(var_name.split("=", 1)[1])
                except ValueError:
                    continue
                gen_keys.append((gen_n, var_name))
            gen_keys.sort()
            for gen_n, var_name in gen_keys:
                v_var = node[var_name]
                t_var = _time_var_for(node, f"time_gen={gen_n}")
                if t_var is None:
                    continue
                # Vector leaf: select within id_<leaf> using observable_index.
                # Scalar leaves have ndim==1 (only the emitstep dim) so no
                # indexing is needed; ndim>1 means a coord array is present.
                if observable_index is not None and ("id_" + leaf) in v_var.dims:
                    try:
                        v_var = v_var.isel({"id_" + leaf: int(observable_index)})
                    except (IndexError, KeyError, ValueError):
                        continue
                elif v_var.ndim > 1:
                    # vector leaf, no index supplied — extracted trace would
                    # be a 2D slab, can't render as a line. Skip silently.
                    continue
                v_arr = v_var.values
                t_arr = t_var.values
                n = min(len(t_arr), len(v_arr))
                for i in range(n):
                    times.append(float(t_arr[i]))
                    values.append(float(v_arr[i]))
    except Exception:
        return [], []

    # Sort by time + subsample.
    if not times:
        return [], []
    paired = sorted(zip(times, values), key=lambda tv: tv[0])
    if subsample and len(paired) > subsample:
        stride = max(1, len(paired) // subsample)
        paired = paired[::stride]
    times = [t for t, _ in paired]
    values = [v for _, v in paired]
    return times, values


def render_comparative_time_series(
    runs: list[dict],
    observable_path: str,
    title: str,
    y_label: str,
    output_path: Path,
    *,
    subsample: int = 200,
    observable_index: int | None = None,
    target_band: tuple[float, float] | None = None,
    target_band_label: str | None = None,
) -> Path:
    """Render N runs as overlaid Plotly traces in a single HTML file.

    ``runs`` is a list of ``{"label": str, ...}``. Each run must carry EITHER:
      - ``"db_path": Path | str`` — SQLite emitter output (the historical path), OR
      - ``"zarr_path": Path | str`` — XArrayEmitter output (per-generation
        partitioned zarr store; required for multi-generation runs).

    Each run becomes one trace; missing data renders as an empty trace so
    the legend still shows the label.

    Returns ``output_path`` (the path the HTML was written to).
    """
    traces: list[dict] = []
    for entry in runs:
        label = str(entry.get("label", "?"))
        db_path = Path(entry["db_path"]) if entry.get("db_path") else None
        zarr_path = Path(entry["zarr_path"]) if entry.get("zarr_path") else None
        sim_name = entry.get("sim_name")
        if zarr_path is not None:
            xs, ys = _extract_trace_from_zarr(
                zarr_path, observable_path, subsample,
                observable_index=observable_index,
            )
            source = "zarr"
        elif db_path is not None:
            xs, ys = _extract_trace(
                db_path, observable_path, observable_index, subsample, sim_name,
            )
            source = "sqlite"
        else:
            traces.append({"label": label, "x": [], "y": [], "note": "(no db_path or zarr_path)"})
            continue
        if not xs:
            note = f"(no data: {observable_path!r}"
            if sim_name:
                note += f" sim={sim_name!r}"
            note += f", source={source})"
        else:
            note = ""
        traces.append({"label": label, "x": xs, "y": ys, "note": note})

    plotly_data = []
    for t in traces:
        plotly_data.append({
            "type": "scatter",
            "mode": "lines+markers",
            "name": t["label"] + (f" {t['note']}" if t["note"] else ""),
            "x": t["x"],
            "y": t["y"],
            "line": {"width": 2},
            "marker": {"size": 4},
            "hovertemplate": "<b>" + t["label"] + "</b><br>"
                             "t=%{x:.0f}s<br>" + y_label + "=%{y:.4g}<extra></extra>",
        })

    shapes = []
    annotations = []
    if target_band is not None and isinstance(target_band, (list, tuple)) and len(target_band) == 2:
        lo, hi = target_band
        shapes.append({
            "type": "rect",
            "xref": "paper", "x0": 0, "x1": 1,
            "yref": "y", "y0": lo, "y1": hi,
            "fillcolor": "#16a34a",
            "opacity": 0.10,
            "line": {"width": 0},
            "layer": "below",
        })
        if target_band_label:
            annotations.append({
                "xref": "paper", "x": 0.99, "y": hi,
                "xanchor": "right", "yanchor": "bottom",
                "showarrow": False,
                "text": target_band_label,
                "font": {"size": 11, "color": "#16a34a"},
            })

    layout = {
        "title": {"text": title, "x": 0.5, "xanchor": "center"},
        "xaxis": {"title": "time (s)", "showgrid": True, "gridcolor": "#e5e7eb"},
        "yaxis": {"title": y_label, "showgrid": True, "gridcolor": "#e5e7eb"},
        "shapes": shapes,
        "annotations": annotations,
        "legend": {"orientation": "h", "yanchor": "top", "y": -0.18},
        "margin": {"t": 60, "r": 30, "b": 80, "l": 70},
        "plot_bgcolor": "#fafafa",
        "paper_bgcolor": "#fff",
        "height": 440,
        "autosize": False,
    }

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    html = (
        "<!DOCTYPE html><html><head>"
        '<meta charset="utf-8"><title>' + escape(title) + "</title>"
        + _PLOTLY_CDN
        # Clamp body height so the iframe auto-fit (reads scrollHeight) doesn't
        # grow past the chart + chrome. Plotly's hover/modal layers can inflate
        # scrollHeight transiently; overflow:hidden + a fixed height stops that.
        + '<style>html,body{height:540px;overflow:hidden}'
        + 'body{font-family:-apple-system,"Segoe UI",sans-serif;margin:0;padding:18px 22px;background:#fff;color:#1f2937}'
        + 'h1{font-size:1.15em;margin:0 0 4px 0;color:#0f172a}'
        + '.subtitle{color:#6b7280;font-size:0.9em;margin-bottom:14px}'
        + '.chart-target{width:100%;height:440px}'
        + '</style></head><body>'
        + '<h1>' + escape(title) + '</h1>'
        + '<div class="subtitle">Comparative time-series — '
        + str(len(runs)) + ' run(s) overlaid · path <code>' + escape(observable_path) + '</code></div>'
        + '<div id="chart" class="chart-target"></div>'
        + '<script>'
        + 'Plotly.newPlot("chart", '
        + json.dumps(plotly_data, default=str)
        + ', '
        + json.dumps(layout, default=str)
        + ', {responsive: true, displayModeBar: false});'
        + '</script></body></html>'
    )
    output_path.write_text(html, encoding="utf-8")
    return output_path
