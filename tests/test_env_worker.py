"""M2 slice 1: the env-worker transport + lifecycle, end to end.

Spawns the real ``env_worker.py`` subprocess over a socketpair and exercises the
JSON-RPC contract (docs/env-worker-protocol.md §5-9). Runs on whatever OS the
suite runs on — so macOS locally and Linux in CI both cover the fd-passing +
framing transport (spec §2, platform support).
"""
import socket
import sys # C.M. The system needs to be checked for Windows.
from pathlib import Path

import pytest

from vivarium_workbench.lib.env_worker_client import (
    EnvWorker,
    EnvWorkerError,
    EnvWorkerUnavailable,
)


def test_initialize_handshake(tmp_path):
    with EnvWorker(tmp_path) as w:
        info = w.call("initialize")
        assert info["protocol_version"] == "1.0"
        assert info["workspace"] == str(tmp_path)
        assert "ping" in info["capabilities"]
        assert info["pid"] > 0


def test_ping(tmp_path):
    with EnvWorker(tmp_path) as w:
        r1 = w.call("ping")
        assert r1["ok"] is True
        assert r1["uptime_s"] >= 0
        # serial, multiple calls on one worker
        r2 = w.call("ping")
        assert r2["uptime_s"] >= r1["uptime_s"]


def test_unknown_method_is_structured_error(tmp_path):
    with EnvWorker(tmp_path) as w:
        with pytest.raises(EnvWorkerError) as ei:
            w.call("does_not_exist")
        assert ei.value.code == -32601
        # the worker stays alive after an error (spec §9: env error != crash)
        assert w.call("ping")["ok"] is True


def test_crash_is_reported_not_hung(tmp_path):
    w = EnvWorker(tmp_path)
    try:
        assert w.call("ping")["ok"] is True
        w._proc.kill()          # simulate a worker crash
        w._proc.wait(timeout=5)
        with pytest.raises(EnvWorkerUnavailable):
            w.call("ping")      # EOF -> unavailable, never a hang
    finally:
        w.close()


def test_close_is_clean_and_idempotent(tmp_path):
    w = EnvWorker(tmp_path)
    assert w.call("ping")["ok"] is True
    w.close()
    assert not w.alive()
    w.close()  # idempotent

# C.M.: This test only makes sense for Unix-type systems so should be skipped on Windows.
@pytest.mark.skipif(sys.platform == "win32", reason="SIGSTOP does not exist on Windows")
def test_timeout_surfaces_as_unavailable(tmp_path):
    """A worker that never replies must raise, not hang, once the timeout elapses."""
    w = EnvWorker(tmp_path, timeout=0.5)
    try:
        # Suspend the worker so it stops reading/replying, then a call must time out.
        import os
        import signal
        os.kill(w._proc.pid, signal.SIGSTOP)
        with pytest.raises(EnvWorkerUnavailable):
            w.call("ping")
        os.kill(w._proc.pid, signal.SIGCONT)
    finally:
        w._proc.kill()
        w.close()

# C.M.: The socketpair test does not apply to Windows, so the test should be skipped then.
@pytest.mark.skipif(sys.platform == "win32", reason="Windows uses the dial-back transport")
def test_transport_is_socketpair_no_filesystem(tmp_path):
    """The channel is a socketpair (spec §5) — no named UDS path to leak/limit."""
    w = EnvWorker(tmp_path)
    try:
        assert w._sock.family == socket.AF_UNIX
        assert w.call("ping")["ok"] is True
    finally:
        w.close()


