# Configurable left rail — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the left rail fully configurable — a responsive "More" overflow so nothing is ever cut off, every item (WORKSPACE icons included) hide/reorder-able, and a per-tab Page / Panel / Window placement mode.

**Architecture:** Three cooperating vanilla-JS modules under `vivarium_workbench/static/`, loaded after the rail renders. A declarative **tab registry** (`rail-tabs.js`) names every built-in tab and its content element(s). A **placement controller** (`rail-placement.js`) reparents a tab's content between the center stage (`page`), a docked `VivPanelDock` panel (`dock`), and a popped-out window (`window`) — mirroring how `plugin-loader.js` already renders plugin panels in those three modes. A **responsive overflow** (`rail-overflow.js`) spills whatever doesn't fit the viewport height into one "⋯ More" box. `rail-customize.js` is extended to include the WORKSPACE group. All state is per-workspace in `localStorage`.

**Tech Stack:** Vanilla ES5-ish JS (UMD `module.exports` + `global.X` like the existing `rail-customize.js`), Jinja template `templates/index.html.j2`, CSS in `templates/index.html.j2`'s `<style>` + `static/*.css`. Tests: `node tests/js/*.js` (with `tests/js/fake_dom.js`) for logic/DOM; `tests/test_rail_structure.py` (pytest) for template structure.

**Spec:** `docs/superpowers/specs/2026-12-10-configurable-rail-design.md`

## Global Constraints

- **No AI attribution** in commits or PR text (no `Co-Authored-By`, no "Generated with" footer).
- **Zero-change default:** with empty `localStorage`, the rail renders and behaves exactly as it does today (same order, same page/panel nature, workspace pages visible). Every new store is an *override* of a default derived from current markup.
- **Per-workspace state**, keyed by `window._workspaceName` (fallback `'default'`): `viv.rail.customize.<ws>` (existing), `viv.rail.placement.<ws>` (new). Never bleed across workspaces.
- **Private-mode safe:** all `localStorage` access wrapped in try/catch (follow `rail-customize.js` `lsGet`/`lsSet`/`lsDel`).
- **Published-bundle safe:** the rail modules must not throw when there is no live backend; guard every optional global (`VivPanelDock`, registry lookups) before use.
- **UMD export** on every new module: `if (typeof module !== 'undefined' && module.exports) module.exports = api; global.X = api;` so `node tests/js/*.js` can `require()` it.
- **Reuse, don't duplicate:** the page/dock/window rendering already exists in `plugin-loader.js` (`makePageView`, `dock.make`, `dock.popout(id)`). Mirror its approach; extract a shared helper only if it comes out clean without touching plugin behavior.
- **Idempotent `apply()`:** placement + overflow apply functions are called repeatedly (load, resize, customize change, after plugins add rows). Re-running must converge, never double-wrap a panel (guard on `.vp-has-titlebar`) or duplicate a page section.

## Review Focus

- **Un-navigable layout:** a user hides every WORKSPACE item → brand, Settings gear, and the "⋯ More" button stay outside the customizable groups and remain visible, and Reset sidebar restores everything. (Task 2 + Task 6 tests.)
- **Mode-switch with no clean teardown:** `VivPanelDock.make()` prepends a titlebar and has no `unmake()`. Switching dock→page on an already-wrapped element must strip the `.vp-titlebar`/`.vp-has-titlebar` and dock classes, not leave a ghost titlebar. (Task 4 idempotency test.)
- **Heterogeneous tabs:** a tab that already has BOTH a `#page-*` and a `#viv-*-panel` (e.g. `studies`) must not render its content twice — the controller shows exactly one representation per mode. (Task 4 test.)
- **Overflow vs. customize interaction:** a customize-hidden item is removed from the rail and must NOT be measured or listed in More; only visible-but-doesn't-fit items overflow. (Task 3 test.)
- **Resize thrash / zero-height:** overflow computed when the rail has 0 height (hidden tab, pre-layout) must not hide everything or loop; guard on a positive measured height. (Task 3 test.)

---

## Task 1: Tab registry (`rail-tabs.js`)

**Files:**
- Create: `vivarium_workbench/static/rail-tabs.js`
- Test: `tests/js/test_rail_tabs.js`

