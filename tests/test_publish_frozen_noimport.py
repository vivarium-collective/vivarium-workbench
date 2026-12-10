import json
import shutil


def test_frozen_publish_spawns_no_worker(tmp_workspace, tmp_path, monkeypatch):
    from vivarium_workbench.cli import main as cli
    from vivarium_workbench.publish import build_bundle
    from vivarium_workbench.lib import env_worker_pool as ewp
    cli(["freeze", "--workspace", str(tmp_workspace)])
    calls = []

    def boom(*a, **k):
        calls.append(a)
        raise AssertionError("worker used")

    monkeypatch.setattr(ewp.WorkerPool, "call", boom)
    build_bundle(tmp_workspace, tmp_path / "o", frozen=True)
    assert calls == []


def test_composite_without_state_degrades(tmp_workspace, tmp_path):
    from vivarium_workbench.cli import main as cli
    from vivarium_workbench.publish import build_bundle
    cli(["freeze", "--workspace", str(tmp_workspace)])
    css = tmp_workspace / "reports" / "composite-state"
    if css.exists():
        shutil.rmtree(css)
    build_bundle(tmp_workspace, tmp_path / "o", frozen=True)
    comps = json.loads((tmp_path / "o" / "api" / "composites.json").read_text())["composites"]
    assert all(c.get("has_wiring") in (False, None) for c in comps)
