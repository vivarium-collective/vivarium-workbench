# Mobile Panel Coverage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the phone layout cover every current dockable panel (and future ones) by discovering panels at runtime from `VivPanelDock` and driving the full-screen sheet off a shared class, instead of two hand-maintained panel lists.

**Architecture:** Add a `VivPanelDock.panels()` accessor over the existing `REGISTRY`; rewrite `mobile-panels.js` to build its bottom bar from that accessor (with a Core + "More" overflow); make the sheet CSS class-based; fix two secondary responsive.css gaps. Vanilla JS, no bundler; phone breakpoint `max-width:640px` unchanged.

**Tech Stack:** Vanilla ES5 JS in `vivarium_workbench/static/`, CSS in `static/responsive.css`/`static/style.css`, node-based `tests/js/` with `tests/js/fake_dom.js`, run by `bash scripts/run_js_tests.sh`.

**Spec:** `docs/superpowers/specs/2026-12-08-mobile-panel-coverage-design.md`

## Global Constraints

- Phone breakpoint is `@media (max-width:640px)`; do not change it. All CSS added for mobile goes inside that block; desktop rendering must be byte-identical.
- No bundler / no build step / no third-party library. ES5 style (`var`, IIFE) to match the files.
- Inactive/hidden panels use `[hidden]` / existing class mechanisms; `isOpen()` semantics (`!panel.hidden`) are preserved.
- Every dockable panel element carries the `.vp-dockable` class (`panel-dock.js`); the sheet CSS must key off that class, never a hardcoded id list.
- Do not disturb the `VivPanelDock` `REGISTRY` entry shape or the tab-merge behavior (that feature shipped on a separate branch; this branch is off `origin/main` and must not depend on it).
- Mobile JS test seams follow the existing `_`-prefixed convention (e.g. `panel-dock.js` exposes `_onHashChange`, `_routeSwitch`).
- No AI-attribution lines in commits or the PR (repo + user rule).

## Review Focus

- **Contextual panel lifecycle:** a launcher-less panel (study/graph) must appear in the bottom bar only while it is open, and drop out cleanly when closed — no dangling button. (Test in Task 3.)
- **Snapshot / read-only:** live-only panels (chat/code) whose rail launchers are `display:none` must be absent from the bar. (Test in Task 3.)
- **Overflow with active-in-More:** when the relevant set exceeds the inline cap, the panel currently open must stay reachable/indicated even if it falls into the "More" group. (Test in Task 4.)
- **Sheet coverage:** Cycle, Study, a plugin-style panel, and a viewer-style panel each render as a full-screen sheet, not clipped in a zeroed stack. (Verified in Task 2 via selector-regression test + boot smoke.)
- **Tab-strip overflow:** the `.registry-tabs` 7-tab strip scrolls horizontally at 375px rather than overflowing; desktop wrap/layout unchanged. (Verified in Task 5.)

---

### Task 1: `VivPanelDock.panels()` discovery accessor

**Files:**
- Modify: `vivarium_workbench/static/panel-dock.js` (the `global.VivPanelDock = {...}` export block near the end, and the `REGISTRY` push site)
- Test: `tests/js/test_dock_panels_accessor.js` (new)

**Interfaces:**
- Consumes: the existing `REGISTRY` array (entries have `key`, `panel`, `isOpen()`, `getDock()`, and were created in `make(opts)` where `opts` holds `label`, `ghostIcon`, `launcher`).
- Produces: `VivPanelDock.panels()` → array of plain objects, one per registered panel, each `{ key, label, icon, panel, launcher, isOpen, setOpen }` where `label = opts.label || key`, `icon = opts.ghostIcon || ''`, `launcher = opts.launcher || null`, `isOpen` is the entry's `isOpen` function, and `setOpen(bool)` opens/closes that panel. Order = registration order.

- [ ] **Step 1: Write the failing test** in `tests/js/test_dock_panels_accessor.js`

```
// load fake_dom + panel-dock.js (see existing tests/js/test_dock_*.js for the harness)
// register two panels, one with a launcher and one without:
var p1 = VivPanelDock.make({ key:'alpha', label:'Alpha', panel: mkPanel('viv-alpha'), ghostIcon:'<svg id="ai"/>', launcher: mkToggle('alpha-toggle'), layout: layoutEl, mainEl: mainEl });
var p2 = VivPanelDock.make({ key:'beta', panel: mkPanel('viv-beta'), layout: layoutEl, mainEl: mainEl }); // no label, no launcher, no icon
var list = VivPanelDock.panels();
assert.equal(list.length, 2);
assert.deepEqual(list.map(function(e){return e.key;}), ['alpha','beta']);
assert.equal(list[0].label, 'Alpha');
assert.equal(list[0].icon, '<svg id="ai"/>');
assert.ok(list[0].launcher && list[0].launcher.id === 'alpha-toggle');
assert.equal(list[1].label, 'beta');   // falls back to key
assert.equal(list[1].icon, '');
assert.equal(list[1].launcher, null);
// setOpen drives the real panel:
list[1].setOpen(true);  assert.equal(list[1].isOpen(), true);
list[1].setOpen(false); assert.equal(list[1].isOpen(), false);
```

