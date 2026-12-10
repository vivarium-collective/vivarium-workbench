# Unified Tab Surface Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Route every rail tab — workspace pages, study-tool panels, and plugins — through one shared `viv-surface.js` renderer that owns the single implementation of page / dock / window placement.

**Architecture:** Extract the page/dock/window renderer that `plugin-loader.js` already uses into `viv-surface.js`. Each tab registers a *surface descriptor*; `VivSurface.place(id, mode)` renders it. Workspace pages, the 6 study-tool modules, and plugins all register and let `viv-surface` mount them. `rail-placement` collapses to a thin driver. Rolls out in 5 phases, each independently green.

**Tech Stack:** Vanilla JS (no bundler), UMD modules (`module.exports` + global), Node-runnable tests under `tests/js/`, pytest template-text tests under `tests/`.

**Spec:** `docs/superpowers/specs/2026-12-10-unified-tab-surface-design.md`

## Global Constraints

- **No behavior change at default placement.** A user who never customizes sees today's exact layout: same default-active page, same default dock edge per panel, same resize grips, same pop-out behavior. Pin this with a test in every wiring task.
- **One registration path.** After a module is migrated it must NOT also call `VivPanelDock.make()` directly — `viv-surface` owns the mount. A surviving direct `make()` in a migrated module is a defect.
- **UMD contract:** every new/edited static module exports via `module.exports` AND attaches to the global, so `tests/js/*.js` can `require` it and the browser gets the global. Mirror the existing modules (`rail-tabs.js`, `panel-dock.js`).
- **Vanilla JS only**, no new deps. No bundler step.
- **SPA page registration is via the existing contract only:** `id="page-<id>"` on the element, `id` pushed into `window.__vivPluginPages`, rail link drives `window._switchPage(id)`. Do not modify `walkthrough.js`'s router contract.
- **Per-workspace store** key `viv.rail.placement.<ws>` (ws = `window._workspaceName || 'default'`) — reuse, do not rename.
- **No AI attribution** in commits or PR (per repo CLAUDE.md / user instructions): no `Co-Authored-By` trailers, no generated-with footers.
- **`report.py` asset stamp:** any new `static/*.js` that must bust cache goes into the `_chat_stamp` mtime tuple in `lib/report.py`, and any new `<script>` include goes in `templates/index.html.j2` after `rail-customize.js` and before `rail-placement.js` (load order: surface → tabs/bootstrap → placement).

## Review Focus

- **Default-user layout drift** — a page that was default-active isn't, or a panel's default dock edge/resize grip changed. *Test: Task 5 and each Task 6–11 assert the migrated tab's default mode renders identically (dock edge, grip present, not auto-opened unless it was).* 
- **Dual-representation tab (studies has both `#page-studies` and `#viv-studies-panel`)** renders exactly one representation in any mode. *Test: Task 6 asserts placing studies as page closes/omits the panel, and as dock omits the page.*
- **Window-mode for a workspace page** shows the page full-window in the popped window, not a blank panel area. *Test: Task 4 asserts `initPopout` for a paged surface sets `viv-popout-pagemode` + calls `_switchPage`; Task 5 asserts a page's rail entry in window mode calls `popout(id)`.*
- **`code` placed as window** still carries its address/composite through the pop-out. *Test: Task 11 asserts the `popout` override is forwarded, not the bare `popout(id)`.*
- **Script-order independence** — a `register()` call that runs before `viv-surface` finishes init and one that runs after both get placed. *Test: Task 1 asserts late registration still places.*
- **Plugin in each mode still loads** after the fold-in. *Test: Task 12 runs the existing plugin-loader test + a page/dock/window manifest fixture.*

---

### Task 1: `viv-surface.js` — registry + deferred placement

**Files:**
- Create: `vivarium_workbench/static/viv-surface.js`
- Test: `tests/js/test_viv_surface.js`

