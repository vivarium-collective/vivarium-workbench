"""v3-native Study run handlers — run baseline / variant into the Study's runs.db."""
import sqlite3
import yaml
import pytest


# ---------------------------------------------------------------------------
# SP-A: remote-build workspace → 409 guard
# ---------------------------------------------------------------------------

@pytest.mark.plugin
def test_study_run_baseline_on_remote_build_409(tmp_path, monkeypatch):
    """A workspace stamped with .viv-build.json is a remote build; study runs
    must return 409 (RunTargetUnavailable) rather than attempting a local
    subprocess. This test exercises the invoke_run seam added in SP-A."""
    from vivarium_workbench.lib import study_runs
    # minimal study with a baseline composite under a remote-build workspace
    (tmp_path / ".viv-build.json").write_text("{}")
    sd = tmp_path / "studies" / "demo"; sd.mkdir(parents=True)
    (sd / "study.yaml").write_text("name: demo\nbaseline:\n  - {name: core, composite: pkg.composites.cell}\n")
    body, status = study_runs.run_study_baseline(tmp_path, {"study": "demo"})
    assert status == 409


@pytest.mark.plugin
def test_study_run_baseline_on_pinned_deployment_409(tmp_path, monkeypatch):
    """Item 18, the confirmed real bug (backlog items 18/20, 2026-08-04): a
    deployment-wide pin (VIVARIUM_WORKBENCH_REMOTE_PINNED) with NO
    .viv-build.json in this workspace must ALSO return 409 rather than
    silently running the baseline on this pod's own local subprocess. Before
    this fix, run_study_baseline only ever checked run_target_for's
    .viv-build.json — the Composites tab's composite_test_run() already
    checked remote_pinned.is_pinned_enabled() directly, so the two run
    entrypoints disagreed on the exact same deployment. Mirrors
    test_study_run_baseline_on_remote_build_409 but for the pin condition."""
    from vivarium_workbench_sms import remote_pinned
    from vivarium_workbench.lib import study_runs
    assert not (tmp_path / ".viv-build.json").exists()  # the pin alone must be sufficient
    monkeypatch.setattr(remote_pinned, "is_pinned_enabled", lambda: True)
    sd = tmp_path / "studies" / "demo"; sd.mkdir(parents=True)
    (sd / "study.yaml").write_text("name: demo\nbaseline:\n  - {name: core, composite: pkg.composites.cell}\n")
    body, status = study_runs.run_study_baseline(tmp_path, {"study": "demo"})
    assert status == 409