- [ ] **Step 2: Run it, verify it fails** — `node tests/js/test_dock_panels_accessor.js` → fails (`VivPanelDock.panels is not a function`). (Reuse the exact fake_dom/require preamble from an existing `tests/js/test_dock_*.js`; if the `make` opts differ from the sketch, match the real signature — the point is the accessor shape.)

- [ ] **Step 3: Implement `panels()`** on `VivPanelDock`. Store what's needed on each `REGISTRY` entry at the push site so `panels()` can read `label`/`icon`/`launcher`/`setOpen` (add `label`, `icon`, `launcher`, `setOpen` to the pushed entry if not already present — do NOT remove or rename existing fields). `panels()` maps `REGISTRY` to the public shape.

- [ ] **Step 4: Run tests** — `node tests/js/test_dock_panels_accessor.js` → PASS; then `bash scripts/run_js_tests.sh` → all pass (no regression to existing dock tests).

- [ ] **Step 5: Commit** (`feat(dock): VivPanelDock.panels() accessor for runtime discovery`).

---

### Task 2: Class-based full-screen sheet CSS

**Files:**
- Modify: `vivarium_workbench/static/responsive.css` (the `@media (max-width:640px)` block: the 5-ID sheet selector `~:270-274`, the per-ID inner-fill `~:290-293`, and the per-ID resize-handle hide list `~:296-305`)
- Test: `tests/js/test_responsive_sheet_selector.js` (new; a regression guard that reads the file)

**Interfaces:**
- Consumes: the `.vp-dockable` class present on every dock panel element; the `.vp-resize` class present on every resize handle.
- Produces: no JS API; a sheet rule that applies to any `.vp-dockable:not([hidden])`.

- [ ] **Step 1: Write the failing guard test** `tests/js/test_responsive_sheet_selector.js`: read `vivarium_workbench/static/responsive.css` as text and assert (a) it contains `.vp-dockable:not([hidden])` as a sheet selector, (b) it NO LONGER contains the hardcoded id list `#viv-studies-panel:not([hidden])` in the sheet block. (Simple string asserts; this pins the structural change.)

- [ ] **Step 2: Run it, verify it fails** — `node tests/js/test_responsive_sheet_selector.js` → fails (class selector absent / id list present).

- [ ] **Step 3: Implement the CSS change.** Replace the 5-ID sheet selector with `.vp-dockable:not([hidden])` keeping every declaration (position/inset/z-index/etc.) identical. Make the inner-fill rule generic enough to cover all panels (prefer `.vp-dockable:not([hidden]) > *` with `height:100% !important` if that holds for chat/code/graph/studies/registry/cycle/study + a plugin panel; otherwise keep an explicit list but add cycle/study — builder picks the least-invasive that visually fills; note the choice). For the affordance-hide block, rely on the `.vp-resize` class instead of the per-id handle ids (verify each handle carries `.vp-resize`; keep the `.vp-dock-menu`/`.vp-icon[data-act="dock"]` entries).

- [ ] **Step 4: Verify** — `node tests/js/test_responsive_sheet_selector.js` → PASS; `bash scripts/run_js_tests.sh` → all pass. Boot smoke (controller does this at task review): serve a fixture workspace and confirm the app boots + assets load.

- [ ] **Step 5: Commit** (`fix(mobile): full-screen sheet keys off .vp-dockable (covers cycle/study/plugin/viewer)`).

---

### Task 3: Discovery-driven bottom bar (`mobile-panels.js`)

**Files:**
- Modify: `vivarium_workbench/static/mobile-panels.js` (replace the hardcoded `PANELS` + `ICON` with discovery over `VivPanelDock.panels()`; expose a `_`-seam object for testing)
- Test: `tests/js/test_mobile_panels_discovery.js` (new)

**Interfaces:**
- Consumes: `VivPanelDock.panels()` (Task 1) → `[{key,label,icon,launcher,isOpen,setOpen}]`; the existing `rendered(node)` helper; `activePage()`.
- Produces: `window.VivMobilePanels` exposing `_relevant(all)` (filter rule), `_barModel(relevant, activeKey)` (→ ordered items to render), `_openOnly(key)`, and `refresh`, for DOM-free testing.