**Interfaces:**
- Produces:
  - `VivSurface.register(desc)` where `desc = {id, label?, icon?, group?, el?, elSelector?, build?, defaultMode, allowedModes?, side?, resizeHandle?, popout?, launcherSel?}`. Stores the descriptor; if init already ran, places it immediately (script-order independence).
  - `VivSurface.surfaces()` → array of registered descriptors (read for tests + `rail-placement-ui`).
  - `VivSurface.get(id)` → one descriptor or null.
  - `VivSurface.place(id, mode)` — defined as a no-op stub in this task (real transforms land in Tasks 2–4); exported so later tasks fill it.
  - `VivSurface._init()` — resolves each surface's effective mode (stored override from `viv.rail.placement.<ws>` else `defaultMode`) and calls `place`; bound to run once on DOMContentLoaded (or immediately if already loaded), and re-entrant-safe.
- Consumes: `window.VivPanelDock` (Tasks 3–4), `window._switchPage` / `window.__vivPluginPages` (Task 2) — not yet in this task.

- [ ] **Step 1: Write failing test** `tests/js/test_viv_surface.js`
  - `register` then `surfaces()` returns it; `get(id)` resolves.
  - A `register` call made AFTER `_init()` has run triggers a `place` (spy on `place`): `assert` placed-late.
  - A `register` made BEFORE `_init()` is placed when `_init()` runs.
  - Effective-mode resolution: with `viv.rail.placement.ws` = `{foo:'dock'}` and `foo.defaultMode==='page'`, `_init` calls `place('foo','dock')`; with no override, `place('foo','page')`.
