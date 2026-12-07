# Plugin Capabilities + Explore→Plugins Migration — Phase 2a Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give workbench plugins declared capabilities + automatic context injection, fold the `workbench_viewers` contributed-viewer mechanism (and the built-in Simularium / saved-viz surfaces) into the plugin system behind a bridge, migrate Blueprint Studio as the proof, remove the Explore tab, and snapshot plugins into the published read-only bundle — with the full view inventory preserved live and offline.

**Architecture:** Plugins stay in-process (`vivarium_workbench.plugins` entry-point → `WorkbenchPlugin.register(reg)` → `PluginContributions` → loader wires router/static/manifest). This phase adds (1) a `capabilities` declaration recorded into the manifest, (2) a backend `plugin_access` FastAPI dependency yielding scoped accessors (runs/registry/graph) present only if declared, (3) a frontend `VivContext` + an extended `panelContext()` that injects the current `{run, study, investigation}` and auto-attaches it to plugin API calls, (4) a built-in `viewers_bridge` plugin that surfaces `workbench_viewers` + built-in Simularium + saved-viz/report-cards as panels, (5) Explore-tab removal, (6) a published-bundle plugin-snapshot path, and (as the cross-repo proof) (7) Blueprint Studio converted to a first-class plugin.

**Tech Stack:** Python 3.12 + FastAPI (in-process plugin routers, `lib/` helpers, env-worker pool), vanilla JS (no bundler; `plugin-loader.js`, `data-source.js`), pytest static-parse + `inproc_client`, Node DOM-stub JS tests (`scripts/run_js_tests.sh`).

**Spec:** docs/superpowers/specs/2026-12-06-plugin-capabilities-explore-migration-design.md

## Global Constraints

