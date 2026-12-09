"""Tests for `vivarium-workbench smoke` (lib/smoke.py — dual-engine spec §5.4).

The hermetic test is a real end-to-end: scaffold → env-worker ping → a real
3-step run through run_runner.execute (asserting the W1 `environments: [primary]`
manifest pin) → server boot + /health + /. It spawns one server subprocess
(~10s), same as the dashboard_client e2e suites.
"""
from vivarium_workbench.lib import smoke


def test_scaffold_is_complete_and_parseable(tmp_path):
    ws = smoke.scaffold_workspace(tmp_path)
    assert (ws / "workspace.yaml").is_file()
    assert (ws / "pbg_smoke" / "core.py").is_file()
    assert (ws / "pbg_smoke" / "composites" / "increase-demo.composite.yaml").is_file()
    ok, detail = smoke._check_workspace(ws)
    assert ok, detail
    assert "pbg_smoke" in detail


def test_scaffold_includes_lotka_volterra_demo(tmp_path):
    import yaml

    ws = smoke.scaffold_workspace(tmp_path)
    lv = ws / "pbg_smoke" / "composites" / "lotka-volterra.composite.yaml"
    assert lv.is_file()
    spec = yaml.safe_load(lv.read_text())
    assert spec["name"] == "lotka-volterra"
    # the predator-prey process is wired and both species are emitted
    assert spec["state"]["dynamics"]["address"] == "local:LotkaVolterraProcess"
    assert set(spec["state"]["emitter"]["config"]["emit"]) == {"prey", "predator"}
    # and it is registered in the scaffold's core next to IncreaseProcess
    assert "LotkaVolterraProcess" in (ws / "pbg_smoke" / "core.py").read_text()


def test_default_scaffold_has_no_studies(tmp_path):
    # The base scaffold (hermetic smoke check + "empty workspace" fixtures) must
    # stay study-free; the gradeable example is opt-in (vwb local init passes it).
    ws = smoke.scaffold_workspace(tmp_path)
    assert not (ws / "studies").exists() or not any(
        (ws / "studies").iterdir())


def test_scaffold_ships_gradeable_example_study(tmp_path):
    import yaml

    ws = smoke.scaffold_workspace(tmp_path, with_example_study=True)
    study = ws / "studies" / "lotka-volterra-persists" / "study.yaml"
    assert study.is_file()
    spec = yaml.safe_load(study.read_text())
    assert spec["name"] == "lotka-volterra-persists"
    # baseline runs the shipped lotka-volterra composite (dotted spec id so the
    # run engine resolves it without the catalog cache warmed)
    assert spec["baseline"][0]["composite"] == "pbg_smoke.composites.lotka-volterra"
    # the tests grade NATIVELY: each measure names a real emitted observable and
    # each pass_if threshold is a real number -- never the un-fillable
    # `field: TBD` / `value: None` scaffold placeholder that can only SKIP.
    by_name = {t["name"]: t for t in spec["behavior_tests"]}
    assert set(by_name) == {"prey-persists", "predator-persists"}
    for obs in ("prey", "predator"):
        t = by_name[f"{obs}-persists"]
        assert t["measure"] == {"kind": "derived_scalar", "field": obs}
        assert t["pass_if"] == {"op": "min_gt", "value": 0}
        assert t["measure"]["field"] != "TBD"
        assert t["pass_if"]["value"] is not None


def test_scaffold_writes_viva_local_connector(tmp_path):
    import json

    ws = smoke.scaffold_workspace(tmp_path)
    mcp = ws / ".mcp.json"
    assert mcp.is_file()
    cfg = json.loads(mcp.read_text())
    # Claude Code / Cowork auto-offer the local connector from this entry
    entry = cfg["mcpServers"]["viva-local"]
    assert entry["command"] == "uv"
    assert "mcp" in entry["args"] and "vivarium-workbench" in entry["args"]


def test_hermetic_smoke_passes_end_to_end(capsys):
    rc = smoke.run_smoke(None)
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "4/4 checks passed" in out
    # the W1 provenance really was asserted, not skipped
    assert "environments=['primary']" in out


def test_workspace_mode_is_nonmutating_subset(tmp_path, capsys):
    ws = smoke.scaffold_workspace(tmp_path)
    rc = smoke.run_smoke(ws)
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "3/3 checks passed" in out
    assert "tiny-run" not in out            # no run against a real workspace
    assert not (ws / ".pbg" / "composite-runs.db").exists()  # nothing written