# ---------------------------------------------------------------------------
# Slice 2: list_generators — the worker holds the workspace env in ITS process
# ---------------------------------------------------------------------------
def _make_ws(root, pkg, gen_name):
    """A minimal workspace whose package registers one @composite_generator."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "workspace.yaml").write_text(f"name: {pkg}\npackage_path: {pkg}\n")
    comp = root / pkg / "composites"
    comp.mkdir(parents=True)
    (root / pkg / "__init__.py").write_text("from . import composites\n")
    (comp / "__init__.py").write_text(
        "from process_bigraph.composite_generator import composite_generator\n"
        f"@composite_generator(name='{gen_name}', description='')\n"
        "def g(core=None):\n    return {}\n"
    )
    return root


def test_list_generators_finds_the_workspace_package_generator(tmp_path):
    pytest.importorskip("viva_superpowers")
    ws = _make_ws(tmp_path / "wsA", "pbg_wa", "gen_a")
    with EnvWorker(ws) as w:
        gens = w.call("list_generators")["generators"]
        assert "pbg_wa.composites.gen_a" in gens


def test_two_workers_have_isolated_registries(tmp_path):
    """The load-bearing M2 property: process isolation. Each worker holds only
    its own workspace's generators — one process cannot do this in-place."""
    pytest.importorskip("viva_superpowers")
    a = _make_ws(tmp_path / "a", "pbg_iso_a", "gen_a")
    b = _make_ws(tmp_path / "b", "pbg_iso_b", "gen_b")
    with EnvWorker(a) as wa, EnvWorker(b) as wb:
        ga = wa.call("list_generators")["generators"]
        gb = wb.call("list_generators")["generators"]
        assert "pbg_iso_a.composites.gen_a" in ga
        assert "pbg_iso_b.composites.gen_b" in gb
        assert "pbg_iso_b.composites.gen_b" not in ga   # A never sees B's env
        assert "pbg_iso_a.composites.gen_a" not in gb   # and vice versa


def test_list_generators_tolerates_a_workspace_with_no_package(tmp_path):
    pytest.importorskip("viva_superpowers")
    (tmp_path / "workspace.yaml").write_text("name: bare\n")
    with EnvWorker(tmp_path) as w:
        assert isinstance(w.call("list_generators")["generators"], list)  # no crash


# ---------------------------------------------------------------------------
# Slice 3: registry_catalog — build_core + introspection, faithful to the
# existing embedded-subprocess path in registry.build_registry.
# ---------------------------------------------------------------------------
_FIXTURE = Path(__file__).parent / "_fixtures" / "ws_increase_demo"


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_registry_catalog_matches_build_registry(monkeypatch):
    """Strong port check: the worker's registry_catalog reproduces
    build_registry's introspection (name/address/kind/source) exactly."""
    pytest.importorskip("viva_superpowers")
    from vivarium_workbench.lib import registry

    expected = registry.build_registry(_FIXTURE, bypass_cache=True)
    if expected.get("error"):
        pytest.skip(f"build_registry unavailable in this env: {expected['error']}")

    with EnvWorker(_FIXTURE) as w:
        got = w.call("registry_catalog")
    assert not got.get("error"), got.get("error")

    def _core(entries):
        # compare on the introspection fields (ignore workbench post-processing
        # like emitter is_workspace_default that build_registry adds on top).
        return sorted((p["name"], p["address"], p["kind"], p["source"])
                      for p in entries)

    assert _core(got["processes"]) == _core(expected["processes"])
    assert [t["name"] for t in got["types"]] == [t["name"] for t in expected["types"]]


