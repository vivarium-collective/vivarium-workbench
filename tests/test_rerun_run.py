import yaml

from vivarium_workbench.lib import rerun


def test_run_rerun_study_forwards_full_manifest(monkeypatch, tmp_path):
    monkeypatch.setattr(rerun, "resolve_rerun_target", lambda ws, rid: {
        "run_id": rid, "origin": "study", "study": "s1", "spec_id": "c",
        "params": {"seed": 2, "cache_dir": "out/cache"}, "n_steps": 80,
        "emitter": "parquet", "emit_paths": ["bulk"], "runtime": {"emitter": "parquet"},
        "seed": 2})
    seen = {}
    monkeypatch.setattr(rerun.study_runs, "launch_into_study",
        lambda ws, study, spec_id, params, n_steps, **k: seen.update(
            study=study, spec_id=spec_id, params=params, n_steps=n_steps, kw=k)
            or ({"run_id": "r2", "status": "running"}, 200))
    resp, status = rerun.run_rerun(tmp_path, "r1")
    assert resp["run_id"] == "r2" and resp["origin"] == "study" and resp["reran"] == "r1"
    assert seen["spec_id"] == "c" and seen["params"]["cache_dir"] == "out/cache"
    assert seen["kw"]["emitter"] == "parquet" and seen["kw"]["emit_paths"] == ["bulk"]
    assert seen["kw"]["runtime"] == {"emitter": "parquet"}
    # reproducible-rerun-spine Task 4: the ORIGINAL run's first-class seed and
    # reran_from=<original run_id> are forwarded so the new run's manifest
    # carries the same seed and its completion can be verified against r1.
    assert seen["kw"]["seed"] == 2
    assert seen["kw"]["reran_from"] == "r1"


def test_run_rerun_composite(monkeypatch, tmp_path):
    monkeypatch.setattr(rerun, "resolve_rerun_target", lambda ws, rid: {
        "run_id": rid, "origin": "composite", "study": None, "spec_id": "c.comp",
        "params": {"x": 1}, "n_steps": 5, "emitter": None, "emit_paths": ["bulk"], "runtime": None})
    seen = {}
    monkeypatch.setattr(rerun.cli_runs, "run_composite",
        lambda ws, spec_id, *, steps, params, emit_paths, detach, environment, reran_from: seen.update(
            spec_id=spec_id, params=params, emit_paths=emit_paths, detach=detach,
            environment=environment, reran_from=reran_from)
            or ({"run_id": "r3", "status": "running"}, 202))
    resp, status = rerun.run_rerun(tmp_path, "r1")
    assert resp["run_id"] == "r3" and seen["detach"] is True and seen["emit_paths"] == ["bulk"]
    assert seen["environment"] is None  # a run with no settings is reproduced with none
    assert seen["reran_from"] == "r1"  # composite-origin lineage: new run links to the original


def test_run_rerun_not_found(monkeypatch, tmp_path):
    monkeypatch.setattr(rerun, "resolve_rerun_target", lambda ws, rid: None)
    assert rerun.run_rerun(tmp_path, "x")[1] == 404


def test_rerun_investigation(monkeypatch, tmp_path):
    monkeypatch.setattr(rerun, "_investigation_studies", lambda ws, inv: ["s1", "s2"])
    launched = []
    monkeypatch.setattr(rerun.study_runs, "run_study_baseline",
        lambda ws, body: launched.append(body["study"]) or ({"run_id": "r-"+body["study"], "status": "running"}, 200))
    resp, _ = rerun.rerun_investigation(tmp_path, "inv1")
    assert launched == ["s1", "s2"] and resp["count"] == 2


def test_rerun_investigation_counts_simulation_id_as_launched(monkeypatch, tmp_path):
    # #1492: run_study_baseline returns the id as `simulation_id` (not `run_id`).
    # A successful baseline must be counted as launched, not recorded as an error.
    monkeypatch.setattr(rerun, "_investigation_studies", lambda ws, inv: ["s1", "s2"])
    monkeypatch.setattr(rerun.study_runs, "run_study_baseline",
        lambda ws, body: ({"simulation_id": "sim-" + body["study"], "status": "running"}, 200))
    resp, status = rerun.rerun_investigation(tmp_path, "inv1")
    assert status == 200
    assert resp["errors"] == []
    assert resp["count"] == 2
    assert [r["run_id"] for r in resp["launched"]] == ["sim-s1", "sim-s2"]


