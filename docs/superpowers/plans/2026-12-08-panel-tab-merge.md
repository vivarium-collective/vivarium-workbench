# Panel tab-merge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a user merge two docked panels into a tabbed container by dragging one panel's title bar onto another's — one visible at a time, switched by a tab strip, detachable by dragging a tab out.

**Architecture:** Extend the existing bespoke vanilla-JS dock engine. Pure drop-classification lives in `chat-core.js` (unit-tested, no DOM); DOM/layout/drag glue lives in `panel-dock.js`; styles in `chat.css`. A tab group is a new lane-member node `{t:[key,...], active:key}` sitting beside bare string keys in the existing `viv.dock.order = {side: lanes}` model. The existing drag pipeline, drop ghost, persistence, and pop-out machinery are reused unchanged.

**Tech Stack:** Vanilla ES5-style IIFE modules (no bundler/build), `localStorage` persistence, `tests/js/*.js` node scripts using `assert` + `fake_dom.js`, run by `scripts/run_js_tests.sh` (CI `.github/workflows/js.yml`).

**Spec:** docs/superpowers/specs/2026-12-08-panel-tab-merge-design.md

## Global Constraints

- No bundler/build step — plain `static/*.js`, ES5-compatible (IIFE, `var`, no JSX). Scripts load order: `chat-core.js` before `panel-dock.js` (`index.html.j2:3130-3131`).
- Pure dock math stays in `chat-core.js` and must remain DOM-free and deterministic (it has a node `require()` unit suite). DOM work stays in `panel-dock.js`.
- Expose any new pure helper for testing on the module's global object (`VivChatCore.*` / `VivPanelDock._*`), mirroring the existing `VPD._onHashChange` / `VPD._routeSwitch` pattern — tests drive helpers directly, not the heavy real `make()`.
- `isOpen()` is defined as `!panel.hidden` (`panel-dock.js:388`). An inactive tab must stay "open" (counted, kept in its lane), so hide it with a CSS class (`.vp-tab-inactive { display:none }`), **never** via `panel.hidden`.
- Backward compatibility: a side's persisted lanes may be legacy flat (`['a','b']`), multi-lane (`[['a'],['b']]`), or (new) contain group nodes. `sideLanes` must normalize all three and silently drop malformed group nodes. Do **not** wipe existing user layouts — old string lanes are valid in the new model (no forced `reset.v3`).
- Each `tab`/merge/detach operation must round-trip through `localStorage` so layout (including the active tab) survives reload.
- Lint/type gates: `uv run ruff` / `uv run mypy` are Python-only; JS has no linter. Run `bash scripts/run_js_tests.sh` for the JS suite.
- CSS for the tab strip reuses the existing `.registry-tabs` visual language (`index.html.j2:1502-1509`, `chat.css`).

## Review Focus

- **Merging a panel onto its own title bar** → must be a no-op (a panel cannot tab with itself). Task 1 test.
- **A tab member force-closed by route-switching** (`routeSwitch` opens/closes page-panels; `replaceSide` filters lanes to open panels) → the group must drop the closed member and dissolve to a bare panel when ≤1 open member remains, with no empty tab strip left behind. Task 3 test (group filtered to open members) + Task 2 dissolve.
- **Detaching the active tab vs an inactive tab** → after removal the group must pick a valid new active member (right neighbor, else left); detaching down to one member dissolves the group. Task 5 test.
- **Legacy / malformed persisted order** (flat lanes, a group node with an `active` not in `t`, an empty `t`, a duplicate key across a group and a bare slot) → `sideLanes` normalizes without throwing and without duplicating a panel. Task 2 test.
- **Mobile full-screen-sheet mode** (`responsive.css` makes each panel a sheet) → a tab group must not wedge the sheet layout; at minimum the tab strip still switches members and nothing overlaps. Task 3 step (manual note + a guard), verified by eye in the run step.

---

### Task 1: `tab` drop kind in the pure dock math

**Files:**
- Modify: `vivarium_workbench/static/chat-core.js` (`dropTarget`, ~698-721; exports line 748)
- Test: `tests/js/test_dock_tab_zone.js` (new)

**Interfaces:**
- Consumes: existing `dropTarget(x, y, w, h, panels)` where each panel is `{key, side, left, top, right, bottom}`.
- Produces: `dropTarget` additionally honors an optional per-panel `tb` (title-bar band height in px, measured down from `top`). When `tb > 0` and the pointer is inside the panel rect **and** `y <= top + tb`, it returns `{ kind:'tab', relKey:key }` — checked **before** the split/insert branches. Panels without `tb` behave exactly as today. New outcome shape: `{kind:'tab', relKey}`.