# ---------------------------------------------------------------------------
# Slice: viz_classes — build_core + viz/analysis discovery in the worker,
# a faithful port of visualization_classes.list_visualization_classes.
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_viz_classes_discovers_workspace_and_default_classes():
    """The worker builds the fixture core and returns its viz classes as JSON —
    the workspace's own Demo* classes plus the viva_superpowers defaults."""
    pytest.importorskip("viva_superpowers")
    # Env-limitation guard (same as test_registry_catalog above): when the
    # fixture core can't build in this env — e.g. a workspace/optional dep is
    # absent on the CI runner — the worker returns only the injected defaults, so
    # the Demo* assertion below would spuriously fail. Skip instead of failing.
    from vivarium_workbench.lib import registry
    if registry.build_registry(_FIXTURE, bypass_cache=True).get("error"):
        pytest.skip("fixture core unbuildable in this env (no workspace classes)")
    with EnvWorker(_FIXTURE) as w:
        classes = w.call("viz_classes")["classes"]
    names = {c["name"] for c in classes}
    # viva_superpowers defaults are always injected...
    assert {"Distribution", "Heatmap", "ParamVsObservable", "PhaseSpace"} <= names
    # ...alongside the workspace core's own registered viz classes.
    assert any(n.startswith("Demo") for n in names), sorted(names)
    assert all(c["kind"] in ("visualization", "analysis") for c in classes)
    assert all(c["address"].startswith("local:") for c in classes)


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_viz_classes_lib_entrypoint_routes_through_the_worker():
    """The lib entry point produces the same catalog the worker does — i.e. it is
    now backed by the worker, not an in-process build_core."""
    pytest.importorskip("viva_superpowers")
    # Same env-limitation guard: without a buildable fixture core the lib and the
    # worker can disagree on the degraded (defaults-only) result.
    from vivarium_workbench.lib import registry
    if registry.build_registry(_FIXTURE, bypass_cache=True).get("error"):
        pytest.skip("fixture core unbuildable in this env (no workspace classes)")
    from vivarium_workbench.lib.env_worker_pool import get_pool
    from vivarium_workbench.lib.visualization_classes import list_visualization_classes

    try:
        via_lib = list_visualization_classes(_FIXTURE)
        with EnvWorker(_FIXTURE) as w:
            via_worker = w.call("viz_classes")
    finally:
        get_pool().close_all()
    assert sorted(c["name"] for c in via_lib["classes"]) == \
        sorted(c["name"] for c in via_worker["classes"])


# ---------------------------------------------------------------------------
# Slice: resolve_composite_state — build a @composite_generator in the worker
# (the old sys.executable subprocess), summarized + doc-decorated.
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_resolve_composite_state_builds_registered_generator():
    """A registered generator ref builds → {state, module, emitters}; the module
    is the workspace's, proving the workspace package was imported in-worker."""
    pytest.importorskip("viva_superpowers")
    ref = "pbg_ws_increase_demo.composites.hint_test"
    with EnvWorker(_FIXTURE.resolve()) as w:
        r = w.call("resolve_composite_state", {"ref": ref})
    assert set(r) == {"state", "module", "emitters"}, r
    assert r["module"] == "pbg_ws_increase_demo.composites"
    assert isinstance(r["emitters"], list)


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_resolve_composite_state_unknown_ref_is_not_registered():
    with EnvWorker(_FIXTURE.resolve()) as w:
        r = w.call("resolve_composite_state", {"ref": "no.such.generator"})
    assert r == {"__not_registered__": True}


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_build_composite_state_routes_generator_branch_through_worker():
    """End-to-end through the lib entry point: the generator branch returns the
    worker-built state with kind='generator'."""
    pytest.importorskip("viva_superpowers")
    from vivarium_workbench.lib import composite_state_views as csv
    from vivarium_workbench.lib.env_worker_pool import get_pool

    csv.clear_cache()
    try:
        body, status = csv.build_composite_state(
            _FIXTURE.resolve(), "pbg_ws_increase_demo.composites.hint_test", fresh=True)
    finally:
        get_pool().close_all()
    assert status == 200, body
    assert body["kind"] == "generator"
    assert "state" in body