@pytest.mark.plugin
def test_study_run_baseline_pinned_deployment_409_over_real_http(
    tmp_path, inproc_client, monkeypatch
):
    """End-to-end proof of the item-18 fix over the REAL server (no in-process
    monkeypatching of the function under test): a spawned dashboard subprocess
    with VIVARIUM_WORKBENCH_REMOTE_PINNED=1 in its OWN environment must answer
    POST /api/study-run-baseline with a real 409 JSON response, not silently
    run the composite locally and return 200 -- exercising the real FastAPI
    route (api/app.py), the real CSRF/origin guard, and the real
    lib.backends.resolve_run_target env-var resolution together, not just
    the lib function called directly."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: pinned-http-ws\n")
    (ws / ".pbg").mkdir()
    sd = ws / "studies" / "demo"; sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(
        "name: demo\nbaseline:\n  - {name: core, composite: pkg.composites.cell}\n")
    assert not (ws / ".viv-build.json").exists()  # the pin alone must be sufficient

    monkeypatch.setenv("VIVARIUM_WORKBENCH_REMOTE_PINNED", "1")
    monkeypatch.setenv(
        "VIVARIUM_WORKBENCH_REMOTE_REPO_URL",
        "https://github.com/vivarium-collective/v2ecoli",
    )
    client = inproc_client(ws)
    res = client.post("/api/study-run-baseline", json={"study": "demo"})
    assert res.status_code == 409, res.text
    # item 83: this exact scenario (default baseline entry, deployment target)
    # now attempts REAL delegation to remote_run_submit first (the proven
    # dispatch mechanism); with no sms-api reachable that resolution degrades
    # cleanly to this specific error rather than the old generic
    # launch_into_study 409. Still never falls through to a local subprocess
    # (the property this test exists to prove).
    #
    # "No sms-api reachable" is GUARANTEED by conftest's
    # _isolate_viva_api_base, not assumed. This comment used to assert it as a
    # fact about the subprocess; it was really a fact about CI. On a laptop
    # with the dev SSM tunnel up, _sms_api_base()'s localhost:8080 default IS
    # that tunnel, the spawned server resolved a real simulator from the live
    # deployment, and this line failed with a 400 from a stage it never meant
    # to reach.
    assert "no remote build resolved" in res.json().get("error", "").lower()


def test_study_run_baseline_local_unaffected_over_real_http(
    tmp_path, inproc_client, monkeypatch
):
    """Regression companion to the pinned test above: with pinned mode OFF
    (plain local dev, the common case), the real server must still run the
    dry-run path successfully — item 18's fix must not change local-only
    behavior at all. Uses dry_run=True so no real composite/subprocess is
    needed (mirrors the existing dry-run guard tests)."""
    monkeypatch.delenv("VIVARIUM_WORKBENCH_REMOTE_PINNED", raising=False)
    monkeypatch.delenv("VIVARIUM_DASHBOARD_REMOTE_PINNED", raising=False)
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text("name: local-http-ws\n")
    (ws / ".pbg").mkdir()
    sd = ws / "studies" / "demo"; sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(
        "name: demo\nbaseline:\n  - {name: core, composite: pkg.composites.cell}\n")
    client = inproc_client(ws)
    res = client.post(
        "/api/study-run-baseline", json={"study": "demo", "dry_run": True})
    assert res.status_code == 200, res.text
    assert res.json().get("dry_run") is True


# ---------------------------------------------------------------------------
# item 83: default-baseline deployment dispatch now delegates to the ONE
# proven, real remote-dispatch mechanism (the SMS submit) instead of an
# unconditional 409 — the confirmed real bug found live during item 80's
# UI-dispatch walkthrough (study_runs.py resolved the deployment target
# correctly via resolve_run_target, then refused to act on it in every
# branch). Scoped narrowly to what that submit actually supports: the
# study's DEFAULT baseline entry, real (non-dry-run) dispatch — see
# study_runs.run_study_baseline's own inline comment for why a non-default
# ?composite= override and dry_run both still fall through to the pre-
# existing 409 unchanged.
#
# Step P2 Builds B3: the dispatch is the selected backend's ``builds.run_study``
# (SMS: ``sms_legacy.SmsLegacyBuilds``), reached through ``backends.active``.
# The pin is turned on through ``remote_pinned.is_pinned_enabled`` (what
# ``SmsProvider.select`` reads), and the submit is faked at
# ``sms_legacy.submit_tail``, which ``run_study`` calls.
# ---------------------------------------------------------------------------

def _pinned_on(monkeypatch, simulator_id):
    """SMS selected by its pin, and the build it resolves; returns what reaches the SMS submit."""
    from vivarium_workbench_sms import remote_pinned, sms_legacy

    monkeypatch.setattr(remote_pinned, "is_pinned_enabled", lambda: True)
    monkeypatch.setattr(remote_pinned, "resolve_pinned_simulator_id", lambda client, ws_root: simulator_id)
    captured: list = []

    def fake_submit(ws_root, body):
        captured.append(body)
        return {"simulation_id": 999, "phase": "running"}, 202

    monkeypatch.setattr(sms_legacy, "submit_tail", fake_submit)
    return captured


@pytest.mark.plugin
def test_study_run_baseline_on_deployment_delegates_to_the_sms_submit(tmp_path, monkeypatch):
    """The real, positive case: pinned deployment + a resolvable build +
    the study's default baseline entry → a REAL call into the SMS submit,
    not a 409. Faking the submit itself (not the sms-api boundary it
    calls) proves the delegation wiring — its own internal behavior is
    independently covered by test_remote_run_views_lib.py."""
    from vivarium_workbench.lib import study_runs

    captured = _pinned_on(monkeypatch, 75)
    sd = tmp_path / "studies" / "demo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(
        "name: demo\nbaseline:\n  - {name: core, composite: pkg.composites.cell, "
        "params: {n_seeds: 1000, n_generations: 10}}\n"
    )
    body, status = study_runs.run_study_baseline(tmp_path, {"study": "demo"})
    assert status == 202
    assert body == {"simulation_id": 999, "phase": "running"}
    assert captured == [{
        "study": "demo",
        "simulator_id": 75,
        "num_generations": 10,
        "num_seeds": 1000,
        "run_parca": True,
        "extra_params": None,
    }]


@pytest.mark.plugin
def test_study_run_baseline_on_deployment_forwards_extra_composite_params(tmp_path, monkeypatch):
    """Backlog items 86/88: any baseline param beyond n_seeds/n_generations rides through
    to the SMS submit as a generic extra_params dict, keyed by whatever the composite
    itself declares — never silently dropped, never inspected by name here."""
    from vivarium_workbench.lib import study_runs

    captured = _pinned_on(monkeypatch, 75)
    sd = tmp_path / "studies" / "demo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(
        "name: demo\nbaseline:\n  - {name: core, composite: pkg.composites.cell, "
        "params: {n_seeds: 4, n_generations: 2, custom_composite_knob: {nested: true}}}\n"
    )
    body, status = study_runs.run_study_baseline(tmp_path, {"study": "demo"})
    assert status == 202
    assert body == {"simulation_id": 999, "phase": "running"}
    assert captured[0]["extra_params"] == {"custom_composite_knob": {"nested": True}}
    # n_seeds/n_generations are never duplicated into extra_params
    assert "n_seeds" not in captured[0]["extra_params"]
    assert "n_generations" not in captured[0]["extra_params"]


_TWO_ENTRIES = (
    "name: demo\nbaseline:\n"
    "  - {name: core, composite: pkg.composites.cell, params: {n_seeds: 1, n_generations: 1}}\n"
    "  - {name: alt, composite: pkg.composites.alt, params: {n_seeds: 1, n_generations: 1}}\n"
)


@pytest.mark.plugin
def test_study_run_baseline_explicit_composite_on_deployment_still_409s(tmp_path, monkeypatch):
    """A build has no way to select a specific composite — it runs whatever
    the pinned simulator's own build contains. An explicit non-default
    ?composite= override on a deployment target must NOT silently delegate
    (which would run the wrong composite); it keeps the existing, honest 409
    instead. The positive control below proves the patched submit IS on this
    path for the default entry, so this patch cannot go silently dead."""
    from vivarium_workbench.lib import study_runs
    from vivarium_workbench_sms import sms_legacy

    _pinned_on(monkeypatch, 75)

    def fail_if_called(*a, **k):
        raise AssertionError("the SMS submit must not be called for a non-default composite")

    monkeypatch.setattr(sms_legacy, "submit_tail", fail_if_called)

    sd = tmp_path / "studies" / "demo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(_TWO_ENTRIES)
    body, status = study_runs.run_study_baseline(
        tmp_path, {"study": "demo", "composite": "alt"})
    assert status == 409


@pytest.mark.plugin
def test_study_run_baseline_default_entry_reaches_the_patched_submit(tmp_path, monkeypatch):
    """Positive control for the test above: the same setup (pin on, two entries) with the default entry reaches
    ``sms_legacy.submit_tail``."""
    from vivarium_workbench.lib import study_runs

    captured = _pinned_on(monkeypatch, 75)
    sd = tmp_path / "studies" / "demo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(_TWO_ENTRIES)
    body, status = study_runs.run_study_baseline(tmp_path, {"study": "demo"})
    assert status == 202
    assert [c["simulator_id"] for c in captured] == [75]


@pytest.mark.plugin
def test_study_run_baseline_deployment_no_resolvable_build_409s_cleanly(tmp_path, monkeypatch):
    """resolve_pinned_simulator_id returning None (pinned mode off, or no
    build exists yet) must degrade to a clear 409, not an unhandled
    exception — this is the exact path test_study_run_baseline_pinned_
    deployment_409_over_real_http exercises end to end via the real
    (unreachable-in-tests) sms-api boundary."""
    from vivarium_workbench.lib import study_runs

    captured = _pinned_on(monkeypatch, None)
    sd = tmp_path / "studies" / "demo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(
        "name: demo\nbaseline:\n  - {name: core, composite: pkg.composites.cell, "
        "params: {n_seeds: 1, n_generations: 1}}\n"
    )
    body, status = study_runs.run_study_baseline(tmp_path, {"study": "demo"})
    assert status == 409
    assert "no remote build resolved" in body["error"].lower()
    assert captured == []


@pytest.fixture
def _study_ws(tmp_path, monkeypatch):
    """Workspace with one v3 study whose baseline is a real viva-munk composite."""
    from vivarium_workbench.lib import _root
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "workspace.yaml").write_text(
        'schema_version: 2\nname: viva-munk\ncreated: "2026-05-14"\n'
        'plugin_version: 0.6.1\npackage_path: multi_cell\n'
    )
    sd = ws / "studies" / "s1"
    (sd / "composites").mkdir(parents=True)
    (sd / "viz").mkdir()
    (sd / "study.yaml").write_text(yaml.safe_dump({
        "schema_version": 3, "name": "s1", "created": "2026-05-14",
        "status": "ran", "objective": "",
        "baseline": [
            {"name": "core",
             "composite": "multi_cell.composites.chemotaxis",
             "params": {"n_steps": 2}},
        ],
        "variants": [
            {"name": "fast", "base_composite": "core",
             "parameter_overrides": {"n_steps": 3}},
        ],
        "runs": [], "visualizations": [], "comparisons": [],
        "conclusion": None, "parent_studies": [], "interventions": [],
    }))
    _root.set_workspace_root(ws)
    return ws


@pytest.mark.xfail(
    reason="needs multi_cell.composites.chemotaxis registered in the test env "
           "(currently 400s with 'composite not found in registry or file-discovery "
           "index'). Either install the multi_cell package alongside this test or "
           "rewrite the fixture to use a composite that ships with the dashboard "
           "self-tests.",
    strict=False,
)
def test_run_baseline_persists_to_runs_db_canonical(_study_ws):
    """F2: runs.db is the canonical source of truth — the runs_meta row
    holds the full record (params, started_at, completed_at, etc.). The
    dashboard no longer ALSO appends to study.yaml.runs[]; that field
    stays untouched. See _count_runs_for_study for how the read side now
    merges runs.db + spec.runs for back-compat counts."""
    from vivarium_workbench.lib.study_runs import run_study_baseline as _post_study_run_baseline_for_test
    resp, code = _post_study_run_baseline_for_test(_study_ws, {"study": "s1", "steps": 2})
    assert code == 200, resp

    # Canonical: runs_meta row exists with the right run_id and sim_name.
    db = _study_ws / "studies" / "s1" / "runs.db"
    conn = sqlite3.connect(str(db))
    rows = conn.execute(
        "SELECT run_id, sim_name FROM runs_meta"
    ).fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0][0] == resp["simulation_id"]

    # F2 contract: study.yaml.runs[] is NOT appended to. The runs.db row
    # is the canonical record; duplicating into yaml lets the two drift.
    spec = yaml.safe_load((_study_ws / "studies" / "s1" / "study.yaml").read_text())
    assert spec.get("runs", []) == [], (
        f"F2: study.yaml.runs[] must not grow on run; got {spec.get('runs')}"
    )


def test_run_baseline_missing_study(_study_ws):
    from vivarium_workbench.lib.study_runs import run_study_baseline as _post_study_run_baseline_for_test
    resp, code = _post_study_run_baseline_for_test(_study_ws, {"study": "nope"})
    assert code == 404


@pytest.mark.xfail(
    reason="needs multi_cell.composites.chemotaxis registered in the test env "
           "(same fixture limitation as test_run_baseline_persists_to_runs_db_canonical).",
    strict=False,
)
def test_run_variant_layers_overrides(_study_ws):
    """F2: variant run lands in runs_meta with the variant name as sim_name
    (params_json captures the override). study.yaml.runs[] is NOT appended."""
    from vivarium_workbench.lib.study_runs import run_study_variant as _post_study_run_variant_for_test
    resp, code = _post_study_run_variant_for_test(
        _study_ws, {"study": "s1", "variant": "fast"})
    assert code == 200, resp

    # Canonical: runs_meta row carries variant identity via sim_name + label.
    db = _study_ws / "studies" / "s1" / "runs.db"
    conn = sqlite3.connect(str(db))
    rows = conn.execute(
        "SELECT run_id, sim_name, label FROM runs_meta"
    ).fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0][0] == resp["simulation_id"]
    assert rows[0][1] == "fast"  # sim_name
    assert rows[0][2] == "fast"  # label

    # F2 contract: yaml stays clean.
    spec = yaml.safe_load((_study_ws / "studies" / "s1" / "study.yaml").read_text())
    assert spec.get("runs", []) == []


def test_run_variant_unknown_variant(_study_ws):
    from vivarium_workbench.lib.study_runs import run_study_variant as _post_study_run_variant_for_test
    resp, code = _post_study_run_variant_for_test(
        _study_ws, {"study": "s1", "variant": "ghost"})
    assert code == 404


def _seed_run(study_ws, run_id, variant=None):
    """Helper: put one run row in the Study's runs.db + study.yaml."""
    import sqlite3
    from vivarium_workbench.lib.composite_runs import connect
    sd = study_ws / "studies" / "s1"
    db = sd / "runs.db"
    conn = connect(db)
    conn.execute(
        "INSERT INTO runs_meta (run_id, spec_id, label, params_json, "
        "started_at, status) VALUES (?,?,?,?,?,?)",
        (run_id, "pkg.foo", "lbl", "{}", 1.0, "completed"),
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS history (simulation_id TEXT, step INTEGER, "
        "global_time REAL, state TEXT, PRIMARY KEY (simulation_id, step))"
    )
    conn.execute("INSERT INTO history VALUES (?,?,?,?)", (run_id, 0, 0.0, "{}"))
    conn.commit()
    conn.close()
    sf = sd / "study.yaml"
    spec = yaml.safe_load(sf.read_text())
    spec.setdefault("runs", []).append(
        {"run_id": run_id, "variant": variant, "label": "lbl", "status": "completed"})
    sf.write_text(yaml.safe_dump(spec, sort_keys=False))


def test_run_delete_removes_from_db_and_yaml(_study_ws):
    from vivarium_workbench.lib.study_crud_mutations import study_run_delete as _post_study_run_delete_for_test
    _seed_run(_study_ws, "r1")
    _seed_run(_study_ws, "r2")
    resp, code = _post_study_run_delete_for_test(
        _study_ws, {"study": "s1", "run_id": "r1"})
    assert code == 200
    import sqlite3
    conn = sqlite3.connect(str(_study_ws / "studies" / "s1" / "runs.db"))
    meta_ids = [r[0] for r in conn.execute("SELECT run_id FROM runs_meta")]
    hist_ids = [r[0] for r in conn.execute("SELECT DISTINCT simulation_id FROM history")]
    conn.close()
    assert meta_ids == ["r2"]
    assert hist_ids == ["r2"]
    spec = yaml.safe_load((_study_ws / "studies" / "s1" / "study.yaml").read_text())
    assert [r["run_id"] for r in spec["runs"]] == ["r2"]


def test_runs_clear_empties_everything(_study_ws):
    from vivarium_workbench.lib.study_crud_mutations import study_runs_clear as _post_study_runs_clear_for_test
    _seed_run(_study_ws, "r1")
    _seed_run(_study_ws, "r2")
    resp, code = _post_study_runs_clear_for_test(_study_ws, {"study": "s1"})
    assert code == 200
    import sqlite3
    conn = sqlite3.connect(str(_study_ws / "studies" / "s1" / "runs.db"))
    n_meta = conn.execute("SELECT COUNT(*) FROM runs_meta").fetchone()[0]
    n_hist = conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
    conn.close()
    assert n_meta == 0 and n_hist == 0
    spec = yaml.safe_load((_study_ws / "studies" / "s1" / "study.yaml").read_text())
    assert spec["runs"] == []


def test_run_delete_missing_study(_study_ws):
    from vivarium_workbench.lib.study_crud_mutations import study_run_delete as _post_study_run_delete_for_test
    resp, code = _post_study_run_delete_for_test(_study_ws, {"study": "nope", "run_id": "r1"})
    assert code == 404


def test_run_baseline_with_explicit_composite_404s_unknown_name(_study_ws):
    """Body's `composite` selects a baseline entry by name; unknown → 404."""
    from vivarium_workbench.lib.study_runs import run_study_baseline as _post_study_run_baseline_for_test
    resp, code = _post_study_run_baseline_for_test(
        _study_ws, {"study": "s1", "composite": "no-such-name"})
    assert code == 404
    assert "composite" in resp.get("error", "").lower()


def test_run_baseline_no_baseline_400s():
    """Empty baseline list → 400 with 'no baseline' error."""
    import tempfile
    from pathlib import Path
    from vivarium_workbench.lib.study_runs import run_study_baseline as _post_study_run_baseline_for_test
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        (ws / "workspace.yaml").write_text(
            'schema_version: 2\nname: t\ncreated: "2026-05-14"\n'
            'plugin_version: 0.6.1\npackage_path: t\n'
        )
        sd = ws / "studies" / "empty"
        sd.mkdir(parents=True)
        (sd / "study.yaml").write_text(yaml.safe_dump({
            "schema_version": 3, "name": "empty",
            "baseline": [], "variants": [],
            "runs": [], "visualizations": [],
        }))
        resp, code = _post_study_run_baseline_for_test(ws, {"study": "empty"})
        assert code == 400
        assert "baseline" in resp.get("error", "").lower()


def test_run_variant_layers_v3_overrides():
    """A v3 variant with base_composite + parameter_overrides resolves and layers."""
    import tempfile
    from pathlib import Path
    from vivarium_workbench.lib.study_runs import run_study_variant as _post_study_run_variant_for_test
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        (ws / "workspace.yaml").write_text(
            'schema_version: 2\nname: t\ncreated: "2026-05-14"\n'
            'plugin_version: 0.6.1\npackage_path: nopkg\n'
        )
        sd = ws / "studies" / "s2"
        sd.mkdir(parents=True)
        (sd / "study.yaml").write_text(yaml.safe_dump({
            "schema_version": 3, "name": "s2",
            "baseline": [
                {"name": "core",
                 "composite": "nopkg.composites.missing",
                 "params": {"k": 1, "n_steps": 2}},
            ],
            "variants": [
                {"name": "fast", "base_composite": "core",
                 "parameter_overrides": {"k": 2, "n_steps": 3}},
            ],
            "runs": [], "visualizations": [], "interventions": [],
        }))
        resp, code = _post_study_run_variant_for_test(
            ws, {"study": "s2", "variant": "fast"})
        # Composite is missing in this fake pkg → expect 400 from
        # _resolve_study_baseline_state, NOT a 400 about base_composite shape.
        assert code == 400
        err = resp.get("error", "")
        assert "base_composite" not in err.lower()
        assert "no baseline" not in err.lower()


def test_run_variant_unknown_base_composite_404s():
    """Variant referencing a non-existent baseline name → 404."""
    import tempfile
    from pathlib import Path
    from vivarium_workbench.lib.study_runs import run_study_variant as _post_study_run_variant_for_test
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        (ws / "workspace.yaml").write_text(
            'schema_version: 2\nname: t\ncreated: "2026-05-14"\n'
            'plugin_version: 0.6.1\npackage_path: nopkg\n'
        )
        sd = ws / "studies" / "s3"
        sd.mkdir(parents=True)
        (sd / "study.yaml").write_text(yaml.safe_dump({
            "schema_version": 3, "name": "s3",
            "baseline": [{"name": "core", "composite": "nopkg.x", "params": {}}],
            "variants": [{"name": "dangling", "base_composite": "ghost",
                          "parameter_overrides": {}}],
            "runs": [], "visualizations": [],
        }))
        resp, code = _post_study_run_variant_for_test(
            ws, {"study": "s3", "variant": "dangling"})
        assert code == 404
        assert "base_composite" in resp.get("error", "").lower()


# ----------------------------------------------------------------------------
# F2 — _count_runs_for_study (canonical reader; merges runs.db + spec.runs)
# ----------------------------------------------------------------------------


def test_count_runs_for_study_reads_runs_db_first(tmp_path, monkeypatch):
    """The canonical source is runs.db; spec.runs is a back-compat fallback.
    When runs.db has more rows than spec.runs, the higher count wins —
    F2's whole point is that runs landing via pbg_runner (or any future
    CLI runner) show up without a corresponding study.yaml entry."""
    from vivarium_workbench.lib.investigations_index import _count_runs_for_study
    from vivarium_workbench.lib.composite_runs import connect

    ws = tmp_path / "ws"
    sd = ws / "studies" / "demo"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({
        "schema_version": 3, "name": "demo",
        "baseline": [{"name": "b1", "composite": "pkg.x"}],
        # No runs: entry — workspace post-F2 doesn't populate this.
    }))
    conn = connect(sd / "runs.db")
    for rid in ("r1", "r2", "r3"):
        conn.execute(
            "INSERT INTO runs_meta (run_id, spec_id, started_at, status, sim_name) "
            "VALUES (?, 'pkg.x', 1.0, 'completed', ?)", (rid, rid),
        )
    conn.commit()
    conn.close()

    spec = yaml.safe_load((sd / "study.yaml").read_text())
    assert _count_runs_for_study(ws, "demo", spec) == 3