- [ ] **Step 1: Write the failing test** `tests/js/test_dock_tab_zone.js`

```js
const assert = require('assert');
const C = require('../../vivarium_workbench/static/chat-core.js');
const panel = { key: 'studies', side: 'right', left: 1000, top: 0, right: 1400, bottom: 800, tb: 32 };
// Over the title-bar band → tab
assert.deepStrictEqual(C.dropTarget(1200, 10, 1440, 800, [panel]), { kind: 'tab', relKey: 'studies' });
// Below the band, main-axis lower half → insert after (unchanged behavior)
assert.strictEqual(C.dropTarget(1200, 600, 1440, 800, [panel]).kind, 'insert');
// Cross-axis edge still splits
assert.strictEqual(C.dropTarget(1010, 400, 1440, 800, [panel]).kind, 'split');
// No tb → title-bar region falls through to today's behavior (never 'tab')
const noTb = Object.assign({}, panel); delete noTb.tb;
assert.notStrictEqual(C.dropTarget(1200, 10, 1440, 800, [noTb]).kind, 'tab');
console.log('ok test_dock_tab_zone');
```

- [ ] **Step 2: Run it, verify it fails**

Run: `node tests/js/test_dock_tab_zone.js`
Expected: FAIL — `dropTarget` returns `insert`/`split`, not `{kind:'tab'}`, for the band hit.

- [ ] **Step 3: Implement the `tab` band in `dropTarget`**

In `chat-core.js:dropTarget`, inside the `if (pointer within panel rect)` block, before the `SPLIT`/cross-axis logic, add: if `p.tb > 0 && (y - p.top) <= p.tb` return `{ kind:'tab', relKey: p.key }`. Update the doc comment above `dropTarget` to list the new outcome. No signature change (the field is read off existing panel objects).

- [ ] **Step 4: Run test, verify pass**

Run: `node tests/js/test_dock_tab_zone.js` → Expected: `ok test_dock_tab_zone`
Run: `bash scripts/run_js_tests.sh` → Expected: whole suite passes (no regression in `test_chat_core.js`).

- [ ] **Step 5: Commit**

```bash
git add vivarium_workbench/static/chat-core.js tests/js/test_dock_tab_zone.js
git commit -m "feat(dock): tab drop kind over a panel's title-bar band"
```

---

### Task 2: Tab-group lane node + group-aware model helpers

**Files:**
- Modify: `vivarium_workbench/static/panel-dock.js` (lane accessors ~106-131: `sideLanes`, `setSideLanes`, `sideKeys`, `laneOf`, `removeFromSide`, `ensureInOrder`; add new transforms; add to the `VivPanelDock` export object near the bottom of the module)
- Test: `tests/js/test_dock_tabs.js` (new)

**Interfaces:**
- Consumes: `viv.dock.order = { side: lanes }`, lanes = `Array<lane>`, lane = `Array<string | group>`, group = `{ t: string[], active: string }`.
- Produces (pure, exposed on `VivPanelDock` as `_`-prefixed for tests, mirroring `VPD._routeSwitch`):
  - `laneItemKeys(item) -> string[]` — `[item]` for a string, `item.t.slice()` for a group.
  - `normalizeLane(lane) -> lane` — drops empty groups, coerces a group whose `active ∉ t` to `active = t[0]`, de-dupes a key appearing in both a group and a bare slot (first wins).
  - `groupOf(side, key) -> group|null` — the group node containing `key`, or null.
  - `mergeIntoTab(side, dragKey, relKey)` — removes `dragKey` from everywhere (all sides); finds `relKey`'s lane + slot; if `relKey` sits in a group, pushes `dragKey` into it; else replaces the bare `relKey` slot with `{ t:[relKey, dragKey], active:dragKey }`. `dragKey` becomes `active`. No-op if `dragKey === relKey`. Persists via `setSideLanes`.
  - `detachFromTab(side, key)` — removes `key` from its group; if the group then has one member, replaces it with that bare member; persists. (Used by the drag-out and close paths; the actual re-dock is done by the existing `dockTo`/`insertRelativeTo`/`splitLane`.)
  - `setActiveTab(side, key)` — sets the owning group's `active = key`; persists.
- `sideLanes` now maps each lane through `normalizeLane`. `sideKeys`, `laneOf`, `removeFromSide`, `ensureInOrder` use `laneItemKeys` so they treat a group's members as present on the side. `removeFromSide(side, key)` must also pull `key` out of a group (dissolving the group to a bare key at one member, dropping it entirely at zero).

- [ ] **Step 1: Write the failing test** `tests/js/test_dock_tabs.js`