# ---------------------------------------------------------------------------
# Slice: observables + study_readout_check — build + available_observables +
# validate_readouts, all in-worker (needs the live core + polars).
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_observables_generator_ref_returns_leaves_and_catalogs():
    pytest.importorskip("viva_superpowers")
    pytest.importorskip("polars")  # available_observables needs it (the `test` extra)
    ref = "pbg_ws_increase_demo.composites.hint_test"
    with EnvWorker(_FIXTURE.resolve()) as w:
        r = w.call("observables", {"ref": ref})
    assert set(r) == {"leaves", "catalogs"}, r
    assert isinstance(r["leaves"], list) and isinstance(r["catalogs"], dict)


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_observables_unknown_ref_is_not_registered():
    with EnvWorker(_FIXTURE.resolve()) as w:
        r = w.call("observables", {"ref": "no.such.composite"})
    assert r == {"__not_registered__": True}


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_study_readout_check_validates_against_real_structure():
    """A selector pointing at a path the composite does not expose is flagged
    (never-fabricate), proving validate_readouts ran on the worker-built core."""
    pytest.importorskip("viva_superpowers")
    pytest.importorskip("polars")
    ref = "pbg_ws_increase_demo.composites.hint_test"
    spec = {"baseline": [{"composite": ref}],
            "readouts": [{"name": "phantom", "selector": "totally.fabricated.path"}]}
    with EnvWorker(_FIXTURE.resolve()) as w:
        r = w.call("study_readout_check", {"ref": ref, "spec": spec})
    assert "readouts" in r, r
    assert {x["name"] for x in r["readouts"]} == {"phantom"}


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_build_observables_routes_generator_ref_through_worker():
    """The lib entry point routes a generator ref through the worker and returns a
    well-formed 200. (The worker imports the workspace package itself, so this is
    order-independent — unlike the in-process build_composite_state_for_observables,
    which shares the process-global viva_superpowers registry. Real-composite
    behavioral parity is covered by tests/test_observables_views_lib.py.)"""
    pytest.importorskip("viva_superpowers")
    pytest.importorskip("polars")
    from vivarium_workbench.lib import observables_views as ov
    from vivarium_workbench.lib.env_worker_pool import get_pool

    ref = "pbg_ws_increase_demo.composites.hint_test"
    ws = _FIXTURE.resolve()
    ov.clear_cache()
    try:
        body, status = ov.build_observables(ws, ref)  # worker-backed
    finally:
        get_pool().close_all()
    assert status == 200, body
    assert body["ref"] == ref
    assert isinstance(body["leaves"], list) and isinstance(body["catalogs"], dict)
    # hint_test is a trivial generator ({}) → no observable leaves.
    assert body["leaves"] == [] and body["catalogs"] == {}


# ---------------------------------------------------------------------------
# Opt-in real-workspace check: run the worker against a real v2ecoli checkout
# on ITS OWN venv interpreter. Skips unless ../v2ecoli/.venv exists (build it
# with `cd ../v2ecoli && uv sync`). This is the e2e that the minimal fixture
# can't give: a heavy workspace, its own 3.12.12 interpreter, real generators.
# ---------------------------------------------------------------------------
_V2ECOLI = Path(__file__).resolve().parent.parent.parent / "v2ecoli"
_V2ECOLI_VENV = _V2ECOLI / ".venv" / "bin" / "python"


@pytest.mark.skipif(not _V2ECOLI_VENV.is_file(),
                    reason="no ../v2ecoli/.venv (build with `cd ../v2ecoli && uv sync`)")
def test_env_worker_against_real_v2ecoli():
    with EnvWorker(_V2ECOLI, interpreter=str(_V2ECOLI_VENV), timeout=600) as w:
        info = w.call("initialize")
        assert info["python"].startswith("3.12"), info["python"]  # the venv's, not the workbench's

        gens = w.call("list_generators")["generators"]
        assert "v2ecoli.composites.baseline" in gens
        assert len(gens) > 10   # a real, heavy workspace

        cat = w.call("registry_catalog")
        assert not cat.get("error"), cat.get("error")
        assert len(cat["processes"]) > 50 and len(cat["types"]) > 20
        assert "v2ecoli" in cat["workspace_pkgs"]
        assert any(p["source"] == "in_workspace" for p in cat["processes"])

        viz = w.call("viz_classes")["classes"]
        assert any(c["kind"] == "analysis" for c in viz)       # v2ecoli Analysis steps
        assert any(c["kind"] == "visualization" for c in viz)  # + the default viz classes

        # resolve_composite_state: build the real baseline generator. Either it
        # builds (state doc) or raises for an environmental reason (e.g. an
        # absent ParCa cache) — both are valid worker responses, never a crash,
        # and any returned state must be finite JSON (numpy summarized away).
        cs = w.call("resolve_composite_state", {"ref": "v2ecoli.composites.baseline"})
        assert "state" in cs or "__build_error__" in cs, cs
        if "state" in cs:
            import json as _json
            _json.dumps(cs["state"])   # must be serializable (no raw numpy)
            assert cs["module"]


