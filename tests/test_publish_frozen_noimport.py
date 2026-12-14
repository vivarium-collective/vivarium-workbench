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


def test_frozen_viewers_and_steps_index_match_live(tmp_workspace, tmp_path, monkeypatch):
    """Frozen mode reads committed viewers / step counts, never an empty fallback."""
    from vivarium_workbench.cli import main as cli
    from vivarium_workbench.lib import analysis_viewers
    from viva_core import composite_lookup
    from vivarium_workbench.lib import env_worker_pool as ewp
    from viva_core.frozen import FrozenModeViolation
    import pytest

    fake = [{"id": "v1", "title": "Viewer One", "requires": []}]
    monkeypatch.setattr(ewp.WorkerPool, "call",
                        lambda self, ws, op, *a, **k: {"viewers": fake}
                        if op == "analysis_viewers" else {"generators": {}})
    live_viewers = analysis_viewers.viewers_public(tmp_workspace)
    assert live_viewers == fake
    live_steps = composite_lookup.composite_steps_index(tmp_workspace)
    cli(["freeze", "--workspace", str(tmp_workspace)])
    monkeypatch.undo()

    # The fixture has no generator composite; inject one into the committed
    # snapshot to prove the frozen index is rebuilt from it (non-vacuous).
    cj = tmp_workspace / "reports" / "frozen" / "composites.json"
    import json
    doc = json.loads(cj.read_text())
    doc.setdefault("composites", []).append(
        {"id": "pkg.gen_comp", "name": "gen_comp", "default_n_steps": 7})
    cj.write_text(json.dumps(doc))
    live_steps = {**live_steps, "pkg.gen_comp": 7, "gen_comp": 7}

    ewp.forbid_pool("test")
    try:
        assert analysis_viewers.viewers_public(tmp_workspace) == live_viewers
        assert composite_lookup.composite_steps_index(tmp_workspace) == live_steps
        # missing freeze file -> loud abort, not empty
        (tmp_workspace / "reports" / "frozen" / "analysis-viewers.json").unlink()
        with pytest.raises(FrozenModeViolation):
            analysis_viewers.viewers_public(tmp_workspace)
    finally:
        ewp.allow_pool()


def test_frozen_publish_with_studies_and_investigation_spawns_no_worker(
        tmp_workspace, tmp_path, monkeypatch):
    """Per-study and per-investigation render paths must read committed data.

    The bare fixture has no studies, so those paths never ran; give it one
    study + one investigation that has it as a member."""
    import yaml
    from vivarium_workbench.cli import main as cli
    from vivarium_workbench.publish import build_bundle
    from vivarium_workbench.lib import env_worker_pool as ewp

    cid = "pbg_ws_increase_demo.composites.increase-demo"
    sd = tmp_workspace / "studies" / "demo-study"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({
        "schema_version": 4, "name": "demo-study",
        "question": "Does the demo composite run?",
        "conditions": {
            "baseline": {"composite": cid, "params": {"n_steps": 5}},
            "variants": [{"name": "v1", "composite": cid,
                          "parameter_overrides": {"n_steps": 10}}],
        },
    }))
    idir = tmp_workspace / "investigations" / "demo-inv"
    idir.mkdir(parents=True)
    (idir / "investigation.yaml").write_text(yaml.safe_dump({
        "name": "demo-inv", "question": "Q?", "members": ["demo-study"],
    }))

    cli(["freeze", "--workspace", str(tmp_workspace)])
    calls = []

    def boom(*a, **k):
        calls.append(a)
        raise AssertionError("worker used")

    monkeypatch.setattr(ewp.WorkerPool, "call", boom)
    out = tmp_path / "o"
    build_bundle(tmp_workspace, out, frozen=True)
    assert calls == []
    assert (out / "api" / "investigations.json").is_file()