```js
const assert = require('assert');
const store = {};
globalThis.localStorage = { getItem:k=>k in store?store[k]:null, setItem:(k,v)=>{store[k]=String(v);}, removeItem:k=>{delete store[k];} };
require('../../vivarium_workbench/static/panel-dock.js');
const V = globalThis.VivPanelDock;
function order(o){ store['viv.dock.order']=JSON.stringify(o); }
function readSide(s){ return JSON.parse(store['viv.dock.order'])[s]; }

// laneItemKeys
assert.deepStrictEqual(V._laneItemKeys('a'), ['a']);
assert.deepStrictEqual(V._laneItemKeys({t:['a','b'],active:'a'}), ['a','b']);

// merge two bare panels in the same lane → a group, dragged becomes active
order({ right: [['studies','registry']] });
V._mergeIntoTab('right','registry','studies');
// relKey='studies' slot replaced by a group; dragged 'registry' is active; order preserved
assert.deepStrictEqual(readSide('right')[0][0], { t:['studies','registry'], active:'registry' });

// merge a third onto the existing group → appended, becomes active
order({ right: [[ {t:['studies','registry'],active:'studies'}, 'graph' ]] });
V._mergeIntoTab('right','graph','registry');
assert.deepStrictEqual(readSide('right')[0][0], { t:['studies','registry','graph'], active:'graph' });

// merge onto self → no-op
order({ right: [['studies','registry']] });
V._mergeIntoTab('right','studies','studies');
assert.deepStrictEqual(readSide('right'), [['studies','registry']]);

// detach down to one dissolves the group
order({ right: [[ {t:['studies','registry'],active:'studies'} ]] });
V._detachFromTab('right','registry');
assert.deepStrictEqual(readSide('right'), [['studies']]);

// removeFromSide pulls a member out of a group
order({ right: [[ {t:['studies','registry'],active:'studies'}, 'graph' ]] });
V._removeFromSide('right','registry');
assert.deepStrictEqual(readSide('right')[0], ['studies','graph']); // group dissolved to bare, graph kept

// normalize: active not in t, empty group, legacy flat
order({ right: [ {t:['a'],active:'zzz'}, {t:[],active:'x'}, 'b' ].map(x=>[x]) });
const got = V._sideLanes('right');
assert.deepStrictEqual(got[0][0], {t:['a'],active:'a'});   // active coerced
assert.strictEqual(got.length, 2);                          // empty group lane dropped
console.log('ok test_dock_tabs');
```

- [ ] **Step 2: Run it, verify it fails**

Run: `node tests/js/test_dock_tabs.js`
Expected: FAIL — `V._laneItemKeys` / `V._mergeIntoTab` / etc. are `undefined`.

- [ ] **Step 3: Implement the helpers in `panel-dock.js`**

Add `laneItemKeys`, `normalizeLane`, `groupOf`, `mergeIntoTab`, `detachFromTab`, `setActiveTab`; make `sideLanes` normalize, and make `sideKeys`/`laneOf`/`removeFromSide`/`ensureInOrder` group-aware via `laneItemKeys`. Export the pure ones on the `VivPanelDock` object as `_laneItemKeys`, `_sideLanes`, `_mergeIntoTab`, `_detachFromTab`, `_removeFromSide`, `_setActiveTab`, `_groupOf`.

- [ ] **Step 4: Run test, verify pass**

Run: `node tests/js/test_dock_tabs.js` → `ok test_dock_tabs`
Run: `bash scripts/run_js_tests.sh` → full suite green (esp. `test_dock_route_switch.js`, which exercises the same module).

- [ ] **Step 5: Commit**

```bash
git add vivarium_workbench/static/panel-dock.js tests/js/test_dock_tabs.js
git commit -m "feat(dock): tab-group lane node + group-aware model helpers"
```

---

### Task 3: Render the tab group + switch by tab (DOM + CSS)

**Files:**
- Modify: `vivarium_workbench/static/panel-dock.js` (`replaceSide` ~181-232; add a `renderTabGroup(laneEl, group, openByKey, side)` helper)
- Modify: `vivarium_workbench/static/chat.css` (new `.vp-tabgroup` / `.vp-tabs` / `.vp-tab` rules; `.vp-tab-inactive`; hide member `.vp-titlebar` inside a group)
- Test: `tests/js/test_dock_tabgroup_render.js` (new, fake-DOM)

