"""Task 5b — Composite Explorer (run_runner) honors declared Parquet, renders
live sqlite Results, and records the emitter kind.

Three behaviors are exercised:

R1  ``run_runner._select_emitter_name`` resolves the DECLARED emitter for
    BOTH static specs (spec dict) and generators (spec is None → resolve the
    generator entry). The v2ecoli ``baseline`` generator declares a
    ParquetEmitter, so the Explorer must pick ``"parquet"`` (not the workspace
    xarray default). A spec that declares nothing keeps the ``default_emitter``
    fallback.

R2  ``emitters.run_with_emitter(..., also_sqlite_history=True)`` injects the
    RAM ``user_emitter`` + ``sqlite_emitter`` in ADDITION to the parquet sink so
    the Results tab's ``history`` table is populated. The default (flag off)
    parquet path stays byte-identical (no sqlite_emitter).

R3  ``run_runner._record_run_emitter`` appends a JSONL event that folds into the
    run's record with ``emitter`` set — the Sims DB Emitter column source.

These import the v2ecoli baseline generator, so run under the v2ecoli venv:
    /Users/eranagmon/code/v2ecoli/.venv/bin/python -m pytest \
        tests/test_run_runner_explorer_emitter.py -v
"""
from pathlib import Path

import pytest

from bigraph_schema import allocate_core
from process_bigraph.composite import Process

from vivarium_workbench.lib import (
    composite_runs as cr,
    emitters,
    run_runner,
    simulations_index,
)
from viva_core import (
    run_log,
)


# --------------------------------------------------------------------------
# Shared tiny composite (mirrors tests/test_emitters_run_with_emitter.py)
# --------------------------------------------------------------------------
class Counter(Process):
    config_schema = {}

    def inputs(self):
        return {"value": "float"}

    def outputs(self):
        return {"value": "float"}

    def update(self, state, interval):
        return {"value": 1.0}


def _doc():
    return {
        "counter": {
            "_type": "process",
            "address": "local:Counter",
            "config": {},
            "inputs": {"value": ["counter_store", "value"]},
            "outputs": {"value": ["counter_store", "value"]},
            "interval": 1.0,
        },
        "counter_store": {"value": 0.0},
    }


def _core():
    core = allocate_core()
    core.register_link("Counter", Counter)
    return core


# --------------------------------------------------------------------------
# R1 — declared-emitter selection (generators too)
# --------------------------------------------------------------------------
def test_select_emitter_name_generator_baseline_is_parquet(tmp_path):
    """The v2ecoli baseline generator declares a ParquetEmitter → parquet,
    even though spec is None (generator) and the workspace default is xarray."""
    pytest.importorskip("viva_superpowers")
    # viva_superpowers alone isn't enough: the assertion depends on the v2ecoli
    # *generator* being in _REGISTRY, which only happens once v2ecoli is
    # importable. Without this the registry is empty, selection falls back to
    # the workspace default, and the test fails with xarray != parquet in CI
    # and in any checkout without the v2ecoli workspace alongside.
    pytest.importorskip("v2ecoli.composites.baseline")
    db = str(tmp_path / "runs.db")
    name = run_runner._select_emitter_name(
        spec=None, spec_id="v2ecoli.composites.baseline", db_file=db)
    assert name == "parquet"


def test_select_emitter_name_generator_none_declared_uses_default(tmp_path):
    """A spec_id that declares no emitter (unknown / undeclared generator)
    keeps the workspace default_emitter fallback — R1 must not change it."""
    db = str(tmp_path / "runs.db")
    name = run_runner._select_emitter_name(
        spec=None, spec_id="does.not.exist.generator", db_file=db)
    assert name == emitters.default_emitter(None, Path(db))


def test_select_emitter_name_static_spec_unchanged(tmp_path):
    """Static-spec behavior is preserved: a declared ``emitters:`` → parquet,
    an empty spec → default_emitter."""
    db = str(tmp_path / "runs.db")
    declared_spec = {"emitters": [{"address": "local:ParquetEmitter", "emit": "all"}]}
    assert run_runner._select_emitter_name(
        spec=declared_spec, spec_id="ignored", db_file=db) == "parquet"
    assert run_runner._select_emitter_name(
        spec={}, spec_id="ignored", db_file=db) == emitters.default_emitter({}, Path(db))


# --------------------------------------------------------------------------
# R2 — live sqlite Results alongside parquet (gated by also_sqlite_history)
# --------------------------------------------------------------------------
def _parquet_spec():
    return {"emitters": [{"address": "local:ParquetEmitter", "emit": "all"}]}


