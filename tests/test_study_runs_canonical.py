"""Canonical-runs executor — ``study_runs.run_study_canonical`` + its routing.

A study can declare a bespoke runner as its DEFAULT run
(``canonical_runs: [{name, script, args, label, default: true}]``). These tests
pin: (a) a study with a default canonical entry runs the script instead of the
generic 400, (b) args + label thread through, (c) the script path is sandboxed
by ``path_safety`` (a ``../escape`` script is refused), (d) the recorded run is
then found by ``mcp_study.tool_study_results`` (via the #1926 zarr fallback).

The fixture runner is pure-stdlib (no workspace package / framework imports) so
the suite is hermetic: ``env_resolver`` falls back to the test interpreter when
the synthetic workspace has no ``.venv``.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest


# A tiny, dependency-free canonical runner: writes a known marker file carrying
# its argv, plus a minimal ``runs.<slug>-reproduce.zarr`` store directory.
_FIXTURE_RUNNER = textwrap.dedent(
    """
    import json, os, sys
    slug = sys.argv[1] if len(sys.argv) > 1 else "demo"
    study_dir = os.path.join("studies", slug)
    charts = os.path.join(study_dir, "charts")
    os.makedirs(charts, exist_ok=True)
    with open(os.path.join(charts, "ran.json"), "w", encoding="utf-8") as f:
        json.dump({"argv": sys.argv[1:], "cwd": os.getcwd()}, f)
    store = os.path.join(study_dir, "runs.%s-reproduce.zarr" % slug)
    os.makedirs(store, exist_ok=True)
    with open(os.path.join(store, ".zgroup"), "w", encoding="utf-8") as f:
        f.write('{"zarr_format": 2}')
    print("fixture runner ok")
    """
).lstrip()


def _make_workspace(tmp_path: Path, *, script_rel="runners/run_study.py",
                    args=None, default=True, label="reproduce figures",
                    write_runner=True, runner_body=_FIXTURE_RUNNER) -> Path:
    ws = tmp_path / "ws"
    (ws / ".pbg").mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: demo-ws\n", encoding="utf-8")
    if write_runner:
        runner = ws / script_rel
        runner.parent.mkdir(parents=True, exist_ok=True)
        runner.write_text(runner_body, encoding="utf-8")
    sd = ws / "studies" / "demo"
    sd.mkdir(parents=True)
    entry = {
        "name": "reproduce",
        "script": script_rel,
        "args": args if args is not None else ["demo", "5"],
        "label": label,
    }
    if default:
        entry["default"] = True
    import yaml
    spec = {
        "schema_version": 3,
        "name": "demo",
        "baseline": [{"name": "baseline", "composite": "pkg.composites.cell"}],
        "canonical_runs": [entry],
    }
    (sd / "study.yaml").write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    return ws


# ---------------------------------------------------------------------------
# (a) a default canonical_runs study runs the script instead of 400-ing
# ---------------------------------------------------------------------------
@pytest.mark.plugin
def test_default_canonical_runs_instead_of_400(tmp_path):
    from vivarium_workbench.lib import study_runs
    ws = _make_workspace(tmp_path)
    body, status = study_runs.run_study_baseline(ws, {"study": "demo"})
    assert status == 200, body
    assert body.get("canonical") is True
    assert body.get("simulation_id") == "demo-reproduce"
    # The script actually ran and produced its artifact.
    ran = ws / "studies" / "demo" / "charts" / "ran.json"
    assert ran.is_file()


# ---------------------------------------------------------------------------
# (b) args + label thread through to the script and the recorded run
# ---------------------------------------------------------------------------
@pytest.mark.plugin
def test_args_and_label_thread_through(tmp_path):
    import json
    from vivarium_workbench.lib import study_runs
    from viva_core import run_log
    ws = _make_workspace(tmp_path, args=["demo", "42", "--flag"], label="my label")
    body, status = study_runs.run_study_canonical(ws, {"study": "demo"})
    assert status == 200, body
    # Args reach the script as positional argv (no shell).
    ran = json.loads((ws / "studies" / "demo" / "charts" / "ran.json").read_text())
    assert ran["argv"] == ["demo", "42", "--flag"]
    # cwd was the workspace.
    assert Path(ran["cwd"]).resolve() == ws.resolve()
    # Label threads onto the response and the run-registry event.
    assert body.get("label") == "my label"
    folded = run_log.fold_runs_jsonl(ws)
    assert "demo-reproduce" in folded
    rec = folded["demo-reproduce"]
    assert rec.get("label") == "my label"
    assert rec.get("status") == "completed"
    assert rec.get("origin") == "canonical"
    assert rec.get("store_path", "").endswith("runs.demo-reproduce.zarr")


# ---------------------------------------------------------------------------
# (c) the script path is sandboxed by path_safety
# ---------------------------------------------------------------------------
@pytest.mark.plugin
def test_script_path_traversal_refused(tmp_path):
    from vivarium_workbench.lib import study_runs
    # Plant an escape target OUTSIDE the workspace it must never run.
    (tmp_path / "escape.py").write_text("open('/tmp/pwned','w').close()\n", encoding="utf-8")
    ws = _make_workspace(tmp_path, script_rel="../escape.py", write_runner=False)
    body, status = study_runs.run_study_canonical(ws, {"study": "demo"})
    assert status == 400, body
    assert "canonical_runs script" in body.get("error", "")
    # It must not have been executed.
    assert not (tmp_path / "studies").exists() or not any(
        (ws / "studies" / "demo" / "charts").glob("*")
    )


@pytest.mark.plugin
def test_absolute_script_outside_workspace_refused(tmp_path):
    from vivarium_workbench.lib import study_runs
    outside = tmp_path / "evil.py"
    outside.write_text("print('no')\n", encoding="utf-8")
    ws = _make_workspace(tmp_path, script_rel=str(outside), write_runner=False)
    body, status = study_runs.run_study_canonical(ws, {"study": "demo"})
    assert status == 400, body


# ---------------------------------------------------------------------------
# (d) the recorded run is then discoverable by tool_study_results
# ---------------------------------------------------------------------------
@pytest.mark.plugin
def test_recorded_run_found_by_tool_study_results(tmp_path):
    from vivarium_workbench.lib import mcp_study, study_runs
    ws = _make_workspace(tmp_path)
    body, status = study_runs.run_study_canonical(ws, {"study": "demo"})
    assert status == 200, body
    res = mcp_study.tool_study_results(ws, "demo")
    assert res.get("has_runs") is True
    store = mcp_study._study_run_store(ws, "demo")
    assert store is not None and str(store).endswith("runs.demo-reproduce.zarr")


# ---------------------------------------------------------------------------
# selection + opt-out behavior
# ---------------------------------------------------------------------------
@pytest.mark.plugin
def test_named_canonical_run_selection_and_404(tmp_path):
    from vivarium_workbench.lib import study_runs
    ws = _make_workspace(tmp_path)
    ok, status = study_runs.run_study_canonical(ws, {"study": "demo", "canonical_run": "reproduce"})
    assert status == 200, ok
    miss, status = study_runs.run_study_canonical(ws, {"study": "demo", "canonical_run": "nope"})
    assert status == 404, miss


@pytest.mark.plugin
def test_dry_run_previews_without_executing(tmp_path):
    from vivarium_workbench.lib import study_runs
    ws = _make_workspace(tmp_path, args=["demo", "9"])
    body, status = study_runs.run_study_canonical(ws, {"study": "demo", "dry_run": True})
    assert status == 200, body
    assert body.get("dry_run") is True
    assert body["request"]["args"] == ["demo", "9"]
    assert body["request"]["run_id"] == "demo-reproduce"
    # Nothing ran.
    assert not (ws / "studies" / "demo" / "charts" / "ran.json").exists()


@pytest.mark.plugin
def test_prefer_baseline_opts_out_of_canonical(tmp_path):
    """``prefer_baseline`` forces the generic baseline path even when a default
    canonical entry exists; the fixture's bogus baseline composite then 400s via
    the generic resolver (never routing to the canonical script)."""
    from vivarium_workbench.lib import study_runs
    ws = _make_workspace(tmp_path)
    body, status = study_runs.run_study_baseline(ws, {"study": "demo", "prefer_baseline": True})
    # Generic path reached (not the canonical 200); the canonical script never ran.
    assert status != 200 or body.get("canonical") is not True
    assert not (ws / "studies" / "demo" / "charts" / "ran.json").exists()


# ---------------------------------------------------------------------------
# HTTP route wiring + CSRF guard
# ---------------------------------------------------------------------------
@pytest.mark.plugin
def test_study_run_canonical_http_route(tmp_path, inproc_client):
    """POST /api/study-run-canonical reaches the lib function through the real
    FastAPI route + CSRF/origin middleware and runs the script."""
    ws = _make_workspace(tmp_path)
    client = inproc_client(ws)
    res = client.post("/api/study-run-canonical", json={"study": "demo"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body.get("canonical") is True
    assert body.get("simulation_id") == "demo-reproduce"
    assert (ws / "studies" / "demo" / "charts" / "ran.json").is_file()


@pytest.mark.plugin
def test_study_run_canonical_route_registered_and_run_trigger(tmp_path, inproc_client):
    """The new route is registered as a POST (so it inherits the CSRF/origin
    middleware that guards every mutating route — see test_csrf_origin_guard.py)
    AND is classed a run-trigger in the read-only deployment allowlist, so a
    read-only workbench can still launch a canonical run."""
    from vivarium_workbench.api import app as app_mod

    assert "/api/study-run-canonical" in app_mod._READONLY_ALLOWED_MUTATIONS
    ws = _make_workspace(tmp_path)
    client = inproc_client(ws)
    app = client._tc.app  # the created FastAPI app
    canonical_routes = [
        r for r in app.routes
        if getattr(r, "path", None) == "/api/study-run-canonical"
    ]
    assert canonical_routes, "route not registered"
    assert "POST" in set(canonical_routes[0].methods)


@pytest.mark.plugin
def test_study_without_canonical_runs_is_unaffected(tmp_path):
    """A study with NO canonical_runs still takes the generic baseline path."""
    import yaml
    from vivarium_workbench.lib import study_runs
    ws = tmp_path / "ws"
    (ws / ".pbg").mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: demo-ws\n", encoding="utf-8")
    sd = ws / "studies" / "demo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(
        yaml.safe_dump({"schema_version": 3, "name": "demo",
                        "baseline": [{"name": "baseline", "composite": "pkg.composites.cell"}]}),
        encoding="utf-8")
    body, status = study_runs.run_study_canonical(ws, {"study": "demo"})
    assert status == 400 and "no canonical_runs" in body.get("error", "")