**Interfaces:**
- Consumes: `normalizeLane`, `laneItemKeys`, `setActiveTab` (Task 2); `openByKey` map and the lane list already built in `replaceSide`.
- Produces: when a lane member is a group, `replaceSide` renders a `.vp-tabgroup` wrapper containing a `.vp-tabs` strip (one `.vp-tab` button per **open** member, text from that member's label, `.active` on the active one) and the member panels; non-active members get class `.vp-tab-inactive` (hidden via CSS, `panel.hidden` untouched). A group filtered to **one** open member renders as a plain panel (no strip); filtered to **zero** renders nothing. Clicking a `.vp-tab` calls `setActiveTab(side, key)` + re-renders. Member panels inside a group get `.vp-in-tabgroup` (CSS hides their own `.vp-titlebar`).

- [ ] **Step 1: Write the failing test** `tests/js/test_dock_tabgroup_render.js`

Use `fake_dom.js` to install a minimal document; register two fake panel entries on `VivPanelDock`'s `REGISTRY` via an exposed test seam (`VPD._registerForTest({key,label,panel,open})`) or drive `replaceSide` with injected `openByKey` through an exposed `_renderLaneForTest(side, lane, openByKey)`. Assert:
```
// a group lane renders ONE .vp-tabs strip with 2 .vp-tab buttons, active marked,
// the active member visible and the other carrying .vp-tab-inactive.
// a group whose non-active member is closed renders as a plain panel (no strip).
```
Expected helper: `VPD._renderLaneForTest(side, laneArray, openByKey) -> HTMLElement`.

- [ ] **Step 2: Run it, verify it fails** — `node tests/js/test_dock_tabgroup_render.js` → FAIL (`_renderLaneForTest`/`renderTabGroup` missing).

- [ ] **Step 3: Implement `renderTabGroup` + wire into `replaceSide` + CSS**

Factor the per-lane rendering so a lane member that is a group builds a `.vp-tabgroup`; reuse the existing within-lane sizer logic for bare members. Add the CSS (borrow `.registry-tabs`), including `.vp-tabgroup>.vp-dockable.vp-tab-inactive{display:none}` and `.vp-in-tabgroup>.vp-titlebar{display:none}`. Expose `_renderLaneForTest`.

- [ ] **Step 4: Run test, verify pass** — `node tests/js/test_dock_tabgroup_render.js` → ok; `bash scripts/run_js_tests.sh` → green.

- [ ] **Step 5: Commit**

```bash
git add vivarium_workbench/static/panel-dock.js vivarium_workbench/static/chat.css tests/js/test_dock_tabgroup_render.js
git commit -m "feat(dock): render tab groups (strip + switch, inactive via CSS)"
```

---

### Task 4: Wire the merge gesture end-to-end (drag commit + indicator)

**Files:**
- Modify: `vivarium_workbench/static/panel-dock.js` (`otherPanelRects` ~134-137 to include `tb`; `initDrag` commit dispatch ~610-614; `render()` drop indicator ~553-591; add `tabWith(relKey)`)
- Test: `tests/js/test_dock_tab_commit.js` (new)

**Interfaces:**
- Consumes: `dropTarget` returning `{kind:'tab', relKey}` (Task 1); `mergeIntoTab` (Task 2); `replaceAllSides`/`syncVars` (existing).
- Produces: `otherPanelRects(exceptKey)` entries gain `tb` = the measured height of the panel's `.vp-titlebar` (or `.vp-tabs` strip for a group). The drag commit handles `target.kind === 'tab'` by calling `tabWith(target.relKey)` on the dragged panel instance, which runs `mergeIntoTab(side_of_relKey, key, relKey)`, then `replaceAllSides()` + `syncVars()`. The drag `render()` shows a "Tab" drop label + a title-bar-highlight for a `tab` target. Expose `_commitKind(target) -> 'tab'|'edge'|'insert'|'split'|null` mapping for a pure test.

- [ ] **Step 1: Write the failing test** `tests/js/test_dock_tab_commit.js` — assert `VPD._commitKind({kind:'tab',relKey:'studies'}) === 'tab'` and that a `tab` commit path invokes `mergeIntoTab` (drive via an exposed `_applyCommitForTest(dragKey, target)` that calls the same branch, with injected fake registry + fake DOM so `replaceAllSides` is a no-op stub).

- [ ] **Step 2: Run it, verify it fails** — FAIL (`_commitKind`/`_applyCommitForTest` missing; `tab` branch absent).

- [ ] **Step 3: Implement** the `tb` measurement in `otherPanelRects`, the `tab` branch in the commit dispatch + `tabWith`, the `tab` indicator in `render()`, and the test seams.

- [ ] **Step 4: Run test, verify pass** — `node tests/js/test_dock_tab_commit.js` → ok; `bash scripts/run_js_tests.sh` → green.

- [ ] **Step 5: Commit**

```bash
git add vivarium_workbench/static/panel-dock.js tests/js/test_dock_tab_commit.js
git commit -m "feat(dock): drag a title bar onto another to merge into tabs"
```

---

### Task 5: Detach (drag a tab out) + per-tab close / pop-out / active-after-close

**Files:**
- Modify: `vivarium_workbench/static/panel-dock.js` (tab-chip drag binding in `renderTabGroup`; per-tab × and ↗; close/active reassignment)
- Test: `tests/js/test_dock_tab_detach.js` (new)

**Interfaces:**
- Consumes: `detachFromTab`, `setActiveTab`, `groupOf` (Task 2); each member's registry entry (`open`/`close`/`getDock`) and its `initDrag`/`addDragHandle` (existing, `make()` return).
- Produces:
  - **Drag-out:** each `.vp-tab` chip is a drag handle bound to its member panel's drag pipeline (via the member's `addDragHandle`). Because `removeFromSide`/`dockTo`/`insertRelativeTo`/`splitLane` are now group-aware (Task 2), dragging the chip to an edge/zone detaches the member (group dissolves at one remaining) and re-docks it through the existing commit — no new commit code. Dropping a chip's drag with no valid target is a cancel (member stays in the group).
  - **Per-tab close (×):** closes that member (`setOpen(false)` → group-aware `removeFromSide`); if it was active and members remain, `setActiveTab` to the right neighbor (else left); if one remains, the group dissolves (Task 2).
  - **Per-tab pop-out (↗):** pops the **active** member via existing `popout()`; the member leaves the group (its `setOpen(false)`/removal reflows the group).
  - `_activeAfterClose(group, closedKey) -> string|null` pure helper, exposed for test.