def _register_parquet(core):
    try:
        from viva_emitters.parquet_emitter import ParquetEmitter
    except ImportError:  # process-bigraph < 1.4.17 legacy location
        from process_bigraph.emitter import ParquetEmitter
    core.register_link("ParquetEmitter", ParquetEmitter)


def test_run_with_emitter_parquet_also_sqlite_injects_history(tmp_path):
    """Explorer path: parquet sink + also_sqlite_history=True populates the
    sqlite history table and the composite state carries the sqlite_emitter."""
    pytest.importorskip("polars")
    pytest.importorskip("duckdb")
    pytest.importorskip("pyarrow")
    import viva_emitters

    core = _core()
    _register_parquet(core)
    db_file = str(tmp_path / "runs.db")

    prov = emitters.run_with_emitter(
        "parquet", state=_doc(), run_id="r-explorer", emit_paths=["counter_store"],
        out_dir=str(tmp_path), core=core, steps=4, db_file=db_file,
        spec=_parquet_spec(), also_sqlite_history=True)

    assert prov["output_kind"] == "parquet"
    # The parquet sink still lands where it always did.
    assert prov["store_path"] == str(Path(tmp_path) / "parquet")
    # The composite state carries the injected sqlite + RAM emitters.
    st = prov["composite"].state
    assert "sqlite_emitter" in st
    assert "user_emitter" in st
    # And the history table is actually populated so Results renders live.
    rows = viva_emitters.load_history(db_file, "r-explorer")
    assert len(rows) >= 4


def test_run_with_emitter_parquet_default_has_no_sqlite(tmp_path):
    """Default (flag off) parquet path is unchanged: no sqlite emitter injected,
    so existing callers (study runs) stay byte-identical."""
    pytest.importorskip("polars")
    pytest.importorskip("duckdb")
    pytest.importorskip("pyarrow")

    core = _core()
    _register_parquet(core)
    db_file = str(tmp_path / "runs.db")

    prov = emitters.run_with_emitter(
        "parquet", state=_doc(), run_id="r-noflag", emit_paths=["counter_store"],
        out_dir=str(tmp_path), core=core, steps=4, db_file=db_file,
        spec=_parquet_spec())

    assert prov["output_kind"] == "parquet"
    st = prov["composite"].state
    assert "sqlite_emitter" not in st
    assert "user_emitter" not in st


# --------------------------------------------------------------------------
# R3 — record the resolved emitter kind for the Sims DB
# --------------------------------------------------------------------------
def test_record_run_emitter_folds_into_run(tmp_path):
    run_runner._record_run_emitter(tmp_path, run_id="r-rec", name="parquet")
    folded = run_log.fold_runs_jsonl(tmp_path)
    assert folded["r-rec"]["emitter"] == "parquet"


# --------------------------------------------------------------------------
# R4 — terminal JSONL event (Task 5b regression: complete_metadata must be
# called with workspace= so a finished Explorer run actually folds to a
# terminal status instead of sticking on the earlier "started"/running event).
# --------------------------------------------------------------------------
def test_complete_metadata_without_workspace_writes_no_terminal_event(tmp_path):
    """Sanity check for the bug itself: omitting workspace= (the pre-fix
    call shape) updates sqlite but leaves the JSONL log silent, so a fold
    over the workspace has nothing to promote past 'started'."""
    db_file = tmp_path / "runs.db"
    conn = cr.connect(str(db_file))
    cr.save_metadata(
        conn, spec_id="spec.x", run_id="r-nofold", params={}, label="r-nofold",
        started_at=100.0, n_steps=10, workspace=tmp_path, emitter="parquet",
    )
    cr.complete_metadata(conn, run_id="r-nofold", n_steps=10, status="completed")
    conn.close()

    folded = run_log.fold_runs_jsonl(tmp_path)
    # No terminal event was appended, so the fold is stuck on "running".
    assert folded["r-nofold"]["status"] == "running"