def test_count_runs_for_study_fallback_to_spec_runs(tmp_path, monkeypatch):
    """Legacy v3 spec with historical runs[] entries and no runs.db —
    the count still reflects the legacy entries. This keeps the Studies
    tab honest when migrating a workspace that has yaml-only run records."""
    from vivarium_workbench.lib.investigations_index import _count_runs_for_study
    ws = tmp_path / "ws"
    sd = ws / "studies" / "legacy"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({
        "schema_version": 3, "name": "legacy",
        "baseline": [{"name": "b1", "composite": "pkg.x"}],
        "runs": [
            {"run_id": "old-1", "status": "completed"},
            {"run_id": "old-2", "status": "completed"},
        ],
    }))
    # No runs.db file on disk.
    spec = yaml.safe_load((sd / "study.yaml").read_text())
    assert _count_runs_for_study(ws, "legacy", spec) == 2


def test_count_runs_for_study_zero_when_neither(tmp_path, monkeypatch):
    """No runs.db and no spec.runs → 0. Doesn't crash on missing study dir."""
    from vivarium_workbench.lib.investigations_index import _count_runs_for_study
    ws = tmp_path / "ws"
    sd = ws / "studies" / "empty"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({
        "schema_version": 3, "name": "empty",
        "baseline": [{"name": "b1", "composite": "pkg.x"}],
    }))
    spec = yaml.safe_load((sd / "study.yaml").read_text())
    assert _count_runs_for_study(ws, "empty", spec) == 0