# ---------------------------------------------------------------------------
# reproducible-rerun-spine Task 7 — rerun_investigation executes the
# inputs.from DAG in topological order, with per-study upstream gating.
# ---------------------------------------------------------------------------

def _write_inv_yaml(ws, slug, spec):
    d = ws / "investigations" / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / "investigation.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")


def _write_study_yaml(ws, slug, *, upstream=None):
    d = ws / "studies" / slug
    d.mkdir(parents=True, exist_ok=True)
    spec = {"name": slug}
    if upstream:
        spec["inputs"] = [{"artifact": upstream, "from": upstream}]
    (d / "study.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")


def test_investigation_reruns_in_dependency_order(monkeypatch, tmp_path):
    (tmp_path / "workspace.yaml").write_text("name: t\n", encoding="utf-8")
    _write_inv_yaml(tmp_path, "inv-abc", {"name": "inv-abc", "members": ["A", "B", "C"]})
    _write_study_yaml(tmp_path, "A")
    _write_study_yaml(tmp_path, "B", upstream="A")
    _write_study_yaml(tmp_path, "C", upstream="B")

    launch_order = []
    monkeypatch.setattr(rerun.study_runs, "run_study_baseline",
        lambda ws, body: launch_order.append(body["study"]) or
            ({"run_id": "r-" + body["study"], "status": "running"}, 200))

    resp, status = rerun.rerun_investigation(tmp_path, "inv-abc")
    assert status == 200
    assert resp["order"] == ["A", "B", "C"]
    assert launch_order == ["A", "B", "C"]
    assert resp["skipped"] == []
    assert resp["count"] == 3


def test_investigation_rerun_skips_downstream_of_a_failed_upstream(monkeypatch, tmp_path):
    (tmp_path / "workspace.yaml").write_text("name: t\n", encoding="utf-8")
    _write_inv_yaml(tmp_path, "inv-abc2", {"name": "inv-abc2", "members": ["A", "B", "C"]})
    _write_study_yaml(tmp_path, "A")
    _write_study_yaml(tmp_path, "B", upstream="A")
    _write_study_yaml(tmp_path, "C", upstream="B")

    def _fake_run(ws, body):
        if body["study"] == "A":
            return {"error": "boom"}, 500
        return {"run_id": "r-" + body["study"], "status": "running"}, 200

    monkeypatch.setattr(rerun.study_runs, "run_study_baseline", _fake_run)

    resp, status = rerun.rerun_investigation(tmp_path, "inv-abc2")
    assert status == 200
    assert resp["order"] == ["A", "B", "C"]
    assert resp["launched"] == []
    assert [e["study"] for e in resp["errors"]] == ["A"]
    assert [s["study"] for s in resp["skipped"]] == ["B", "C"]
    assert resp["count"] == 0


def test_reproducing_a_compose_api_run_sends_its_settings_or_is_refused_never_run_without(tmp_path):
    """Falsified if Reproduce relaunches a run that had compose-api settings (manifest ``environment``) without them,
    as a reproduction. With no compose-api named here, the launch it makes must be the settings' refusal, not a
    local run without them. Real DB row, real ``resolve_rerun_target`` and real launch."""
    import json

    from vivarium_workbench.lib import composite_runs as cr

    (tmp_path / "workspace.yaml").write_text("name: ws\n")
    db = tmp_path / ".pbg" / "composite-runs.db"
    db.parent.mkdir(parents=True)
    conn = cr.connect(str(db))
    conn.execute("INSERT INTO runs_meta (run_id, spec_id, params_json, started_at, status, n_steps) VALUES (?,?,?,?,?,?)",
                 ("r1", "pkg.composites.x", "{}", 0.0, "completed", 5))
    settings = {"V2ECOLI_DNAA_RIDA": "1", "RIDA_RATE_MULTIPLIER": "0.5"}
    conn.execute("UPDATE runs_meta SET manifest_json=? WHERE run_id=?",
                 (json.dumps({"origin": "composite", "spec_id": "pkg.composites.x", "params": {"n_steps": 5},
                              "environment": settings}), "r1"))
    conn.commit()
    conn.close()

    assert rerun.resolve_rerun_target(tmp_path, "r1")["environment"] == settings
    resp, status = rerun.run_rerun(tmp_path, "r1")
    assert (status, resp.get("reason")) == (409, "environment-unsupported"), resp