def test_build_registry_serves_v2ecoli_via_its_own_venv():
    """/api/registry (build_registry) serves v2ecoli through its OWN venv
    interpreter — impossible before EnvironmentResolver, since the workbench venv
    has no v2ecoli. Skips unless ../v2ecoli/.venv exists."""
    if not _V2ECOLI_VENV.is_file():
        import pytest as _pytest
        _pytest.skip("no ../v2ecoli/.venv (build with `cd ../v2ecoli && uv sync`)")
    from vivarium_workbench.lib import registry
    d = registry.build_registry(_V2ECOLI, bypass_cache=True)
    assert not d.get("error"), d.get("error")
    assert len(d["processes"]) > 50 and len(d["types"]) > 20
    assert any(p["source"] == "in_workspace" for p in d["processes"])


# ---------------------------------------------------------------------------
# attach_process_docs — decorate a resolved state doc with per-process docstrings
# in the worker (composite-state static-fallback/spec + resolve/report paths).
# ---------------------------------------------------------------------------
def test_attach_process_docs_tolerates_unresolvable_addresses(tmp_path):
    """The method decorates process/step nodes and, for an address that can't be
    imported, leaves the node undecorated — never crashes, structure preserved."""
    doc = {
        "processes": {"p": {"_type": "process", "address": "no.such.module.Cls"}},
        "step": {"_type": "step", "address": "local:also.missing.Cls"},
        "leaf": [1, 2, 3],
        "scalar": 5,
    }
    with EnvWorker(tmp_path) as w:
        r = w.call("attach_process_docs", {"document": doc})
    d = r["document"]
    assert "doc" not in d["processes"]["p"]      # unresolvable → no doc attached
    assert d["leaf"] == [1, 2, 3] and d["scalar"] == 5   # structure preserved


def test_attach_process_docs_via_worker_soft_degrades(monkeypatch):
    """If the worker is unavailable, decoration returns the doc unchanged rather
    than failing the composite-state / resolve / report request."""
    from vivarium_workbench.lib import env_worker_pool, process_docs

    class _Down:
        def call(self, *a, **k):
            raise RuntimeError("worker down")

    monkeypatch.setattr(env_worker_pool, "get_pool", lambda: _Down())
    doc = {"processes": {"p": {"_type": "process", "address": "x.Y"}}}
    assert process_docs.attach_process_docs_via_worker("/ws", doc) is doc


# ---------------------------------------------------------------------------
# discover_composites — @composite_generator discovery in the worker (composite
# _lookup: known_composite_ids / discover_all_composites / report-lint paths).
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_discover_composites_returns_generator_entries():
    pytest.importorskip("viva_superpowers")
    with EnvWorker(_FIXTURE.resolve()) as w:
        gens = w.call("discover_composites")["generators"]
    key = next((g for g in gens if g.endswith("composites.hint_test")), None)
    assert key is not None, gens
    entry = gens[key]
    assert "default_n_steps" in entry and "visualizations" in entry


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_discover_composites_does_not_execute_generator_bodies(tmp_path, monkeypatch):
    """Regression for #1574: a read-only composite listing must never run a
    generator's BODY. The fixture's ``side_effect_probe`` generator writes a
    sentinel file when its body runs (as v2ecoli's ``parca_prep`` kicks off a
    full ParCa — ~163s, ~4.5 GB of untracked files — inside its body). Listing
    composites must not build the document, so the sentinel must not appear."""
    pytest.importorskip("viva_superpowers")
    sentinel = tmp_path / "generator_body_ran.sentinel"
    monkeypatch.setenv("VWB_TEST_DISCOVER_SENTINEL", str(sentinel))
    with EnvWorker(_FIXTURE.resolve()) as w:
        gens = w.call("discover_composites")["generators"]
    # The generator is still enumerated (the listing stays functional) ...
    assert any(g.endswith("composites.side_effect_probe") for g in gens), gens
    # ... but its body was never called, so no side effect on disk.
    assert not sentinel.exists(), (
        "composite listing executed a generator body (side effect) — #1574")