**Interfaces:**
- Produces:
  - `VivRailTabs.TABS` — array of tab descriptors, each `{ id, label, group, pageSel, panelSel, railSel, defaultMode, allowedModes }` where `group ∈ {'workspace','study-tools'}`, `pageSel`/`panelSel` are CSS selectors (either may be null), `railSel` selects the rail entry (`<a>`), `defaultMode ∈ {'page','dock'}`, `allowedModes ⊆ ['page','dock','window']`.
  - `VivRailTabs.get(id)` → descriptor or null.
  - `VivRailTabs.defaultMode(id)` → the descriptor's `defaultMode`.
- Consumes: nothing (pure data + lookups).

Registry contents (derived from current markup — verify each selector exists in `templates/index.html.j2`):

| id | group | pageSel | panelSel | railSel | defaultMode | allowedModes |
|----|-------|---------|----------|---------|-------------|--------------|
| investigations | workspace | `#page-investigations` | — | `.viv-rail-link[data-page="investigations"]` | page | page,dock,window |
| resources | workspace | `#page-resources` | — | `#rail-resources` | page | page,dock,window |
| market | workspace | `#page-market` | — | `.viv-rail-link[data-page="market"]` | page | page,dock,window |
| modules | workspace | `#page-modules` | — | `.viv-rail-link[data-page="modules"]` | page | page,dock,window |
| simulations | workspace | `#page-simulations` | — | `.viv-rail-link[data-page="simulations"]` | page | page,dock,window |
| github | workspace | `#page-github` | — | `.viv-rail-link[data-page="github"]` | page | page,dock,window |
| search | workspace | — | — | `#rail-search` | page | page |
| studies | study-tools | `#page-studies` | `#viv-studies-panel` | `#viv-studies-toggle` | dock | page,dock,window |
| cycle | study-tools | — | `#viv-cycle-panel` | `#viv-cycle-toggle` | dock | page,dock,window |
| registry | study-tools | — | `#viv-registry-panel` | `#viv-registry-toggle` | dock | page,dock,window |
| chat | study-tools | — | `#viv-ai-panel` | `#viv-ai-toggle` | dock | page,dock,window |
| code | study-tools | — | (resolved at runtime by `process-code.js`; `panelSel` null → controller asks the dock by key `code`) | `#viv-code-toggle` | dock | page,dock,window |

- [ ] **Step 1: Write the failing test** (`tests/js/test_rail_tabs.js`)

```js
const assert = require('assert');
const T = require('../../vivarium_workbench/static/rail-tabs.js');
assert.ok(Array.isArray(T.TABS) && T.TABS.length >= 12);
const sim = T.get('simulations');
assert.strictEqual(sim.group, 'workspace');
assert.strictEqual(sim.defaultMode, 'page');
assert.deepStrictEqual(sim.allowedModes, ['page','dock','window']);
assert.strictEqual(T.get('search').allowedModes.join(','), 'page');       // overlay stays page-only
assert.strictEqual(T.get('studies').defaultMode, 'dock');                 // study tools default to dock today
assert.strictEqual(T.get('nope'), null);
console.log('ok test_rail_tabs');
```

- [ ] **Step 2: Run to verify it fails** — `node tests/js/test_rail_tabs.js` → FAIL (cannot find module).
- [ ] **Step 3: Implement `rail-tabs.js`** — the descriptor array above + `get`/`defaultMode`, UMD export `VivRailTabs`.
- [ ] **Step 4: Run to verify it passes** — `node tests/js/test_rail_tabs.js` → `ok`.
- [ ] **Step 5: Commit** — `feat(rail): tab registry describing every built-in tab`.

---

## Task 2: Customize includes the WORKSPACE group

**Files:**
- Modify: `vivarium_workbench/static/rail-customize.js` (remove the two `group === 'workspace'` skips: in `applyCustomize` ~line 68 and `openCustomizePopover` ~line 135; update the header comment invariant)
- Test: `tests/js/test_rail_customize_workspace.js`

**Interfaces:**
- Consumes: existing `loadCustomize`/`saveCustomize`/`applyCustomize` + `ENTRY_SEL`.
- Produces: no new exports; behavior change — WORKSPACE entries are now hideable/reorderable.

- [ ] **Step 1: Write the failing test** — assemble a fake rail (use `tests/js/fake_dom.js`) with a `[data-rail-group="workspace"]` containing `.viv-rail-link` entries with ids; call `applyCustomize(rail, { hidden:['rail-resources'], order:{} })`; assert the resources link gained `viv-rail-hidden`. Second assertion: today's code leaves it visible (this is the RED).