def test_count_runs_for_study_takes_max_when_both_present(tmp_path, monkeypatch):
    """During a workspace's migration window both sources may coexist with
    overlapping run_ids. The helper returns the larger count so the
    dashboard never undercounts. (Exact dedupe by run_id is overkill here;
    counts are display-only.)"""
    from vivarium_workbench.lib.investigations_index import _count_runs_for_study
    from vivarium_workbench.lib.composite_runs import connect

    ws = tmp_path / "ws"
    sd = ws / "studies" / "mixed"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({
        "schema_version": 3, "name": "mixed",
        "baseline": [{"name": "b1", "composite": "pkg.x"}],
        "runs": [
            {"run_id": "a", "status": "completed"},
            {"run_id": "b", "status": "completed"},
            {"run_id": "c", "status": "completed"},
        ],
    }))
    conn = connect(sd / "runs.db")
    # Only 2 in db; legacy yaml has 3. Helper returns max(2, 3) = 3.
    for rid in ("a", "b"):
        conn.execute(
            "INSERT INTO runs_meta (run_id, spec_id, started_at, status, sim_name) "
            "VALUES (?, 'pkg.x', 1.0, 'completed', ?)", (rid, rid),
        )
    conn.commit()
    conn.close()

    spec = yaml.safe_load((sd / "study.yaml").read_text())
    assert _count_runs_for_study(ws, "mixed", spec) == 3


# ---------------------------------------------------------------------------
# CLI usability: the workspace package must be importable on the CLI run path
# (serve / the viva-local connector prepend it; `vwb run study` did not, so a
# local-init starter failed with "No module named pbg_smoke").
# ---------------------------------------------------------------------------
def test_run_study_baseline_puts_workspace_on_sys_path(tmp_path):
    import sys
    from vivarium_workbench.lib import study_runs
    ws = str(tmp_path)
    assert ws not in sys.path
    try:
        out, code = study_runs.run_study_baseline(tmp_path, {})  # empty body: early-returns after the path insert
        assert code == 400 and "missing study" in out["error"]
        assert ws in sys.path
    finally:
        while ws in sys.path:
            sys.path.remove(ws)


def test_run_study_variant_puts_workspace_on_sys_path(tmp_path):
    import sys
    from vivarium_workbench.lib import study_runs
    ws = str(tmp_path)
    assert ws not in sys.path
    try:
        out, code = study_runs.run_study_variant(tmp_path, {})
        assert code == 400 and "missing study or variant" in out["error"]
        assert ws in sys.path
    finally:
        while ws in sys.path:
            sys.path.remove(ws)