@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_discover_all_composites_merges_specs_and_worker_generators():
    pytest.importorskip("viva_superpowers")
    from viva_core import composite_lookup as cl
    from vivarium_workbench.lib.env_worker_pool import get_pool
    try:
        allc = cl.discover_all_composites(_FIXTURE.resolve(), "pbg_ws_increase_demo")
        kinds = {v.get("kind") for v in allc.values()}
        assert "generator" in kinds            # from the worker
        assert any(k.endswith("hint_test") for k in allc)
        assert any(k.endswith("hint_test") for k in
                   cl.known_composite_ids(_FIXTURE.resolve(), "pbg_ws_increase_demo"))
    finally:
        get_pool().close_all()


def test_discover_generators_via_worker_soft_degrades(monkeypatch):
    from vivarium_workbench.lib import env_worker_pool
    from viva_core import composite_lookup as cl

    class _Down:
        def call(self, *a, **k):
            from vivarium_workbench.lib.env_worker_client import EnvWorkerUnavailable
            raise EnvWorkerUnavailable("down")

    monkeypatch.setattr(env_worker_pool, "get_pool", lambda: _Down())
    assert cl._discover_generators_via_worker("/ws") == {}   # spec-only fallback


# ---------------------------------------------------------------------------
# validate_generated_visualization — the viz-accept smoke-test in the worker.
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_validate_generated_visualization_ok_and_failures():
    pytest.importorskip("viva_superpowers")
    fx = _FIXTURE.resolve()
    vdir = fx / "pbg_ws_increase_demo" / "visualizations"
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / "__init__.py").write_text("")
    probe = vdir / "wvprobe.py"
    probe.write_text(
        "from process_bigraph.visualization import as_visualization\n"
        '@as_visualization(inputs={"x": "list[float]"}, name="CacheProbe", demo={"x": [1.0]})\n'
        'def update_cache_probe(state):\n    return {"html": ""}\n')
    try:
        with EnvWorker(fx) as w:
            ok = w.call("validate_generated_visualization",
                        {"pkg": "pbg_ws_increase_demo", "module": "wvprobe",
                         "class_name": "CacheProbe"})
            assert ok == {"ok": True}, ok
            missing = w.call("validate_generated_visualization",
                             {"pkg": "pbg_ws_increase_demo", "module": "no_such_mod",
                              "class_name": "X"})
            assert missing.get("code") == "import_failed"
            wrong = w.call("validate_generated_visualization",
                           {"pkg": "pbg_ws_increase_demo", "module": "wvprobe",
                            "class_name": "NotThere"})
            assert wrong.get("code") == "class_not_found"
    finally:
        probe.unlink(missing_ok=True)


def test_viz_accept_hard_fails_when_worker_unavailable(tmp_path, monkeypatch):
    """A smoke-test that can't run must NOT report success — hard-fail 500."""
    from vivarium_workbench.lib import env_worker_pool, viz_accept_views
    ws = tmp_path / "ws"
    (ws / "pbg_x" / "visualizations").mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: x\npackage_path: pbg_x\n")
    (ws / "pbg_x" / "visualizations" / "v.py").write_text("x = 1\n")

    class _Down:
        def call(self, *a, **k):
            from vivarium_workbench.lib.env_worker_client import EnvWorkerUnavailable
            raise EnvWorkerUnavailable("down")

    monkeypatch.setattr(env_worker_pool, "get_pool", lambda: _Down())
    body, status = viz_accept_views.visualization_accept(ws, {"name": "v"})
    assert status == 500
    assert "environment worker unavailable" in body["error"]


# ---------------------------------------------------------------------------
# run_study_analyses — v2ecoli analyses in the worker (study_run_post).
# ---------------------------------------------------------------------------
def test_run_study_analyses_no_entries_is_noop(tmp_path):
    with EnvWorker(tmp_path) as w:
        assert w.call("run_study_analyses", {"entries": []}) == {"written": [], "errors": []}


def test_run_study_analyses_reports_missing_v2ecoli(tmp_path):
    """The worker (on a venv without v2ecoli) surfaces a structured error rather
    than crashing — the workbench passes it through as a non-fatal analysis error."""
    with EnvWorker(tmp_path) as w:
        r = w.call("run_study_analyses",
                   {"entries": [{"name": "x"}], "sweep_dir": str(tmp_path)})
    assert r["written"] == []
    assert "v2ecoli" in r["errors"][0]["error"]