```js
// tests/js/test_rail_customize_workspace.js
const assert = require('assert');
require('./fake_dom.js');                 // sets global.document etc.
const RC = require('../../vivarium_workbench/static/rail-customize.js');
// build rail with workspace group + a #rail-resources link (see fake_dom helpers)
RC.applyCustomize(rail, { hidden: ['rail-resources'], order: {} });
assert.ok(resourcesLink.classList.contains('viv-rail-hidden'), 'workspace item hides');
console.log('ok test_rail_customize_workspace');
```

- [ ] **Step 2: Run to verify it fails** — `node tests/js/test_rail_customize_workspace.js` → FAIL (still visible; workspace skip active).
- [ ] **Step 3: Implement** — delete the `group !== 'workspace'` condition in `applyCustomize`'s hide check and the `if (group === 'workspace') continue;` in `openCustomizePopover`; update the top-of-file invariant comment to describe the new behavior (any item hideable; reachability via More + Reset).
- [ ] **Step 4: Run to verify it passes** — `node …` → `ok`. Also run existing `node tests/js/test_rail_customize*.js` (if present) to confirm no regression.
- [ ] **Step 5: Commit** — `feat(rail): let WORKSPACE icons be hidden/reordered in Customize`.

---

## Task 3: Responsive "More" overflow (`rail-overflow.js`)

**Files:**
- Create: `vivarium_workbench/static/rail-overflow.js`
- Modify: `vivarium_workbench/static/rail-customize.js` — remove the EXTENSIONS-only fixed overflow (`MAX_EXT`, `applyExtensionsOverflow`, the `#viv-rail-ext-more` handler) now superseded by the whole-rail height overflow; keep `computeOverflow` exported (reused) or move it to `rail-overflow.js`.
- Modify: `vivarium_workbench/templates/index.html.j2` — add a `#viv-rail-more` box (a `<button class="viv-rail-more">⋯ More</button>` + a `#viv-rail-more-pop` popover `<ul>`) at the bottom of `.viv-rail-scroll`, after the groups; add CSS `.viv-rail-overflowed{display:none}` and `.viv-rail-more[hidden]`.
- Test: `tests/js/test_rail_overflow.js`

**Interfaces:**
- Consumes: `VivRailTabs` (not required — operates on rail DOM entries directly).
- Produces:
  - `VivRailOverflow.computeFit(entryHeights, available)` → `{ visibleCount }` (pure: how many leading entries fit in `available` px; `available<=0` ⇒ keep all, overflow none — the zero-height guard).
  - `VivRailOverflow.apply(railEl)` → measures entries, marks `.viv-rail-overflowed` on the tail that doesn't fit, populates `#viv-rail-more-pop` with clones/links to the overflowed entries, toggles `#viv-rail-more` hidden when none overflow.
  - `VivRailOverflow.init()` → binds a `ResizeObserver` on `.viv-rail-scroll` + the More button toggle; re-applies on `viv:panel-layout` and after customize/placement changes.

- [ ] **Step 1: Write the failing test** — pure math first:

```js
// tests/js/test_rail_overflow.js
const assert = require('assert');
const O = require('../../vivarium_workbench/static/rail-overflow.js');
// 5 entries of 40px each = 200px; available 150px reserves none here -> 3 fit
assert.deepStrictEqual(O.computeFit([40,40,40,40,40], 150), { visibleCount: 3 });
assert.deepStrictEqual(O.computeFit([40,40,40], 999), { visibleCount: 3 }); // all fit
assert.deepStrictEqual(O.computeFit([40,40,40], 0),   { visibleCount: 3 }); // zero-height guard: keep all
assert.deepStrictEqual(O.computeFit([], 100),         { visibleCount: 0 });
console.log('ok test_rail_overflow');
```