- **Depends on Phase 1** (PR #1884 — plugin rail EXTENSIONS, `plugin-loader.js`, `panelContext()`). This branch is cut from `feat/sidebar-nav-redesign`; **rebase onto `origin/main` once #1884 merges** before finishing.
- **Capabilities are not a security sandbox** — plugins run in-process. Declared capabilities only (a) wire accessors + context and (b) surface consent in the manifest/Catalog. AI route exclusion stays the separate explicit `reg.ai_excluded([...])`.
- **Workspace Python never runs in the HTTP process** — contributed-viewer discovery/launch stays in the env worker (`analysis_viewers`).
- **`/contributed-viewer/<pkg>/` keeps serving** — the 3D viewer's pack files + per-pack config depend on it.
- No AI attribution in commits/PRs. Dedicated worktree. Squash-merge to main.
- `plugin-loader.js` must stay fail-soft: a plugin panel's render error never breaks the page; an unreachable manifest degrades (live → no-op; snapshot → read bundle).

## Review Focus

- **Undeclared access truly absent:** a plugin that did not declare `registry:run` must be *unable* to reach `access.registry.run` (attribute missing), not merely hidden — Task 2 tests this directly.
- **No-context panels:** a panel opened on a page with no selected run (`ctx.context` empty) must still work — accessor enumeration available, default run simply absent, no exception — Task 2/3.
- **Env-worker unavailable:** the bridge must degrade to zero rows (never crash), matching `viewers_public`'s existing best-effort contract — Task 4.
- **Offline live-backend panels:** a published-bundle panel that needs `registry:run` must degrade view-only (no error), like today's Launch buttons — Task 6.
- **Explore removal leaves no live-reference:** removing `_showExplore`/`#page-visualizations` must not strand a rail link, nav case, or JS call that throws — Task 7.

---

## Task 1: Capability declaration + manifest surfacing

**Files:**
- Modify: `vivarium_workbench/plugins/base.py` (add `capabilities` to `PluginContributions` + `PluginRegistry`)
- Modify: `vivarium_workbench/plugins/loader.py:38` (`_manifest_entry` — include capabilities)
- Test: `tests/test_plugin_capabilities.py` (new)

**Interfaces:**
- Produces: `PluginContributions.capabilities: list[str]`; `PluginRegistry.capabilities(caps: list[str]) -> None` (validates against the known set `{"runs.db:read","registry:read","registry:run","investigation-graph:read"}`, raising `ValueError` on an unknown name); manifest entry gains `"capabilities": [...]`.

- [ ] **Step 1: Write failing tests** — `test_registry_records_declared_capabilities` (a plugin calling `reg.capabilities(["runs.db:read"])` → `contributions().capabilities == ["runs.db:read"]`); `test_unknown_capability_rejected` (`reg.capabilities(["bogus"])` raises `ValueError`); `test_manifest_includes_capabilities` (`build_manifest` entry has `capabilities`).
- [ ] **Step 2: Run tests, verify they fail** — `pytest tests/test_plugin_capabilities.py -v` → FAIL (no `capabilities` attr).
- [ ] **Step 3: Implement** `capabilities` field + `PluginRegistry.capabilities()` with the known-set guard, and add `"capabilities": list(c.capabilities)` to `_manifest_entry`.
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit** (`feat(plugins): declare capabilities on the plugin contract + manifest`).

## Task 2: Backend scoped accessors + `plugin_access` dependency

**Files:**
- Create: `vivarium_workbench/plugins/access.py` (the accessor + `plugin_access` dependency factory)
- Modify: `vivarium_workbench/plugins/loader.py` (record each plugin's capabilities where routers can resolve them; register the dependency)
- Test: `tests/test_plugin_access.py` (new)

**Interfaces:**
- Consumes: `PluginContributions.capabilities` (Task 1); existing `lib` helpers — `run_registry`/`simulations_index` (enumerate+read runs), `catalog`/`composite_runs`/`run_runner` (registry read + live-run), `investigations` (graph).
- Produces: `PluginAccess` with attributes present **iff** declared:
  - `runs` (always-on-if-`runs.db:read`): `.list(study=None) -> list[dict]`, `.read(run_id) -> dict`, `.context_run -> str|None` (the injected default).
  - `registry` (if `registry:read`): `.composites() -> list[dict]`, `.processes() -> list[dict]`; plus `.run(composite, params) -> dict` **only if** `registry:run`.
  - `graph` (if `investigation-graph:read`): `.get(investigation=None) -> dict`.
  - `context -> dict` (`{run, study, investigation}`) always present.
  - Factory `plugin_access(name: str)` → FastAPI dependency reading context from request query params (`study`,`run`,`investigation`) and the plugin's recorded capabilities.

- [ ] **Step 1: Write failing tests** — `test_declared_accessor_present_undeclared_absent` (a fixture plugin declaring `["runs.db:read"]` → `hasattr(access,'runs')` true, `hasattr(access,'registry')` false); `test_registry_run_gated` (declares `registry:read` only → `access.registry.run` missing; declares `registry:run` → present); `test_runs_enumerate_and_context_default` (`.list()` returns all runs; `.context_run` == the injected `run` query param, `None` when absent, no error); `test_graph_requires_capability`.
- [ ] **Step 2: Run tests, verify they fail.**
- [ ] **Step 3: Implement** `PluginAccess` (build attributes conditionally from the declared set; accessors delegate to the lib helpers scoped to `ws_root` + context) and `plugin_access` reading context from the request. Enumeration always available under `runs.db:read`; context is a default, never a hard filter.
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit** (`feat(plugins): scoped capability accessors + plugin_access dependency`).

## Task 3: Frontend context injection (`VivContext` + `panelContext`)

**Files:**
- Create: `vivarium_workbench/static/viv-context.js` (current-context store + change events)
- Modify: `vivarium_workbench/static/plugin-loader.js:40` (`panelContext` — add `context` + `onContextChange`; `api()` auto-attaches context params)
- Modify: `vivarium_workbench/templates/index.html.j2` (include `viv-context.js` before `plugin-loader.js`)
- Test: `tests/js/test_viv_context.js`, `tests/js/test_plugin_loader_context.js` (new)

**Interfaces:**
- Consumes: SPA route (`location.hash` → study/investigation page) + the selected-run hash seam used by `study-detail.js`.
- Produces: `global.VivContext` = `{ get(): {run,study,investigation}, set(partial), onChange(cb): unsubscribe }`, updated on `hashchange` + run selection. `panelContext(name, el)` gains `ctx.context` (snapshot) and `ctx.onContextChange(cb)`; `ctx.api(path, opts)` appends `?study=&run=&investigation=` from the current context.

- [ ] **Step 1: Write failing tests** — `test_viv_context.js`: `get()` reflects a set hash; `onChange` fires on update; unsubscribe stops it. `test_plugin_loader_context.js`: `panelContext().context` equals `VivContext.get()`; `ctx.onContextChange` re-fires on change; `ctx.api('/x')` fetches a URL carrying the context query params (assert via a fetch stub).
- [ ] **Step 2: Run tests, verify they fail** — `node tests/js/test_viv_context.js` etc.
- [ ] **Step 3: Implement** `viv-context.js` and extend `panelContext`; wire the template include.
- [ ] **Step 4: Run `bash scripts/run_js_tests.sh`, verify pass.**
- [ ] **Step 5: Commit** (`feat(plugins): inject current run/study/investigation context into panels`).

## Task 4: `viewers_bridge` built-in plugin — `workbench_viewers` → rows/panels

**Files:**
- Create: `vivarium_workbench/plugins/viewers_bridge/` (plugin package: `__init__.py` plugin class, `router.py`, `static/bridge.js`, `ui-manifest.json`)
- Modify: plugin discovery to register built-in plugins (if not already — confirm in `plugins/discovery.py`)
- Test: `tests/test_viewers_bridge.py`, `tests/js/test_viewers_bridge_panel.js` (new)

**Interfaces:**
- Consumes: `lib.analysis_viewers.viewers_public(ws_root)` + `resolve_launch(...)` (env-worker); `panelContext` context (Task 3); `plugin_access` (Task 2).
- Produces: one manifest panel per discovered viewer; a router endpoint `GET /api/plugins/viewers-bridge/viewers` returning the JSON-safe descriptors for the current context, and `POST .../launch` delegating to `resolve_launch` with the injected `{study,run}`. `bridge.js` renders launcher viewers (button → launch URL) and embed/embed-3d/embed-simularium viewers (mount declared assets).

- [ ] **Step 1: Write failing tests** — `test_viewers_bridge.py`: with a fixture workspace exposing a `workbench_viewers` stub, `/api/plugins/viewers-bridge/viewers` lists it; `launch` passes the context `{study,run}` through to `resolve_launch`; an **unavailable env worker yields `[]`, not a 500**. `test_viewers_bridge_panel.js`: given a descriptor list, `bridge.js` renders a launcher row and an embed mount (DOM-stub).
- [ ] **Step 2: Run tests, verify they fail.**
- [ ] **Step 3: Implement** the bridge plugin (router + static + manifest) and register it as a built-in.
- [ ] **Step 4: Run pytest + JS tests, verify pass.**
- [ ] **Step 5: Commit** (`feat(plugins): viewers_bridge surfaces workbench_viewers as plugin panels`).

## Task 5: Built-in Simularium + saved-viz/report-card panels

**Files:**
- Modify: `vivarium_workbench/plugins/viewers_bridge/` (add built-in Simularium embed + a saved-visualizations panel)
- Modify: `vivarium_workbench/plugins/viewers_bridge/router.py` (endpoints reusing `lib.analysis_tools.builtin_tools`/`_simularium_candidates` + `lib.saved_visualizations.build_saved_visualizations`)
- Test: `tests/test_viewers_bridge_builtins.py`, extend `tests/js/test_viewers_bridge_panel.js`

**Interfaces:**
- Consumes: `lib.analysis_tools.builtin_tools()` + simularium candidate discovery; `lib.saved_visualizations.build_saved_visualizations(ws_root)` (`{saved, report_cards}`).
- Produces: a Simularium embed panel (requires `simularium` candidates) and a "Saved visualizations" panel listing 3D scene packs (`/contributed-viewer/<pkg>/` links) + report cards (`viz/report_card/*.html`).

- [ ] **Step 1: Write failing tests** — `test_viewers_bridge_builtins.py`: the bridge exposes the Simularium viewer only when a `*.simularium` candidate exists; the saved-viz endpoint returns the `{saved, report_cards}` payload for a fixture with a `*.pack.json` + a report card. JS: the saved-viz panel renders a pack link + a report-card link.
- [ ] **Step 2: Run tests, verify they fail.**
- [ ] **Step 3: Implement** the two built-in panels reusing the existing lib discovery (no new scan logic).
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit** (`feat(plugins): bridge built-in Simularium + saved 3D scenes + report cards`).

## Task 6: Published-bundle plugin snapshot

**Files:**
- Modify: `vivarium_workbench/publish.py` (write `api/plugins/manifest.json` + per-plugin static assets; snapshot the bridge's viewer/saved-viz JSON)
- Modify: `vivarium_workbench/static/data-source.js` (serve `/api/plugins/*` from the snapshot offline)
- Modify: `vivarium_workbench/static/plugin-loader.js` (read the snapshot manifest when live manifest is unreachable)
- Test: `tests/test_publish_plugins_snapshot.py`, extend a JS data-source test

**Interfaces:**
- Consumes: `build_manifest` (Task 1); the bridge endpoints (Tasks 4–5); existing `publish._export_saved_visualizations`/`_export_analysis_tools` patterns.
- Produces: bundle files `api/plugins/manifest.json`, `plugins/<name>/<assets>`, and snapshotted bridge payloads; offline `plugin-loader.js` renders panels from them. Live-backend panels (`registry:run`) degrade view-only.

- [ ] **Step 1: Write failing tests** — `test_publish_plugins_snapshot.py`: `build_bundle` writes `api/plugins/manifest.json` + each plugin's assets; the snapshot carries the bridge's saved-viz payload; a `registry:run` plugin is marked view-only in the snapshot. (Reuse the lightweight bundle fixture, not the heavy `v2e-invest` golden.)
- [ ] **Step 2: Run tests, verify they fail.**
- [ ] **Step 3: Implement** the publish export + offline read path.
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit** (`feat(publish): snapshot plugin manifest + panels into the read-only bundle`).

## Task 7: Remove the Explore tab

**Files:**
- Modify: `vivarium_workbench/templates/index.html.j2` (remove the Explore rail link `data-page="visualizations"` + `#page-visualizations` + `analyses-gallery`)
- Modify: `vivarium_workbench/static/walkthrough.js` (remove `_loadAnalysesPage`/`_renderToolCard`/`_showExplore` nav for the Explore page; keep per-study Analyses intact)
- Test: `tests/test_explore_removed.py` (new), update any test asserting the Explore link/page

**Interfaces:**
- Consumes: Tasks 4–5 (every Explore view is now a plugin panel). This task must land **after** a manual + test confirmation that the bridge surfaces the contributed viewers, Simularium, 3D packs, and report cards.

- [ ] **Step 1: Write failing tests** — `test_explore_removed.py`: the rendered template has no `data-page="visualizations"` rail link and no `#page-visualizations`; `grep` of `walkthrough.js` shows no live `_showExplore` reference. Add an assertion that the viewers_bridge panels exist in the manifest (the replacement surface).
- [ ] **Step 2: Run tests, verify they fail** (the link/page still present).
- [ ] **Step 3: Implement** the removal; delete dead JS; fix any now-broken nav case.
- [ ] **Step 4: Run tests** (incl. `scripts/run_js_tests.sh` + a server render smoke) — verify pass and that no console error path remains.
- [ ] **Step 5: Commit** (`feat(rail): remove the Explore tab — its views are plugin panels now`).

## Task 8: Blueprint Studio → first-class plugin (cross-repo proof)

> **Cross-repo:** this task lands in **viva-multicell-blueprint** (its own worktree/branch/PR), not the workbench. It is the end-to-end proof of the contract and is listed here for sequencing; the executor dispatches it against that repo after Tasks 1–3 are available (install the workbench branch editable).

**Files (viva-multicell-blueprint):**
- Create: `viva_multicell_blueprint/plugin.py` (a `WorkbenchPlugin` declaring `capabilities(["registry:run","runs.db:read"])`, `static_dir`, `ui` manifest, `ai_excluded` for the run route), entry-point in `pyproject.toml` (`[project.entry-points."vivarium_workbench.plugins"]`)
- Move: `workspace/reports/assets/blueprint_studio.html` → plugin static; repoint its run call to the plugin route using the granted `access.registry.run` (or a namespaced `/api/plugins/blueprint-studio/run`)
- Remove: `viva_multicell_blueprint/workbench_viewers.py` (superseded)
- Test: repo-local tests for the plugin register() + the run route

**Interfaces:**
- Consumes: workbench Task 1–3 contract (`capabilities`, `plugin_access`, context injection).
- Produces: a rail EXTENSIONS row "Blueprint Studio" that live-runs via `registry:run`, context-aware, surviving in a published bundle view-only.

- [ ] **Step 1: Write failing tests** — plugin `register()` records the two capabilities + the manifest panel; the run route refuses when `registry:run` is absent (served through `plugin_access`); `ai_excluded` lists the run route.
- [ ] **Step 2: Run tests, verify they fail.**
- [ ] **Step 3: Implement** the plugin; move the HTML; delete `workbench_viewers.py`.
- [ ] **Step 4: Run repo tests + a manual end-to-end against the workbench branch, verify pass.**
- [ ] **Step 5: Commit** in viva-multicell-blueprint (`feat: Blueprint Studio as a first-class workbench plugin`).
