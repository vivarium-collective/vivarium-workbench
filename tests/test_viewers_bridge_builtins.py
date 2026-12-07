"""The built-in Simularium embed + saved-visualizations plugin endpoints.

Both delegate to existing lib discovery (``lib.analysis_tools`` / ``lib.saved_visualizations``).
They are standalone opt-in plugins (``simularium`` / ``saved-visualizations``), each served
under its own ``/api/plugins/<name>/`` namespace and enabled via ``workspace.yaml`` ``plugins:``.
"""
from __future__ import annotations

import json

import yaml

SIMULARIUM = "/api/plugins/simularium/simularium"
SAVED = "/api/plugins/saved-visualizations/saved-visualizations"


def _ws(tmp_path, plugins=("simularium", "saved-visualizations"), ui=None):
    data = {"name": "t", "package_path": "p",
            "layout": {"studies": "workspace/studies"},
            "plugins": list(plugins)}
    if ui is not None:
        data["ui"] = ui
    (tmp_path / "workspace.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return tmp_path


def _study(ws, slug):
    sd = ws / "workspace" / "studies" / slug
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({"name": slug}), encoding="utf-8")
    return sd


def test_simularium_listed_when_candidate_exists(inproc_client, tmp_path):
    ws = _ws(tmp_path)
    d = _study(ws, "run-a") / "viz" / "simularium"
    d.mkdir(parents=True)
    (d / "run-a.simularium").write_text('{"trajectoryInfo": {}}', encoding="utf-8")

    r = inproc_client(ws).get(SIMULARIUM)
    assert r.status_code == 200
    tools = r.json()
    assert [t["id"] for t in tools] == ["simularium-viewer"]
    assert tools[0]["kind"] == "embed-simularium"
    traj = tools[0]["matched"][0]["trajectories"][0]
    assert traj["url"] == "/workspace/studies/run-a/viz/simularium/run-a.simularium"


def test_simularium_absent_without_candidate(inproc_client, tmp_path):
    ws = _ws(tmp_path)
    _study(ws, "run-b")
    r = inproc_client(ws).get(SIMULARIUM)
    assert r.status_code == 200
    assert r.json() == []


def test_simularium_honors_analysis_tools_exclude(inproc_client, tmp_path):
    ws = _ws(tmp_path, ui={"analysis_tools_exclude": ["simularium-viewer"]})
    d = _study(ws, "run-a") / "viz" / "simularium"
    d.mkdir(parents=True)
    (d / "run-a.simularium").write_text('{"trajectoryInfo": {}}', encoding="utf-8")
    r = inproc_client(ws).get(SIMULARIUM)
    assert r.status_code == 200
    assert r.json() == []


def test_saved_visualizations_returns_packs_and_report_cards(inproc_client, tmp_path):
    ws = _ws(tmp_path)
    sd = _study(ws, "cell-3d")
    (sd / "viz" / "3d").mkdir(parents=True)
    (sd / "viz" / "3d" / "scene.pack.json").write_text(
        json.dumps({"placements": [], "ingredients": {}}), encoding="utf-8")
    (sd / "viz" / "report_card").mkdir(parents=True)
    (sd / "viz" / "report_card" / "cmp.html").write_text("<html></html>", encoding="utf-8")

    r = inproc_client(ws).get(SAVED)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"saved", "report_cards"}
    assert [s["name"] for s in body["saved"]] == ["scene"]
    assert body["saved"][0]["pack_url"].endswith("viz/3d/scene.pack.json")
    assert "cmp" in [c["name"] for c in body["report_cards"]]
