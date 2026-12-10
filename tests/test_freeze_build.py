"""freeze_workspace library + drift manifest."""
import json

from vivarium_workbench.lib import freeze_build, frozen


def _spec(ws):
    return next(ws.rglob("increase-demo.composite.yaml"))


def test_freeze_writes_enumeration_files(tmp_workspace):
    freeze_build.freeze_workspace(tmp_workspace)
    fz = tmp_workspace / "reports" / "frozen"
    for name in ("registry", "catalog", "catalog-full", "composites",
                 "audit", "visualization-classes", "data-sources", "manifest"):
        assert (fz / f"{name}.json").is_file()


def test_freeze_resolves_composites(tmp_workspace):
    r = freeze_build.freeze_workspace(tmp_workspace)
    assert r["composites_resolved"] >= 1
    assert (tmp_workspace / "reports" / "composite-state"
            / "pbg_ws_increase_demo.composites.increase-demo.json").is_file()
    assert not (tmp_workspace / "reports" / "composite-viz").exists()


def test_frozen_registry_matches_live(tmp_workspace):
    from vivarium_workbench.lib.registry import build_registry
    freeze_build.freeze_workspace(tmp_workspace)
    live = json.loads(json.dumps(build_registry(tmp_workspace, bypass_cache=True),
                                 default=str))
    assert frozen.read_frozen(tmp_workspace, "registry") == live
    from vivarium_workbench.lib.data_sources import enumerate_data_sources
    live_ds = json.loads(json.dumps(enumerate_data_sources(tmp_workspace, True),
                                    default=str))
    assert frozen.read_frozen(tmp_workspace, "data-sources") == live_ds


def test_freeze_payloads_are_allow_nan_false_safe(tmp_workspace):
    freeze_build.freeze_workspace(tmp_workspace)
    for f in (tmp_workspace / "reports").rglob("*.json"):
        json.dumps(json.loads(f.read_text()), allow_nan=False)


def test_drift_manifest_stable_and_sensitive(tmp_workspace):
    m1 = freeze_build.drift_manifest(tmp_workspace)
    (tmp_workspace / "README.md").write_text("irrelevant change")
    assert freeze_build.drift_manifest(tmp_workspace)["composites_hash"] == m1["composites_hash"]
    spec = _spec(tmp_workspace)
    spec.write_text(spec.read_text() + "\n# edit\n")
    assert freeze_build.drift_manifest(tmp_workspace)["composites_hash"] != m1["composites_hash"]


def test_check_drift(tmp_workspace):
    assert freeze_build.check_drift(tmp_workspace)[0] is False  # nothing frozen
    freeze_build.freeze_workspace(tmp_workspace)
    assert freeze_build.check_drift(tmp_workspace)[0] is True
    spec = _spec(tmp_workspace)
    spec.write_text(spec.read_text() + "\n# edit\n")
    assert freeze_build.check_drift(tmp_workspace)[0] is False


def test_manifest_has_no_git_tree(tmp_workspace):
    assert set(freeze_build.drift_manifest(tmp_workspace)) == {"composites_hash", "tool_version"}


def test_drift_stable_across_freeze_commit_and_sensitive_to_py(tmp_workspace):
    import subprocess

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_workspace), "-c", "user.email=t@t",
                        "-c", "user.name=t", *a], check=True, capture_output=True)
    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "ws")
    freeze_build.freeze_workspace(tmp_workspace)
    git("add", "-A")
    git("commit", "-q", "-m", "freeze")
    assert freeze_build.check_drift(tmp_workspace)[0] is True
    spec = _spec(tmp_workspace)
    spec.write_text(spec.read_text() + "\n# edit\n")
    assert freeze_build.check_drift(tmp_workspace)[0] is False
    git("checkout", "--", str(spec))
    assert freeze_build.check_drift(tmp_workspace)[0] is True
    gen = next((tmp_workspace / "pbg_ws_increase_demo" / "composites").glob("*.py"))
    gen.write_text(gen.read_text() + "\n# edit\n")
    assert freeze_build.check_drift(tmp_workspace)[0] is False