- [ ] **Step 2: Run to verify it fails** — `node tests/js/test_rail_overflow.js` → FAIL.
- [ ] **Step 3: Implement `computeFit`** (pure) and the DOM `apply`/`init` (DOM parts guarded for `typeof document`/`ResizeObserver`). `apply` lists overflowed entries into the More popover; clicking a More item re-dispatches a click on the real rail entry (so page/panel/window activation is unchanged).
- [ ] **Step 4: Run to verify it passes** — `node …` → `ok`.
- [ ] **Step 5: Add a DOM test** — with `fake_dom.js`, build a rail taller than the viewport, call `apply`, assert the tail entries got `.viv-rail-overflowed` and the More popover lists them; a customize-hidden (`.viv-rail-hidden`) entry is neither measured nor listed. Run → `ok`.
- [ ] **Step 6: Commit** — `feat(rail): height-responsive "More" overflow across the whole rail`.

---

## Task 4: Placement store + controller (`rail-placement.js`)

**Files:**
- Create: `vivarium_workbench/static/rail-placement.js`
- Test: `tests/js/test_rail_placement.js`

**Interfaces:**
- Consumes: `VivRailTabs` (Task 1), `VivPanelDock` (`make`, `popout`, `panels`), the SPA router convention (a `.page[data-page=<id>]` under `.viv-main` toggled `.active` by `walkthrough.js:_switchPage`; mirror `plugin-loader.js:makePageView`).
- Produces:
  - `VivRailPlacement.load(ws)` / `save(ws, state)` / `reset(ws)` — store `viv.rail.placement.<ws>` = `{ <tabId>: 'page'|'dock'|'window' }` (try/catch wrapped).
  - `VivRailPlacement.modeOf(id)` → effective mode = store override ?? `VivRailTabs.defaultMode(id)`.
  - `VivRailPlacement.apply(railEl)` — idempotent: for each registry tab, realize `modeOf(id)`:
    - `page`: ensure the tab's content lives in a `.page[data-page=<id>]` under `.viv-main`; if the element currently carries `.vp-has-titlebar` (was a panel), strip the injected `.vp-titlebar` + dock classes first; set the rail entry to a `data-page` nav link.
    - `dock`: ensure the content is wrapped once via `VivPanelDock.make({panel, key:id, label, mainEl, layout, …})` docked; set the rail entry to a dock toggle (`aria-pressed`). Guard against double-wrap on `.vp-has-titlebar`.
    - `window`: same as dock but call `VivPanelDock.popout(id)` (the existing pop-out path used by plugins).
    - Heterogeneous tab (both `pageSel` and `panelSel` exist, e.g. `studies`): show exactly one — hide/detach the unused element.
  - `VivRailPlacement.setMode(id, mode)` — persist + re-`apply` live.

- [ ] **Step 1: Write the failing test** — store + `modeOf` first, then a DOM reparent assertion with `fake_dom.js`:

```js
// tests/js/test_rail_placement.js
const assert = require('assert');
require('./fake_dom.js');
const P = require('../../vivarium_workbench/static/rail-placement.js');
global._workspaceName = 'wsA';
assert.strictEqual(P.modeOf('simulations'), 'page');   // default (empty store) == today
P.save('wsA', { simulations: 'dock' });
assert.strictEqual(P.modeOf('simulations'), 'dock');   // override
P.reset('wsA');
assert.strictEqual(P.modeOf('simulations'), 'page');   // reset -> default
// zero-change default: apply() on empty store leaves #page-simulations a .page (not wrapped)
P.apply(rail);
assert.ok(!pageSimulations.classList.contains('vp-has-titlebar'));
console.log('ok test_rail_placement');
```

- [ ] **Step 2: Run to verify it fails** — `node tests/js/test_rail_placement.js` → FAIL.
- [ ] **Step 3: Implement** store/`modeOf`/`reset` (pure, like `rail-customize.js`) and `apply`/`setMode` (DOM, guarded). Reuse the `plugin-loader.js` page/dock/window approach; stub `VivPanelDock` in the test via `fake_dom.js` or a local fake so `apply` is exercised without the real dock.
- [ ] **Step 4: Idempotency + heterogeneity test** — call `apply` twice with `{studies:'dock'}`; assert `#viv-studies-panel` has exactly one `.vp-titlebar` and `#page-studies` is hidden/detached (not shown alongside). Switch `studies` to `page`; assert the panel's titlebar is stripped and the page representation shows. Run → `ok`.
- [ ] **Step 5: Run to verify it passes** — `node tests/js/test_rail_placement.js` → `ok`.
- [ ] **Step 6: Commit** — `feat(rail): per-tab Page/Panel/Window placement controller`.

---

## Task 5: Settings "Tabs" placement UI