- [ ] **Step 2: Run test, verify it fails** (`node tests/js/test_viv_surface.js`) — Expected: `VivSurface is not defined`.
- [ ] **Step 3: Implement `viv-surface.js`** registry + `register`/`surfaces`/`get`/`place`-stub/`_init` with a localStorage shim read (mirror `rail-placement.js`'s store read). Place is a stub that records calls.
- [ ] **Step 4: Run test, verify pass.**
- [ ] **Step 5: Commit** (`feat(rail): viv-surface registry + deferred placement`).

### Task 2: `place(id, 'page')` transform

**Files:**
- Modify: `vivarium_workbench/static/viv-surface.js`
- Test: `tests/js/test_viv_surface_page.js`

**Interfaces:**
- Consumes: Task 1 registry; `window.__vivPluginPages`, `window._switchPage`, `#viv-content`.
- Produces: `place(id,'page')` relocates `desc.el` into `#viv-content`, sets `id='page-'+id`, class `page`, `data-page=id`, strips any `.vp-titlebar`/`vp-has-titlebar`; pushes `id` into `__vivPluginPages`; makes the rail launcher a `menu-link` with `data-page` whose click calls `_switchPage(id)`. (Generalizes `plugin-loader.makePageView` to an existing element.)

- [ ] **Step 1: Write failing test** — register a panel-only surface `cycle` (el `#viv-cycle-panel`), `place('cycle','page')`:
  - `el.id === 'page-cycle'`, parent is `#viv-content`, `data-page==='cycle'`.
  - `__vivPluginPages` includes `'cycle'`.
  - launcher has `data-page==='cycle'`; clicking it calls `_switchPage` (spy) with `'cycle'`.
  - A surface already on a `#page-*` element (workspace page) is left in place (not duplicated) but still gets the launcher wiring + allowlist entry.
- [ ] **Step 2: Run, verify fails.**
- [ ] **Step 3: Implement** the page branch of `place`.
- [ ] **Step 4: Run, verify pass.**
- [ ] **Step 5: Commit.**

### Task 3: `place(id, 'dock')` transform

**Files:**
- Modify: `vivarium_workbench/static/viv-surface.js`
- Test: `tests/js/test_viv_surface_dock.js`

**Interfaces:**
- Consumes: `window.VivPanelDock.make`.
- Produces: `place(id,'dock')` calls `VivPanelDock.make({panel: desc.el, key: id, label, launcher, resizeHandle: desc.resizeHandle, docks: ['left','right','bottom','top'], defaultDock: desc.side||'left', popout: desc.popout || (()=>VivPanelDock.popout(id)), onOpen: desc.build})` and returns the `ctl`. Rail launcher click toggles the ctl. The returned `ctl` is handed back from `register` (so a migrated module can keep any `_open<X>Panel` global).
- `register(desc)` returns `{ctl}` (ctl null until docked) — update the Task 1 return contract: `register` returns a handle object whose `.ctl` is populated when/if the surface is docked.

- [ ] **Step 1: Write failing test** (fake `VivPanelDock` recording `make` opts) — `place('studies','dock')` calls `make` with `key==='studies'`, `panel===el`, `defaultDock` from `side`, `popout` present, `onOpen===build`; launcher click toggles the returned ctl.
- [ ] **Step 2–4: fail → implement dock branch → pass.**
- [ ] **Step 5: Commit.**

### Task 4: `place(id, 'window')` + `initPopout()` + pagemode CSS

**Files:**
- Modify: `vivarium_workbench/static/viv-surface.js`
- Modify: `vivarium_workbench/static/panel-dock.js` (delegate unknown pop-out kinds to `VivSurface.initPopout`)
- Modify: `vivarium_workbench/static/style.css` (`viv-popout-pagemode`)
- Test: `tests/js/test_viv_surface_window.js`

**Interfaces:**
- Consumes: `VivPanelDock.popout`, `window._switchPage`.
- Produces:
  - `place(id,'window')`: rail launcher becomes a button whose click calls `desc.popout ? desc.popout() : VivPanelDock.popout(id)`; nothing is docked/paged in the main window.
  - `VivSurface.initPopout()`: in a `?popout=<id>` window where `<id>` is a registered surface, rehydrate — a **paged** surface (defaultMode/page-capable) adds body class `viv-popout-pagemode` and calls `_switchPage(id)`; a **panel** surface opens its panel (via its ctl/`build`). `panel-dock.js:initPopout` calls `VivSurface.initPopout()` as the fallback after its known kinds (so plugins/pages route through it).
  - CSS: `body.viv-popout.viv-popout-pagemode .viv-content{display:block!important}` and `… .page:not(.active){display:none!important}` (un-hide the page area for a paged pop-out; rail/topbar stay hidden by the base `viv-popout` rules).
- Consumes/updates: `tests/test_rail_structure.py` gains an assertion that `viv-popout-pagemode` CSS exists.

- [ ] **Step 1: Write failing test** — `place('simulations','window')`: launcher click calls `VivPanelDock.popout` (spy) with `'simulations'`. `initPopout()` with `location.search='?popout=simulations'` and `simulations` registered as a paged surface: body gets `viv-popout-pagemode` and `_switchPage` (spy) called with `'simulations'`. A `code` surface with a `popout` override: window click calls the override, not bare `popout(id)`.
- [ ] **Step 2: Run, verify fails.**
- [ ] **Step 3: Implement** window branch + `initPopout` + panel-dock fallback hook + CSS.
- [ ] **Step 4: Run, verify pass** (JS) and add/greenen the `tests/test_rail_structure.py` pagemode assertion.
- [ ] **Step 5: Commit.**

### Task 5: Wire the workspace pages (Phase 2)

**Files:**
- Create: `vivarium_workbench/static/rail-surface-bootstrap.js` (registers built-in surfaces from `rail-tabs`)
- Modify: `vivarium_workbench/static/rail-placement.js` (delegate to `VivSurface.place` for overridden tabs)
- Modify: `vivarium_workbench/templates/index.html.j2` (include `viv-surface.js` + bootstrap, in load order)
- Modify: `vivarium_workbench/lib/report.py` (stamp new JS)
- Test: `tests/js/test_rail_surface_bootstrap.js`, update `tests/js/test_rail_placement.js`

**Interfaces:**
- Consumes: `VivRailTabs` (the `rail-tabs.js` registry), `VivSurface.register/place`.
- Produces: the bootstrap iterates `VivRailTabs` WORKSPACE entries and `VivSurface.register({id, el: resolve(pageSel), defaultMode:'page', allowedModes, group:'workspace', launcherSel: railSel})`. `rail-placement.apply()` now, for each tab whose stored mode ≠ `defaultMode`, calls `VivSurface.place(id, mode)` (replacing its own `applyOne` DOM work for pages in this task; study-tool/plugin paths still handled by the old controller until their phases).

- [ ] **Step 1: Write failing test** — bootstrap registers all WORKSPACE pages with `defaultMode:'page'`; default `apply()` leaves them as pages (default-active page unchanged); a page with stored mode `'dock'` triggers `VivSurface.place(id,'dock')` (spy); `'window'` → `place(id,'window')`.
- [ ] **Step 2: fail.**
- [ ] **Step 3: implement** bootstrap + delegate page tabs in `rail-placement`; add script includes + report stamp.
- [ ] **Step 4: pass**; run `tests/test_rail_structure.py` (scripts-included assertions updated).
- [ ] **Step 5: Commit.**

### Tasks 6–11: Migrate the study-tool modules (Phase 3)

Each task converts one module's `init()` from `ctl = VivPanelDock.make({…})` to `const {ctl} = VivSurface.register({… el, build/onOpen, defaultMode:'dock', side, resizeHandle, popout, launcherSel …})`, keeping the module's content/build/context-sync and any `_open<X>Panel` global (now from the returned `ctl`). After each: the module must contain NO direct `VivPanelDock.make()` call.

For every task 6–11:
- [ ] **Step 1:** Write/extend `tests/js/test_<module>_surface.js`: at default, the surface registers with `defaultMode:'dock'`, `side` equal to the edge the module used today, `resizeHandle` forwarded, and (if applicable) its `_open<X>Panel` global still opens it. Assert no `VivPanelDock.make(` remains in the module source (read the file, regex).
- [ ] **Step 2:** Run, verify fail.
- [ ] **Step 3:** Convert the `make()` call site to `register()`.
- [ ] **Step 4:** Run, verify pass; run the full `tests/js` suite + `tests/test_rail_structure.py`.
- [ ] **Step 5:** Commit.

- **Task 6:** `studies-panel.js:129` (`studies`, has a `#page-studies` twin → dual-representation test: placing page omits the panel, placing dock omits the page).
- **Task 7:** `registry-panel.js:299` (`registry`).
- **Task 8:** `chat.js:1178` (`chat`/`ai`; `launcherSel` `#viv-ai-toggle`; context-sync preserved).
- **Task 9:** `discovery-cycle.js:1621` (`cycle`).
- **Task 10:** `study-panel.js:65` (`study`).
- **Task 11:** `process-code.js:545` (`code`; pass the existing address/composite pop-out as the `popout` override; `defaultMode:'dock'`).

### Task 12: Fold plugins onto `VivSurface` (Phase 4)

**Files:**
- Modify: `vivarium_workbench/static/plugin-loader.js` (`loadOne`'s mode switch → `VivSurface.register`)
- Test: update `tests/js/test_plugin_loader*.js` (if present) + add a page/dock/window manifest fixture test

**Interfaces:**
- Consumes: `VivSurface.register`.
- Produces: `loadOne` replaces `makeWindowLauncher`/`makePageView`/`makePanel` dispatch with `VivSurface.register({id: 'plugin-'+spec.id (page) | spec.id, el: created panel/page body, build: ()=>renderInto(ctx, spec.entry), defaultMode: spec.mode||'dock', icon, side: spec.side, launcher})`. Icon/`panelContext`/API plumbing stay in `plugin-loader`.

- [ ] **Step 1:** Write failing test — a manifest with one `mode:'page'`, one `'dock'`, one `'window'` plugin loads and each registers a surface with the right `defaultMode`; existing plugin-loader behavior test still green.
- [ ] **Step 2–4:** fail → implement → pass (full `tests/js`).
- [ ] **Step 5:** Commit.

### Task 13: Cleanup — strip superseded override internals (Phase 5)

**Files:**
- Modify: `vivarium_workbench/static/rail-placement.js` (remove `makePageFromPanel`, `ensureDocked`, `setRailAs*`, `closeDockTwin`, `setRailAsWindowLauncher` now in `viv-surface`; controller becomes: read store → `VivSurface.place` per overridden tab)
- Modify: tests to drop assertions on the removed internals; keep the user-facing behavior assertions (now satisfied via `viv-surface`)
- Test: full `tests/js` + `tests/test_rail_structure.py`

- [ ] **Step 1:** Write/adjust tests so the behavior (page/dock/window placement of a tab) is asserted through `VivSurface`, and the `rail-placement` controller test asserts only that it reads the store and delegates to `VivSurface.place`.
- [ ] **Step 2:** Run — the old internal tests referencing removed functions fail (expected).
- [ ] **Step 3:** Remove the dead internals; thin the controller.
- [ ] **Step 4:** Full `tests/js` + `tests/test_rail_structure.py` green; grep confirms no dangling references to removed symbols.
- [ ] **Step 5:** Commit.