- [ ] **Step 1: Write the failing test** `tests/js/test_dock_tab_detach.js`
```
// _activeAfterClose: closing the active picks the right neighbor, else the left, else null.
// detach of a 3-member group leaves a 2-member group with a valid active.
// detach down to 1 dissolves (reuse _detachFromTab from Task 2, assert active validity).
```

- [ ] **Step 2: Run it, verify it fails** — FAIL (`_activeAfterClose` missing; chip drag/close not wired).

- [ ] **Step 3: Implement** the chip drag binding, per-tab × / ↗ handlers, `_activeAfterClose`, and active reassignment on close.

- [ ] **Step 4: Run test, verify pass** — `node tests/js/test_dock_tab_detach.js` → ok; `bash scripts/run_js_tests.sh` → green.

- [ ] **Step 5: Commit**

```bash
git add vivarium_workbench/static/panel-dock.js tests/js/test_dock_tab_detach.js
git commit -m "feat(dock): detach a tab by dragging it out; per-tab close/pop-out"
```

---

### Task 6: Manual verification in the real app + cache-bust check

**Files:**
- Verify only (no new product code unless the run surfaces a bug): `vivarium_workbench/lib/report.py:637-640` lists `chat-core.js`/`panel-dock.js` for cache-busting — confirm the edited files are covered (they are, by name) so a served dashboard picks up the new JS.

- [ ] **Step 1:** Serve a workspace: `vivarium-workbench serve --workspace <a test workspace> --port 8777`. (Use `/run` skill / an existing fixture workspace.)
- [ ] **Step 2:** Open two panels (e.g. Studies + Registry). Drag Studies' title bar **onto Registry's title bar** → a tab strip appears, one visible, both switchable. Verify co-visible column stacking still works via an **edge** drop.
- [ ] **Step 3:** Drag a tab out → it re-docks as its own panel; the group dissolves when one remains. Close a tab (×); pop out a tab (↗). Reload the page → the tab group and active tab persist.
- [ ] **Step 4:** Narrow the window to mobile width (<640px) → confirm the group does not wedge the full-screen sheet layout (Review Focus).
- [ ] **Step 5:** `bash scripts/run_js_tests.sh` one more time; record the result. No commit unless a bug fix was needed (then TDD it).

---

## Notes for the executor

- The pop-out route (`?popout=<kind>`) renders a single panel full-window (`initPopout`), independent of lanes/groups — untouched by this work.
- Keep every new pure helper DOM-free where it lives in `chat-core.js`; `panel-dock.js` helpers may read `localStorage` (tests stub it) but the model transforms (`mergeIntoTab` etc.) should not touch the DOM so they stay unit-testable.
- Do not introduce a forced `viv.panels.reset.v3` wipe — robust `normalizeLane` preserves existing layouts (Global Constraints). `_vivResetPanels` already clears everything for manual recovery.