**Files:**
- Modify: `vivarium_workbench/templates/index.html.j2` — add a "Tabs" section to the Settings popover (below "Customize sidebar"): a `#viv-rail-placement-list` container; CSS for a three-segment control `.viv-seg`/`.viv-seg-btn[aria-pressed]`.
- Create: `vivarium_workbench/static/rail-placement-ui.js` (or fold into `rail-placement.js` if small) — builds one row per `VivRailTabs.TABS` entry with a Page/Panel/Window segmented control limited to that tab's `allowedModes`, reflecting `modeOf(id)`; clicking a segment calls `VivRailPlacement.setMode(id, mode)`.
- Test: `tests/js/test_rail_placement_ui.js`

**Interfaces:**
- Consumes: `VivRailTabs`, `VivRailPlacement`.
- Produces: `VivRailPlacementUI.render(container)` → populates rows; `VivRailPlacementUI.init()` binds the Settings trigger.

- [ ] **Step 1: Write the failing test** — with `fake_dom.js`, `render(container)`; assert one row per tab, each row's active segment == `modeOf(id)`, and `search`'s row offers only the Page segment (its single allowedMode). Simulate a click on `simulations`' "Panel" segment → `VivRailPlacement.modeOf('simulations')` becomes `'dock'`.
- [ ] **Step 2: Run to verify it fails** — `node tests/js/test_rail_placement_ui.js` → FAIL.
- [ ] **Step 3: Implement** `render`/`init`.
- [ ] **Step 4: Run to verify it passes** — `node …` → `ok`.
- [ ] **Step 5: Commit** — `feat(rail): Settings "Tabs" Page/Panel/Window controls`.

---

## Task 6: Template wiring, script includes, integration + zero-change default

**Files:**
- Modify: `vivarium_workbench/templates/index.html.j2` — include the new scripts (`rail-tabs.js`, `rail-overflow.js`, `rail-placement.js`, `rail-placement-ui.js`) after `rail-customize.js`; ensure `.viv-main` (the center stage) and the `#viv-rail-more` box exist; wire `rail-placement.apply()` + `rail-overflow.init()` into the rail init alongside `VivRailCustomize.init()`.
- Modify: `tests/test_rail_structure.py` — assert the new elements/scripts are present and that WORKSPACE links are no longer force-excluded from customize.
- Modify (if they assert on removed overflow/markup): `tests/test_ai_dock_layout.py`, `tests/test_panel_mobile_icons.py`, `tests/test_investigation_workspace.py` — update expectations.
- Test: extend `tests/test_rail_structure.py`.

**Interfaces:**
- Consumes: all prior tasks' modules.
- Produces: the integrated rail.

- [ ] **Step 1: Write/extend the failing test** — in `tests/test_rail_structure.py`, assert `index.html.j2` references `rail-placement.js` and `rail-overflow.js`, contains `id="viv-rail-more"`, and that `rail-customize.js` no longer contains the `group === 'workspace'` skip (grep the static file). Expected: FAIL before wiring.
- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_rail_structure.py -x` → FAIL.
- [ ] **Step 3: Implement** the template includes + wiring + any element additions.
- [ ] **Step 4: Run to verify it passes** — `pytest tests/test_rail_structure.py -x` → PASS.
- [ ] **Step 5: Zero-change-default guard** — add a test asserting that with no placement/customize store, the rendered rail's WORKSPACE links keep `data-page` and the study-tool toggles keep their `role="button"` (i.e. default markup unchanged). Run the broader rail/panel suite: `pytest tests/test_rail_structure.py tests/test_ai_dock_layout.py tests/test_panel_mobile_icons.py tests/test_investigation_workspace.py` → PASS; and `node tests/js/test_rail_*.js` all green.
- [ ] **Step 6: Commit** — `feat(rail): wire configurable-rail modules + integration tests`.

---

## Manual verification (after Task 6, before PR)

Run the workbench against a fixture workspace and eyeball:
- Shrink the window → tail items collapse into "⋯ More (n)"; grow → they return.
- Customize → hide "Runs DB" → it leaves the rail; Reset sidebar → it returns.
- Settings → Tabs → set "Runs DB" to Panel → it opens as a dockable panel; set to Window → pops out; back to Page → renders in the center. Studies (has both page+panel today) shows exactly one representation per mode.
- Reload → choices persist; switch workspace → choices are independent.