def test_explorer_run_lifecycle_folds_to_completed_status(tmp_path):
    """This is the Task 5b bug in its real shape: an Explorer run's three
    JSONL events (started, emitter recorded, completed) — written the way
    run_runner.execute() now writes them, WITH workspace= threaded into
    complete_metadata() — must fold to a terminal 'completed' status, both
    directly via run_log.fold_runs_jsonl and through the Sims DB's
    simulations_index.build_simulations_data, which treats JSONL as
    authoritative over the sqlite row. Before the fix, complete_metadata()
    never appended the terminal event and this run stayed 'running' forever."""
    db_file = tmp_path / "runs.db"
    conn = cr.connect(str(db_file))
    run_id = "v2ecoli.composites.baseline__1__abc"

    # started (mirrors run_runner.execute's cr.save_metadata call site)
    cr.save_metadata(
        conn, spec_id="v2ecoli.composites.baseline", run_id=run_id, params={},
        label=run_id, started_at=100.0, n_steps=10, workspace=tmp_path,
        emitter="parquet",
    )
    # emitter kind recorded (mirrors run_runner._record_run_emitter)
    run_runner._record_run_emitter(tmp_path, run_id=run_id, name="parquet")
    # completed — the call shape fixed in run_runner.execute's success path
    cr.complete_metadata(
        conn, run_id=run_id, n_steps=10, status="completed", workspace=tmp_path,
    )
    conn.close()

    folded = run_log.fold_runs_jsonl(tmp_path)
    assert folded[run_id]["status"] == "completed"

    (tmp_path / "studies").mkdir(parents=True, exist_ok=True)
    data = simulations_index.build_simulations_data(tmp_path)
    rows = {r["run_id"]: r for r in data["simulations"]}
    assert rows[run_id]["status"] == "completed"


# --------------------------------------------------------------------------
# R1b — the DECLARATION SOURCE reaches the parquet branch (generator path)
# --------------------------------------------------------------------------
def _fake_registry(monkeypatch, spec_id, entry):
    """Install a fake process_bigraph.composite_generator registry.

    Mirrors the technique in test_inject_declared_emitter.py so this runs
    without the v2ecoli workspace checked out alongside.
    """
    import sys
    import types
    from viva_superpowers import composite_generator as real
    fake = types.ModuleType("process_bigraph.composite_generator")
    for attr in dir(real):
        if not attr.startswith("__"):
            setattr(fake, attr, getattr(real, attr))
    fake._REGISTRY = {spec_id: entry}
    fake.discover_generators = lambda *a, **k: dict(fake._REGISTRY)
    monkeypatch.setitem(sys.modules, "process_bigraph.composite_generator", fake)
    return fake


def test_generator_declaration_source_reaches_install_default_emitters(monkeypatch):
    """REGRESSION: `_resolve_state` returns spec=None for a generator, so
    passing `spec` straight to `run_with_emitter` made the parquet branch's
    `install_default_emitters(state, None, ...)` a NO-OP — for exactly the
    composites whose declaration `_select_emitter_name` had just routed on.

    The run then wrote neither parquet NOR the `.zarr` it used to write (it no
    longer takes the xarray branch), while still reporting output_kind=parquet.

    `_emitter_decl_source` must hand the parquet branch the GeneratorEntry.
    """
    import types
    spec_id = "fake.composites.declares_parquet"
    entry = types.SimpleNamespace(
        name="declares_parquet",
        emitters=[{"address": "local:vivarium_workbench.lib.emitters.ParquetEmitter",
                   "paths": ["global_time", "bulk"]}],
    )
    _fake_registry(monkeypatch, spec_id, entry)

    # The selection routes to parquet on the strength of the declaration...
    assert run_runner._select_emitter_name(
        spec=None, spec_id=spec_id, db_file="/tmp/x.db") == "parquet"

    # ...and the INJECTION must see that same declaration, not None.
    src = run_runner._emitter_decl_source(None, spec_id)
    assert src is entry, "generator declaration must reach install_default_emitters"

    # Guard the property that made this silent: None really is a no-op, so a
    # regression here reverts to writing no durable output at all.
    from process_bigraph.composite_generator import install_default_emitters
    assert install_default_emitters({"a": 1}, None, run_id="r", out_dir="/tmp/p") == {"a": 1}


def test_static_spec_declaration_source_is_unchanged(monkeypatch):
    """A static spec must still pass through as itself (no behavior change)."""
    spec = {"emitters": [{"address": "local:Whatever"}], "state": {}}
    assert run_runner._emitter_decl_source(spec, "irrelevant.spec_id") is spec


def test_unregistered_generator_declaration_source_is_none(monkeypatch):
    """An unknown spec_id yields None — the default_emitter fallback path."""
    _fake_registry(monkeypatch, "some.other.generator", object())
    assert run_runner._emitter_decl_source(None, "not.registered") is None
