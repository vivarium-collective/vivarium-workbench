"""The in-kernel Python API (vivarium_workbench.client.Workbench) — field-report P1."""
from pathlib import Path

import pytest

from vivarium_workbench.client import Result, Run, Workbench
from vivarium_workbench.lib import mcp_server


def _ws(tmp_path: Path) -> Path:
    (tmp_path / "workspace.yaml").write_text("schema_version: 2\nname: demo\n", encoding="utf-8")
    return tmp_path


def test_init_requires_a_workspace(tmp_path):
    with pytest.raises(FileNotFoundError):
        Workbench(tmp_path)  # no workspace.yaml
    wb = Workbench(_ws(tmp_path))
    assert wb.ws_root == tmp_path.resolve()


def test_run_then_results_to_tidy_pandas(tmp_path, monkeypatch):
    wb = Workbench(_ws(tmp_path))
    monkeypatch.setattr(mcp_server, "tool_run_composite",
                        lambda ws, cid, **kw: {"run_id": "r1", "status": "completed",
                                               "history_rows": 3, "viz_html": "<huge/>", "_steps": kw.get("steps")})
    monkeypatch.setattr(mcp_server, "tool_fetch_results",
                        lambda ws, rid, **kw: {"run_id": rid, "status": "completed",
                                               "time": [0.0, 1.0, 2.0],
                                               "series": {"B": [0.1, 0.2, 0.3], "A": [1.0, 0.9, 0.8]}})
    run = wb.run_simulation("grazed-chemostat", t_end=500, params={"glucose_feed": 3.0})
    assert isinstance(run, Run) and run.id == "r1" and run.status == "completed"
    # F5/F6 inherited: viz_html stripped by default, n_updates derived from history_rows
    assert "viz_html" not in run.raw and run.raw["n_updates"] == 3
    res = run.results(points=1001)
    assert isinstance(res, Result)
    df = res.to_pandas()
    assert list(df.columns) == ["time", "observable", "value"]
    assert len(df) == 6  # 2 observables x 3 timepoints, tidy/long
    assert set(df["observable"]) == {"A", "B"}
    assert df[(df.observable == "B") & (df.time == 2.0)]["value"].iloc[0] == 0.3


def test_include_viz_keeps_the_chart(tmp_path, monkeypatch):
    wb = Workbench(_ws(tmp_path))
    monkeypatch.setattr(mcp_server, "tool_run_composite",
                        lambda ws, cid, **kw: {"run_id": "r2", "viz_html": "<chart/>"})
    assert wb.run_simulation("c", include_viz=True).raw.get("viz_html") == "<chart/>"


def test_call_is_a_generic_escape_hatch(tmp_path, monkeypatch):
    wb = Workbench(_ws(tmp_path))
    seen = {}
    monkeypatch.setattr(mcp_server, "call_tool",
                        lambda ws, name, params: seen.update(name=name, params=params) or {"ok": True})
    assert wb.call("check_composite", composite="x")["ok"] is True
    assert seen == {"name": "check_composite", "params": {"composite": "x"}}
    assert isinstance(wb.tools(), list) and "run_simulation" in wb.tools()
