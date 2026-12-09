"""Tests for the default observables-over-time fallback in _render_viz."""
import json
import re
import sqlite3
import tempfile
from pathlib import Path

from vivarium_workbench.lib import run_runner


def _traces_of(html: str) -> list[dict]:
    """Parse the Plotly traces (the series feeding the chart) out of the
    rendered figure HTML — we assert on the series, not on rendered pixels."""
    m = re.search(r'Plotly\.newPlot\("viz", (\[.*?\]), \{', html, re.DOTALL)
    assert m, f"no Plotly traces found in viz html: {html[:200]!r}"
    return json.loads(m.group(1))


def _nested_store_run_db(tmp: Path) -> Path:
    """A runs.db whose per-tick history.state nests its observables under a
    ``stores`` key (the lotka-volterra shape: ``{"stores": {"prey", "predator"},
    "global_time"}``) — the layout the inline-chart one-level-flatten bug
    dropped everything but the top-level scalar ``global_time`` from."""
    db = tmp / "runs.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE runs_meta (run_id TEXT PRIMARY KEY, spec_id TEXT, "
        "sim_name TEXT, label TEXT, params_json TEXT, started_at REAL, "
        "completed_at REAL, n_steps INTEGER, status TEXT)")
    conn.execute("CREATE TABLE history (simulation_id TEXT, step INTEGER, "
                 "global_time REAL, state TEXT)")
    conn.execute("INSERT INTO runs_meta VALUES (?,?,?,?,?,?,?,?,?)",
                 ("r1", "lotka-volterra", "default", "default", "{}",
                  0.0, 1.0, 3, "completed"))
    for i in range(3):
        state = {"stores": {"prey": 10.0 - i, "predator": 5.0 + i},
                 "global_time": float(i)}
        conn.execute("INSERT INTO history VALUES (?,?,?,?)",
                     ("r1", i, float(i), json.dumps(state)))
    conn.commit()
    conn.close()
    return db


def test_default_viz_plots_nested_observable_series(tmp_path):
    """Regression: the inline default chart must plot the nested observable
    series (``stores.prey`` / ``stores.predator``), not only the top-level
    scalar ``global_time``.

    The run nests its observables under a ``stores`` store. The old default-viz
    path handed observable *names* to process-bigraph's
    ``TimeSeriesFromObservables``, which re-read runs.db with a ONE-LEVEL flatten
    of ``history.state`` — so only the top-level scalar ``global_time`` survived
    and the chart showed a single flat trace. ``_render_default_viz`` now
    resolves each series with the same nested-aware extractor ``fetch_results``
    uses, so prey/predator are plotted too.
    """
    db = _nested_store_run_db(tmp_path)
    out = run_runner._render_default_viz(
        db_file=str(db), run_id="r1", core=object())

    html = out.get("observables_over_time")
    assert isinstance(html, str) and html, f"no figure rendered: {out!r}"

    traces = _traces_of(html)
    names = {t["name"] for t in traces}
    # The bug's signature: only global_time survived the flatten.
    assert names != {"global_time"}, (
        "inline chart plotted only global_time — nested observables were "
        f"dropped by a one-level flatten; got names: {names}"
    )
    assert "stores.prey" in names and "stores.predator" in names, (
        f"expected nested observable series in the chart, got: {names}"
    )
    # The series carry the real recorded trajectories, not an empty axis.
    by_name = {t["name"]: t["y"] for t in traces}
    assert by_name["stores.prey"] == [10.0, 9.0, 8.0]
    assert by_name["stores.predator"] == [5.0, 6.0, 7.0]


def test_numeric_observables_filters_correctly():
    """_numeric_observables keeps numeric non-"time" keys, drops the rest."""
    gathered_filtered = {
        "by_sim": {
            "default": [
                {
                    "run_id": "r1",
                    "sim_name": "default",
                    "params": {},
                    "observables": {
                        "time": [0.0, 1.0, 2.0],        # excluded: "time"
                        "mass": [1.5, 1.6, 1.7],         # included: numeric
                        "growth_rate": [0.01, 0.02],      # included: numeric
                        "label": ["a", "b", "c"],         # excluded: non-numeric
                        "mixed": [1.0, "bad", 3.0],       # included: has numeric
                        "empty": [],                      # excluded: no values
                    },
                }
            ]
        },
        "schemas": {},
    }
    result = run_runner._numeric_observables(gathered_filtered)
    assert result == ["growth_rate", "mass", "mixed"], (
        f"Expected sorted numeric non-time keys, got: {result}"
    )
    assert "time" not in result
    assert "label" not in result
    assert "empty" not in result


def test_numeric_observables_empty_gathered():
    """Returns [] when gathered_filtered has no runs."""
    assert run_runner._numeric_observables({}) == []
    assert run_runner._numeric_observables({"by_sim": {}}) == []


def test_default_viz_synthesized_when_empty(monkeypatch):
    """When inline + canonical produce nothing, _render_viz falls back to the
    default observables-over-time figure and writes a non-empty viz.json."""
    monkeypatch.setattr(
        run_runner, "_render_default_viz",
        lambda **kw: {"observables_over_time": "<div>FIG</div>"},
    )
    monkeypatch.setattr(run_runner, "_render_canonical_viz", lambda **kw: {})

    with tempfile.TemporaryDirectory() as d:
        run_dir = Path(d)
        run_runner._render_viz(
            composite=None, run_dir=run_dir,
            spec_id="x", db_file="db", run_id="r", core=object(),
        )
        viz = json.loads((run_dir / "viz.json").read_text())

    assert "observables_over_time" in viz, (
        f"Expected default viz key in viz.json, got keys: {list(viz)}"
    )
    content = viz["observables_over_time"]
    if isinstance(content, dict):
        assert "FIG" in content.get("html", ""), (
            f"Expected 'FIG' in html field, got: {content}"
        )
    else:
        assert "FIG" in content, (
            f"Expected 'FIG' in content string, got: {content!r}"
        )
