# Import-free read-only publish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `vivarium-workbench-publish` of a heavy workspace (v2ecoli, sms-ecoli) run import-free in CI — reading committed pre-resolved artifacts instead of importing the workspace and spawning the env-worker — so it no longer OOM-kills.

**Architecture:** A new `vivarium-workbench freeze` command runs the env-worker-backed enumeration/resolution builders once, where RAM + caches exist, and writes their outputs as committed JSON. `publish --frozen` reads those files instead of calling the builders and structurally forbids the env-worker, so no workspace code is imported. A bare-runner drift check fails CI if the frozen artifacts no longer match the committed composites.

**Tech Stack:** Python 3, FastAPI/uvicorn workbench, pytest (`inproc_client` fixture), argparse CLIs (`vivarium-workbench`/`vwb` → `cli.py`; `vivarium-workbench-publish` → `publish.main`).

**Spec:** `docs/superpowers/specs/2026-12-10-import-free-publish-design.md`

> **Naming note (correction from the spec):** the spec called the concept
> "snapshot"/`--from-snapshot`. `publish.py` already uses "snapshot" for the
> read-only bundle itself (`snapshot.json`, `_set_snapshot_config`, "snapshot
> mode"). To avoid a collision this plan uses **freeze / frozen / `--frozen`**
> for the committed pre-resolved artifacts. Same design, non-colliding name.

## Global Constraints

- Lives entirely in the **workbench repo + the workspace repos** — touches no
  pinned framework code (process-bigraph, discovery-engine). (spec: Constraints)
- The frozen artifacts are **workspace data**, committed in the *workspace* repo
  under `reports/`, never in the workbench repo (except a tiny test fixture under
  `tests/_fixtures/`). (spec: Constraints)
- `publish.py` writes JSON with `allow_nan=False`; every committed frozen payload
  must be browser-parseable (no NaN/Infinity, no raw numpy). (CLAUDE.md gotcha)
- The live (non-frozen) publish path stays byte-for-byte unchanged by default;
  `--frozen` is opt-in + auto-detected only when `reports/frozen/manifest.json`
  exists. (spec: Non-goals)
- AI-free publish path; CSRF/path-safety conventions unchanged.
- Worktree already created (`feat/import-free-publish`). Squash-merge; no
  auto-merge; **no AI attribution** in commits or PR.
- Lint/type gates: `uv run ruff check vivarium_workbench …` and `uv run mypy` must
  pass (CLAUDE.md).

## Review Focus

- **Stale frozen artifacts** (a composite added/changed but `freeze` not re-run):
  `publish --frozen` must refuse with a clear message, never ship a stale bundle.
  → pinned in Task 4.
- **Malformed/corrupt frozen JSON** (a hand-edited or truncated file): clear
  refusal, not a successful blank bundle. → pinned in Task 4.
- **A composite present in the frozen enumeration but with no committed
  `composite-state`:** degrade to `has_wiring=False`, publish still succeeds — the
  env-worker must NOT be reached as a fallback. → pinned in Task 5.
- **Non-finite floats / numpy in a freeze payload:** `freeze` must sanitize so the
  committed JSON round-trips through `allow_nan=False`. → pinned in Task 2.
- **Live (non-frozen) publish regression:** the default path must still import +
  resolve exactly as today. → pinned in Task 4.

---

### Task 1: Frozen-mode enforcement seam + reader

**Files:**
- Create: `vivarium_workbench/lib/frozen.py`
- Modify: `vivarium_workbench/lib/env_worker_pool.py` (add forbid/allow globals +
  guards in `get_pool` ~392 and `WorkerPool.call` ~129)
- Test: `tests/test_frozen_seam.py`

**Interfaces:**
- Produces:
  - `frozen.FrozenModeViolation` — subclass of **`BaseException`** (not `Exception`),
    so publish's `except Exception → empty` builder wrappers cannot swallow it.
  - `frozen.read_frozen(ws_root: Path, name: str) -> dict` — load
    `reports/frozen/<name>.json`; raise `FrozenModeViolation` if missing or not
    valid JSON (strict enumeration layer).
  - `frozen.frozen_available(ws_root: Path) -> bool` — True iff
    `reports/frozen/manifest.json` exists.
  - `env_worker_pool.forbid_pool(reason: str) -> None` / `allow_pool() -> None` —
    set/clear a process global `_pool_forbidden`.
  - `get_pool()` and `WorkerPool.call(...)` raise `FrozenModeViolation` when
    forbidden. (Import `FrozenModeViolation` lazily inside the guard to avoid a
    cycle, or define it in `frozen.py` and import at module top if no cycle.)

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_frozen_seam.py
import pytest
from pathlib import Path
from vivarium_workbench.lib import frozen, env_worker_pool as ewp

def test_violation_is_not_exception():
    assert issubclass(frozen.FrozenModeViolation, BaseException)
    assert not issubclass(frozen.FrozenModeViolation, Exception)

def test_forbid_pool_makes_get_pool_raise():
    ewp.forbid_pool("test")
    try:
        with pytest.raises(frozen.FrozenModeViolation):
            ewp.get_pool()
    finally:
        ewp.allow_pool()

def test_except_exception_does_not_swallow(tmp_path):
    ewp.forbid_pool("test")
    try:
        swallowed = False
        try:
            ewp.get_pool()
        except Exception:        # the publish builder wrapper shape
            swallowed = True
        assert swallowed is False  # BaseException slips past `except Exception`
    finally:
        ewp.allow_pool()

def test_read_frozen_missing_raises(tmp_path):
    with pytest.raises(frozen.FrozenModeViolation):
        frozen.read_frozen(tmp_path, "registry")

def test_read_frozen_reads_committed(tmp_path):
    d = tmp_path / "reports" / "frozen"; d.mkdir(parents=True)
    (d / "registry.json").write_text('{"processes": [], "types": []}')
    assert frozen.read_frozen(tmp_path, "registry") == {"processes": [], "types": []}
    assert frozen.frozen_available(tmp_path) is False   # no manifest yet
    (d / "manifest.json").write_text("{}")
    assert frozen.frozen_available(tmp_path) is True
```

- [ ] **Step 2: Run to verify they fail** — `pytest tests/test_frozen_seam.py -v` → FAIL (module/attr missing).
- [ ] **Step 3: Implement `vivarium_workbench/lib/frozen.py`** — `FrozenModeViolation(BaseException)`; `read_frozen` reads `WorkspacePaths`-free `ws_root/"reports"/"frozen"/f"{name}.json"` (publish resolves `reports/` as a fixed sibling today, so a plain join matches); `frozen_available` checks `manifest.json`.
- [ ] **Step 4: Implement the pool guards in `env_worker_pool.py`** — module globals `_pool_forbidden: str | None = None`; `forbid_pool`/`allow_pool`; at the top of `get_pool()` and `WorkerPool.call()`, if forbidden raise `FrozenModeViolation(f"env-worker forbidden in frozen mode: {reason}")`.
- [ ] **Step 5: Run to verify they pass** — `pytest tests/test_frozen_seam.py -v` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(publish): frozen-mode env-worker seam + reader (swallow-proof)"`

---

### Task 2: `freeze_workspace` library + drift manifest

**Files:**
- Create: `vivarium_workbench/lib/freeze_build.py`
- Test: `tests/test_freeze_build.py`

**Interfaces:**
- Consumes: the live builders — `registry.build_registry(ws_root)`,
  `catalog.build_catalog(ws_root, full=…)`, `composite_lookup.composites_data(ws_root)`,
  `audit_views.build_audit(ws_root)`, `visualization_classes.list_visualization_classes(ws_root)`,
  `data_sources.enumerate_data_sources(ws_root)`, `composite_resolve.resolve_composite`
  / `resolve_composite_for_request`, `composite_inner_states.build_inner_states_for`.
- Produces:
  - `freeze_build.ENUM_FILES: dict[str, callable]` — the enumeration file-name →
    builder map (`registry`, `catalog`, `catalog-full`, `composites`, `audit`,
    `visualization-classes`, `data-sources`).
  - `freeze_build.freeze_workspace(ws_root: Path) -> dict` — runs all builders +
    per-composite resolve, writes `reports/frozen/*.json` (enumeration + manifest)
    and `reports/composite-state|composite-resolve|composite-inner-state/*.json`
    (resolve-based, mirroring the committed-override layout publish already reads),
    returns `{"frozen": [...paths], "composites_resolved": n, "composites_degraded": [...ids]}`.
    Sanitizes every payload via the existing `json_serialize` sanitizer so it
    round-trips `allow_nan=False`. **Runs no simulations** — `composite-viz` is NOT
    produced here (spec O-Q3).
  - `freeze_build.drift_manifest(ws_root: Path) -> dict` — `{composites_hash, git_tree,
    tool_version}` computed **without importing the workspace**: `composites_hash`
    = sha256 over the sorted contents of composite spec files under
    `WorkspacePaths.load(ws_root).composites`; `git_tree` = `git -C ws_root rev-parse
    HEAD:` tree hash (or `""` if not a repo); `tool_version` = `vivarium_workbench.__version__`.
  - `freeze_build.check_drift(ws_root: Path) -> tuple[bool, str]` — compares
    `drift_manifest(ws_root)` against the `manifest` key in
    `reports/frozen/manifest.json`; `(False, reason)` on mismatch/missing.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_freeze_build.py — uses a light fixture workspace (file-based composite)
def test_freeze_writes_enumeration_files(tmp_workspace):
    freeze_build.freeze_workspace(tmp_workspace)
    fz = tmp_workspace / "reports" / "frozen"
    for name in ("registry","catalog","catalog-full","composites",
                 "audit","visualization-classes","data-sources","manifest"):
        assert (fz / f"{name}.json").is_file()

def test_frozen_registry_matches_live(tmp_workspace):
    from vivarium_workbench.lib.registry import build_registry
    freeze_build.freeze_workspace(tmp_workspace)
    assert frozen.read_frozen(tmp_workspace, "registry") == build_registry(tmp_workspace)

def test_freeze_payloads_are_allow_nan_false_safe(tmp_workspace):
    import json
    freeze_build.freeze_workspace(tmp_workspace)
    for f in (tmp_workspace / "reports" / "frozen").glob("*.json"):
        json.loads(f.read_text())            # parses
        json.dumps(json.loads(f.read_text()), allow_nan=False)  # no NaN/Inf

def test_drift_manifest_stable_and_sensitive(tmp_workspace):
    m1 = freeze_build.drift_manifest(tmp_workspace)
    (tmp_workspace / "README.md").write_text("irrelevant change")  # non-composite
    assert freeze_build.drift_manifest(tmp_workspace)["composites_hash"] == m1["composites_hash"]
    # touch a composite spec
    spec = next((tmp_workspace / "composites").glob("*.yaml"))
    spec.write_text(spec.read_text() + "\n# edit\n")
    assert freeze_build.drift_manifest(tmp_workspace)["composites_hash"] != m1["composites_hash"]

def test_check_drift(tmp_workspace):
    freeze_build.freeze_workspace(tmp_workspace)
    assert freeze_build.check_drift(tmp_workspace)[0] is True
    spec = next((tmp_workspace / "composites").glob("*.yaml"))
    spec.write_text(spec.read_text() + "\n# edit\n")
    assert freeze_build.check_drift(tmp_workspace)[0] is False
```

- [ ] **Step 2: Run to verify fail** — `pytest tests/test_freeze_build.py -v` → FAIL.
- [ ] **Step 3: Add the `tmp_workspace` fixture** to `tests/conftest.py` (or reuse the smallest existing `tests/_fixtures/` workspace that has a file-based composite + a viz class). One line: copy the fixture to `tmp_path` so freeze can write into it.
- [ ] **Step 4: Implement `freeze_build.py`** — `ENUM_FILES` map; `freeze_workspace` loops the map, writes via `publish._write_json`-equivalent (use `lib/atomic_io` + the `json_serialize` sanitizer), then loops `composites_data(...)["composites"]` calling `resolve_composite`/`resolve_composite_for_request`/`build_inner_states_for`, recording degraded ids on failure (never raises per composite); writes `manifest.json` as `{"manifest": drift_manifest(ws_root)}`. `drift_manifest`/`check_drift` as specified; resolve `composites` dir via `WorkspacePaths`.
- [ ] **Step 5: Run to verify pass** — `pytest tests/test_freeze_build.py -v` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(publish): freeze_workspace + bare-computable drift manifest"`

---

### Task 3: `vivarium-workbench freeze` CLI verb (+ `--check`)

**Files:**
- Modify: `vivarium_workbench/cli.py` (add `cmd_freeze` near `cmd_gen_readme` ~811;
  register `p_freeze` near the `gen-readme` parser ~2173; add `"freeze"` to the
  provider-independent verb allowlist ~1738 so a provider-plugin crash can't take
  it down)
- Test: `tests/test_freeze_cli.py`

**Interfaces:**
- Consumes: `freeze_build.freeze_workspace`, `freeze_build.check_drift` (Task 2).
- Produces: CLI `vivarium-workbench freeze --workspace PATH [--check]`;
  `cmd_freeze(args) -> int` (0 ok; `--check` returns 1 when stale).

- [ ] **Step 1: Write failing tests**

```python
# tests/test_freeze_cli.py — invoke cli.main([...]) in-process
def test_freeze_cli_writes_files(tmp_workspace):
    from vivarium_workbench.cli import main
    assert main(["freeze", "--workspace", str(tmp_workspace)]) == 0
    assert (tmp_workspace / "reports" / "frozen" / "manifest.json").is_file()

def test_freeze_check_detects_stale(tmp_workspace):
    from vivarium_workbench.cli import main
    main(["freeze", "--workspace", str(tmp_workspace)])
    assert main(["freeze", "--workspace", str(tmp_workspace), "--check"]) == 0
    spec = next((tmp_workspace / "composites").glob("*.yaml"))
    spec.write_text(spec.read_text() + "\n# edit\n")
    assert main(["freeze", "--workspace", str(tmp_workspace), "--check"]) == 1
```

- [ ] **Step 2: Run to verify fail** — `pytest tests/test_freeze_cli.py -v` → FAIL (unknown verb).
- [ ] **Step 3: Implement `cmd_freeze` + parser** — mirror `cmd_gen_readme`/`p_genrdm`: `--workspace` (default `.`), `--check` (store_true); `--check` → `check_drift`, print the reason, return 0/1; else `freeze_workspace`, print the result summary, return 0.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_freeze_cli.py -v` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(cli): vivarium-workbench freeze [--check]"`

---

### Task 4: `publish --frozen` reads the enumeration layer (strict)

**Files:**
- Modify: `vivarium_workbench/publish.py` — `build_bundle(...)` add `frozen: bool = False`
  (~990); `main()` add `--frozen` + auto-detect via `frozen_available` (~2230 argparse);
  the six enumeration call sites (`build_registry` 1621, `build_catalog` 1285/1319,
  `composites_data` 1353, `build_audit` 1344, `list_visualization_classes` 1614,
  `enumerate_data_sources`) + the per-run `discover_all_composites` annotation (~1570)
- Test: `tests/test_publish_frozen.py`

**Interfaces:**
- Consumes: `frozen.read_frozen`, `frozen.frozen_available` (Task 1); the committed
  `reports/frozen/*.json` written by Task 2/3.
- Produces: `build_bundle(..., frozen=False)`; a frozen branch at each enumeration
  site: `data = frozen.read_frozen(ws_root, "<name>") if frozen else <live builder>`.
  For the per-run annotation, the composite-id set comes from
  `read_frozen(ws_root,"composites")["composites"]` ids, not the worker.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_publish_frozen.py
def test_frozen_publish_matches_live_enumeration(tmp_workspace, tmp_path):
    from vivarium_workbench.cli import main as cli
    from vivarium_workbench.publish import build_bundle
    import json
    cli(["freeze", "--workspace", str(tmp_workspace)])
    out_live = tmp_path / "live"; out_frozen = tmp_path / "frozen"
    build_bundle(tmp_workspace, out_live)                     # live
    build_bundle(tmp_workspace, out_frozen, frozen=True)      # frozen
    for rel in ("api/registry.json", "api/catalog.json"):
        assert json.loads((out_live/rel).read_text()) == json.loads((out_frozen/rel).read_text())

def test_frozen_refuses_when_manifest_missing(tmp_workspace, tmp_path):
    from vivarium_workbench.publish import build_bundle
    import pytest
    (tmp_workspace/"reports"/"frozen").exists() and __import__("shutil").rmtree(tmp_workspace/"reports"/"frozen")
    with pytest.raises(Exception):   # strict: no silent blank bundle
        build_bundle(tmp_workspace, tmp_path/"o", frozen=True)

def test_frozen_refuses_on_corrupt_file(tmp_workspace, tmp_path):
    from vivarium_workbench.cli import main as cli
    from vivarium_workbench.publish import build_bundle
    import pytest
    cli(["freeze", "--workspace", str(tmp_workspace)])
    (tmp_workspace/"reports"/"frozen"/"registry.json").write_text("{ not json")
    with pytest.raises(Exception):
        build_bundle(tmp_workspace, tmp_path/"o", frozen=True)

def test_live_publish_unchanged(tmp_workspace, tmp_path):
    from vivarium_workbench.publish import build_bundle
    build_bundle(tmp_workspace, tmp_path/"o")   # default path still works
    assert (tmp_path/"o"/"api"/"registry.json").is_file()
```

- [ ] **Step 2: Run to verify fail** — `pytest tests/test_publish_frozen.py -v` → FAIL (`frozen` kw unknown).
- [ ] **Step 3: Implement the frozen branch** — thread `frozen` from `main()`/`--frozen` (auto-detect `frozen_available`) into `build_bundle`; at each enumeration site read the committed file when `frozen`. `read_frozen` raising `FrozenModeViolation` on a missing/corrupt enumeration file propagates out of the per-builder `try/except Exception` (it's BaseException) → strict refusal. Keep the live branch untouched.
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_publish_frozen.py -v` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(publish): --frozen reads enumeration from committed freeze (strict)"`

---

### Task 5: Forbid the env-worker in frozen mode + degrade per-composite

**Files:**
- Modify: `vivarium_workbench/publish.py` — call `forbid_pool`/`allow_pool` around the
  frozen build; guard the live `resolve_composite` (1381) / `attach_process_docs` (1393)
  / `resolve_composite_for_request` (1437) / `build_inner_states_for` (1534) fallbacks
  so frozen mode skips them (degrade to committed-only) instead of calling the worker
- Test: `tests/test_publish_frozen_noimport.py`

**Interfaces:**
- Consumes: `env_worker_pool.forbid_pool/allow_pool`, `frozen.FrozenModeViolation`
  (Task 1).

- [ ] **Step 1: Write failing tests**

```python
# tests/test_publish_frozen_noimport.py
def test_frozen_publish_spawns_no_worker(tmp_workspace, tmp_path, monkeypatch):
    from vivarium_workbench.cli import main as cli
    from vivarium_workbench.publish import build_bundle
    from vivarium_workbench.lib import env_worker_pool as ewp
    cli(["freeze", "--workspace", str(tmp_workspace)])
    calls = []
    monkeypatch.setattr(ewp.WorkerPool, "call",
                        lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("worker used")))
    build_bundle(tmp_workspace, tmp_path/"o", frozen=True)   # must not touch the worker
    assert calls == []

def test_composite_without_state_degrades(tmp_workspace, tmp_path):
    # remove any committed composite-state so a frozen publish can't resolve it live
    import shutil, json
    from vivarium_workbench.cli import main as cli
    from vivarium_workbench.publish import build_bundle
    cli(["freeze", "--workspace", str(tmp_workspace)])
    css = tmp_workspace/"reports"/"composite-state"
    if css.exists(): shutil.rmtree(css)
    build_bundle(tmp_workspace, tmp_path/"o", frozen=True)    # still succeeds
    comps = json.loads((tmp_path/"o"/"api"/"composites.json").read_text())["composites"]
    assert all(c.get("has_wiring") in (False, None) for c in comps)
```

- [ ] **Step 2: Run to verify fail** — `pytest tests/test_publish_frozen_noimport.py -v` → FAIL (worker still called).
- [ ] **Step 3: Implement** — in `build_bundle`, when `frozen`, wrap the body in
  `forbid_pool("publish --frozen")` / `allow_pool()` (try/finally); at the per-composite
  live-resolve sites, `if frozen: continue` (skip live resolution — committed overrides
  already handled above; absence → `has_wiring=False` as today).
- [ ] **Step 4: Run to verify pass** — `pytest tests/test_publish_frozen_noimport.py -v` → PASS.
- [ ] **Step 5: Full suite + lint/type** — `pytest -q`; `uv run ruff check vivarium_workbench`; `uv run mypy`. Expected: PASS (no regression to the live path).
- [ ] **Step 6: Commit** — `git commit -m "feat(publish): forbid env-worker in --frozen; degrade unresolved composites"`

---

### Task 6: Wire v2ecoli + sms-ecoli (cross-repo, after workbench@main has the feature)

**Files (in each workspace repo, own worktree + PR):**
- Run `vivarium-workbench freeze --workspace .`; commit `reports/frozen/` + the
  resolve-based `reports/composite-*/` it produced.
- Modify `.github/workflows/publish-dashboard.yml`: build step → `… publish --frozen`.
- Add a `freeze --check` step to the workspace's own CI (fails if a composite
  changed without a re-freeze).