# ---------------------------------------------------------------------------
# viz_class_inputs / render_viz_doc — study+investigation report rendering.
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _FIXTURE.is_dir(), reason="fixture workspace not present")
def test_viz_class_inputs_returns_input_maps():
    pytest.importorskip("viva_superpowers")
    with EnvWorker(_FIXTURE.resolve()) as w:
        inputs = w.call("viz_class_inputs")["inputs"]
    assert any(k.startswith("Demo") for k in inputs)        # workspace viz classes
    assert all(isinstance(v, dict) for v in inputs.values())  # {class: declared_inputs}


def test_viz_render_hooks_soft_degrade(monkeypatch):
    from vivarium_workbench.lib import env_worker_pool, viz_render

    class _Down:
        def call(self, *a, **k):
            from vivarium_workbench.lib.env_worker_client import EnvWorkerUnavailable
            raise EnvWorkerUnavailable("down")

    monkeypatch.setattr(env_worker_pool, "get_pool", lambda: _Down())
    inputs, build_and_run = viz_render.viz_render_hooks("/ws")
    assert inputs == {}
    assert build_and_run({"any": "doc"}) == ""      # never raises


def test_analysis_registry_lookups_import_the_analyses_package_first():
    """Regression (real-worker verdict path): ANALYSIS_REGISTRY is populated by
    each analysis module's import-time self-registration, so every dispatch site
    that imports `v2ecoli.workflow.analysis` (the registry) and then does
    `ANALYSIS_REGISTRY.get(name)` MUST first `import v2ecoli.workflow.analyses`
    (the package) — otherwise only the core few register and ported analyses
    (comparison_cards/comparison_matrix) look up as "unknown". This can't be
    exercised in this repo's CI (v2ecoli isn't a dependency), so guard the
    ordering invariant at the source level.
    """
    from pathlib import Path
    src = (Path(__file__).parent.parent
           / "vivarium_workbench" / "env_worker.py").read_text().splitlines()
    registry_sites = [i for i, ln in enumerate(src)
                      if "from v2ecoli.workflow.analysis import ANALYSIS_REGISTRY" in ln]
    pkg_imports = [i for i, ln in enumerate(src)
                   if "import v2ecoli.workflow.analyses" in ln and "from" not in ln]
    assert registry_sites, "expected at least one ANALYSIS_REGISTRY import site"
    # The package import sits just before each registry import (a small
    # best-effort try/except separates them), so allow a short window.
    unguarded = [r for r in registry_sites
                 if not any(0 < r - p <= 8 for p in pkg_imports)]
    assert not unguarded, (
        f"ANALYSIS_REGISTRY imported without a preceding "
        f"`import v2ecoli.workflow.analyses` at source lines "
        f"{[u + 1 for u in unguarded]} — ported analyses will look up as unknown")


def test_inner_composite_of_verbose_surfaces_build_error():
    """A composite-process node whose inner build RAISES (e.g. a stale ParCa
    cache) must surface the real reason, not be swallowed to a bare None -- so
    the loom shows an actionable message instead of 'not a composite process'
    with a futile retry. Regression for the batch-runner inner-preview report."""
    from vivarium_workbench.env_worker import (
        _inner_composite_of,
        _inner_composite_of_verbose,
    )

    class _RaisingCompositeProcess:
        def inner_composite(self):
            raise RuntimeError("Cache at 'out/cache' is stale; rebuild it")

    inst = _RaisingCompositeProcess()
    inner, err = _inner_composite_of_verbose(inst)
    assert inner is None
    assert err is not None and "stale" in err
    # back-compat wrapper still collapses a raised build to None
    assert _inner_composite_of(inst) is None


def test_inner_composite_of_verbose_plain_node_is_not_an_error():
    """A genuine non-composite node (no inner_composite, not a Composite) yields
    (None, None) -- distinct from the build-error case above, so the drill can
    keep reporting 'not a composite process' only when that is actually true."""
    from vivarium_workbench.env_worker import _inner_composite_of_verbose

    class _PlainProcess:
        pass

    inner, err = _inner_composite_of_verbose(_PlainProcess())
    assert inner is None
    assert err is None