- [ ] **Step 1: Write the failing test** `tests/js/test_mobile_panels_discovery.js`. Build a fake `VivPanelDock.panels()` returning: a launcher-rendered panel (`chat`), a launcher-`display:none` panel (`code`, snapshot case), a launcher-less panel that is currently open (`study`), and a launcher-less panel that is closed (`graph`). Assert `_relevant(all)` includes `chat` and `study`, excludes `code` (hidden launcher) and `graph` (launcher-less + closed). Assert `_openOnly('chat')` sets only chat open (single-open invariant: calls `setOpen(true)` on chat, `setOpen(false)` on any other open one).

- [ ] **Step 2: Run it, verify it fails** — `node tests/js/test_mobile_panels_discovery.js` → fails (`VivMobilePanels` undefined).

- [ ] **Step 3: Implement discovery.** Rewrite the module to source panels from `VivPanelDock.panels()`. Relevance (`_relevant`): keep a panel if `rendered(p.launcher)` OR `p.isOpen()`. Bottom-bar icon = `p.icon` (delete the hand-copied `ICON` map; keep only the bespoke `content` glyph). `_openOnly(key)` iterates the discovered panels calling `p.setOpen(want)` only when state differs (same invariant as today). Keep the existing refresh triggers (hashchange / `viv:panel-layout` / `viv:ai-layout` / rail MutationObserver) and the `body.viv-has-panelbar` toggle. If `VivPanelDock.panels` is absent (old bundle), fall back to inert (bar hidden) — never throw.

- [ ] **Step 4: Verify** — `node tests/js/test_mobile_panels_discovery.js` → PASS; `bash scripts/run_js_tests.sh` → all pass.

- [ ] **Step 5: Commit** (`feat(mobile): bottom bar discovers panels from VivPanelDock`).

---

### Task 4: Core + "More" overflow

**Files:**
- Modify: `vivarium_workbench/static/mobile-panels.js` (`_barModel` + render + click handling)
- Modify: `vivarium_workbench/static/responsive.css` (styles for the "More" button + overflow sheet/popover, inside the media block)
- Test: extend `tests/js/test_mobile_panels_discovery.js` or new `tests/js/test_mobile_panels_overflow.js`

**Interfaces:**
- Consumes: `_relevant` output (Task 3).
- Produces: `_barModel(relevant, activeKey, cap)` → `{ inline:[items], more:[items], moreActive:bool }` where the first `cap` relevant panels (plus the always-present Content) are inline and the rest go to `more`; `moreActive` is true when `activeKey` is in `more`.

- [ ] **Step 1: Write the failing test.** With `cap=5` and 8 relevant panels, assert `_barModel` puts the first 5 inline and 3 in `more`; with the active panel being one of the 3, assert `moreActive === true`. Assert tapping a "More" item calls `_openOnly` for that key.

- [ ] **Step 2: Run it, verify it fails.**

- [ ] **Step 3: Implement.** `_barModel` splits at `cap`. Render a "More" button when `more.length`; its tap opens a simple sheet/popover listing the overflow panels (label + icon) that routes each to `_openOnly`. Highlight rule: active panel highlighted inline, else the "More" button is highlighted when `moreActive`. Add CSS for the More button + overflow list inside `@media (max-width:640px)`.

- [ ] **Step 4: Verify** — the overflow test PASS; `bash scripts/run_js_tests.sh` → all pass.

- [ ] **Step 5: Commit** (`feat(mobile): Core + More overflow for the panel bar`).

---

### Task 5: Secondary responsive.css fixes (tab overflow + rail-customize touch)

**Files:**
- Modify: `vivarium_workbench/static/responsive.css` (inside `@media (max-width:640px)`)
- Test: `tests/js/test_responsive_tab_overflow.js` (new; file-read guard)

**Interfaces:** none (CSS only).

- [ ] **Step 1: Write the failing guard test** asserting `responsive.css` contains, inside the mobile block, an overflow rule for `.registry-tabs` (and `.iset-browse-tabs`) with `overflow-x:auto` + `flex-wrap:nowrap` (string asserts).

- [ ] **Step 2: Run it, verify it fails.**

- [ ] **Step 3: Implement.** Give `.registry-tabs`/`.iset-browse-tabs` the `.market-facets-row` treatment (`flex-wrap:nowrap; overflow-x:auto; -webkit-overflow-scrolling:touch` + hidden scrollbar). Add touch-target rules (~44px min, no drawer overflow) for the `rail-customize.js` reorder/pin/customize controls within the drawer. Desktop untouched (all inside the media block). If a rail-customize control can't be made usable with CSS alone, leave it and note it in the report (follow-up), don't add JS.

- [ ] **Step 4: Verify** — the guard test PASS; `bash scripts/run_js_tests.sh` → all pass. Boot smoke at review.

- [ ] **Step 5: Commit** (`fix(mobile): tab-strip horizontal scroll + rail-customize touch targets`).