**Interfaces:** consumes the shipped workbench `freeze` + `publish --frozen`.

- [ ] **Step 1** Generate + commit the freeze on the machine with the ParCa cache
  (v2ecoli) / the resolving venv (sms-ecoli — spec O2: resolves locally).
- [ ] **Step 2** Point `publish-dashboard.yml` at `publish --frozen`; add the
  `freeze --check` CI step.
- [ ] **Step 3** Trigger the publish; verify it completes on the standard runner
  (memory stays flat; no OOM) and the bundle's composites are explorable.
- [ ] **Step 4** Open the PR in each workspace repo.

---

### Task 7: viva-template scaffolding (follow-up, non-blocking)

**Files:** the publish scaffolder in viva-template (its `scripts/publish_dashboard.sh`
+ workflow template).

- [ ] Scaffold the `freeze` step + `publish --frozen` + `freeze --check` into new
  workspaces so they inherit the import-free publish. Tracked as follow-up; not a
  blocker for v2ecoli/sms-ecoli.

---

## Self-Review

1. **Spec coverage:** snapshot artifact + enumeration layer → T2/T3; import-free
   consumption + strict refusal → T4; env-worker-forbidden invariant + graceful
   degrade (O1) → T1/T5; drift manifest bare-computable (Q5) → T2; swallow-proof
   seam (Q1) → T1; resolve-only / no viz runs (Q3) → T2; extra touchpoints (Q4:
   data-sources, per-run annotation, catalog subprocess) → T2 `ENUM_FILES` +
   T4 sites; workspace wiring (O2 sms-ecoli local) → T6; viva-template → T7. All
   spec sections map.
2. **Review Focus:** stale → T4; corrupt JSON → T4; unresolved composite degrades
   → T5; non-finite floats → T2; live regression → T4. All five pinned.
3. **Type consistency:** `FrozenModeViolation`, `read_frozen`, `frozen_available`,
   `forbid_pool`/`allow_pool`, `freeze_workspace`, `drift_manifest`, `check_drift`,
   `build_bundle(..., frozen=…)` used consistently across tasks.
4. **Proportion:** plan ≈ design length; steps carry signatures + test
   names/assertions, bodies only where a format/algorithm needs pinning.