def _make_runnable_generator_ws(root, pkg):
    """A workspace whose package registers a runnable @composite_generator AND
    ships a study referencing it — but with NO `.venv`, so the spawned worker
    runs on the test interpreter (which does not have ``pkg`` installed), exactly
    the field-test condition (a `.venv`-less ``pbg_smoke`` workspace)."""
    import yaml

    root.mkdir(parents=True, exist_ok=True)
    (root / "workspace.yaml").write_text(f"name: {pkg}\npackage_path: {pkg}\n")
    pdir = root / pkg
    (pdir / "composites").mkdir(parents=True)
    (pdir / "__init__.py").write_text("from . import composites\n")
    (pdir / "processes.py").write_text(
        "from process_bigraph import Process\n"
        "class Inc(Process):\n"
        "    config_schema = {'rate': {'_type': 'float', '_default': 1.0}}\n"
        "    def inputs(self): return {'level': 'float'}\n"
        "    def outputs(self): return {'level': 'float'}\n"
        "    def update(self, state, interval=1.0):\n"
        "        return {'level': self.config['rate'] * interval}\n"
    )
    (pdir / "core.py").write_text(
        "from process_bigraph import allocate_core\n"
        "from process_bigraph.emitter import RAMEmitter\n"
        f"from {pkg}.processes import Inc\n"
        "def build_core():\n"
        "    core = allocate_core()\n"
        "    core.register_link('Inc', Inc)\n"
        "    core.register_link('RAMEmitter', RAMEmitter)\n"
        "    return core\n"
    )
    (pdir / "composites" / "__init__.py").write_text(
        "from process_bigraph.composite_generator import composite_generator\n"
        "@composite_generator(name='growth', description='')\n"
        "def growth(core=None):\n"
        "    return {'state': {\n"
        "        'inc': {'_type': 'process', 'address': 'local:Inc',\n"
        "                'config': {'rate': 2.0},\n"
        "                'inputs': {'level': ['stores', 'level']},\n"
        "                'outputs': {'level': ['stores', 'level']}, 'interval': 1.0},\n"
        "        'stores': {'level': 1.0},\n"
        "        'emitter': {'_type': 'step', 'address': 'local:RAMEmitter',\n"
        "                    'config': {'emit': {'level': 'float'}},\n"
        "                    'inputs': {'level': ['stores', 'level']}},\n"
        "    }}\n"
    )
    sd = root / "studies" / "g1"
    sd.mkdir(parents=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({
        "name": "g1", "title": "g", "objective": "x",
        "baseline": [{"name": "core", "composite": f"{pkg}.composites.growth",
                      "params": {}}],
    }))
    return root


@pytest.mark.skipif(sys.platform == "win32", reason="socketpair transport is POSIX")
def test_run_study_imports_workspace_package_without_a_venv(tmp_path):
    """Regression: `run_study` on a `.venv`-less workspace must still import the
    workspace's OWN package so its @composite_generators register — otherwise the
    baseline composite resolves to "not found" and the study run fails (HTTP 502).

    The worker is spawned on the test interpreter (`sys.executable`), which does
    NOT have ``pbg_runstudy_novenv`` installed; before the fix the worker never
    imported it, so `discover_generators()`'s `if not _REGISTRY` guard left the
    generator unregistered and every study run died "composite ... not found".
    """
    pytest.importorskip("viva_superpowers")
    pytest.importorskip("process_bigraph")
    pkg = "pbg_runstudy_novenv"
    ws = _make_runnable_generator_ws(tmp_path / "ws", pkg)
    assert not (ws / ".venv").exists()
    with EnvWorker(ws, timeout=180) as w:
        res = w.call("run_study", {"workspace": str(ws), "study_slug": "g1",
                                    "run_spec": {"steps": 3, "variants": []}})
    assert res.get("errors") == [], res.get("errors")
    run_refs = res.get("run_refs") or []
    assert run_refs, "run_study produced no run_refs"
    assert run_refs[0].get("status") == "completed", run_refs[0]
