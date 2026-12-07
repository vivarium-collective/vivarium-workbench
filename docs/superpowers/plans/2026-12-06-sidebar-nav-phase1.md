# Sidebar Nav Redesign — Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reorganize the left rail into three labeled groups with a first-class plugin section, add managed-panel auto-collapse, and a customize + overflow mechanism — pure navigation, no page-internal changes.

**Architecture:** Restructure the static rail markup (`index.html.j2`) into WORKSPACE / STUDY TOOLS / EXTENSIONS groups + a footer (Plugins · Settings · About); extend `plugin-loader.js` to render one row per plugin; add a thin route-aware auto-collapse layer to the dock engine (`panel-dock.js`); add a `rail-customize.js` module (show/hide/reorder, per-workspace persistence) with an EXTENSIONS overflow popover.

**Tech Stack:** Vanilla JS (no bundler), Jinja2 template, CSS. Tests: pytest static-parse (`tests/test_*.py`, idiom = `tests/test_chat_panel_frame.py`) + Node DOM-stub (`tests/js/test_*.js`, idiom = `tests/js/test_plugin_loader.js`, run via `scripts/run_js_tests.sh`).

**Spec:** `docs/superpowers/specs/2026-12-06-sidebar-nav-redesign-design.md`

## Global Constraints

- **No AI attribution** in commits (no `Co-Authored-By`, no "Generated with" footer).
- Do **not** regress the merged dock engine or existing plugins. Preserve verbatim the toggle ids `#viv-studies-toggle`, `#viv-cycle-toggle`, `#viv-registry-toggle`, `#viv-ai-toggle`, `#viv-code-toggle`, the `#viv-settings-toggle`/`#viv-settings-popover` ids, and every `data-page` value (`investigations`, `resources`, `market`, `modules`, `simulations`, `visualizations`, `about`).
- localStorage keys: `viv.rail.autocollapse` (default `'1'`), `viv.rail.customize.<workspace>` (`<workspace>` = `window._workspaceName`). Follow existing `viv.*` boolean convention (`'1'`/`'0'`).
- Customize-reset clears **only** the customize key — never dock geometry (`viv.dock.*`) or `_vivResetPanels`.
- Only **enabled** plugins appear (the manifest serves enabled only). **No new backend endpoints** in Phase 1.
- `[+]` (EXTENSIONS) and footer **"Plugins"** both navigate to the Catalog (`data-page="market"`, `#market`).
- Popped-out windows and mobile (`max-width:640px`) are **exempt** from auto-collapse.
- No change to any page's internals or the browser↔page association (that is Phase 2).

## Review Focus

- **Zero plugins:** EXTENSIONS header shows a hidden/hint state and no `⋯ More`. → Task 2.
- **EXTENSIONS overflow:** when plugin rows exceed what fits, `⋯ More (n)` reveals the rest; nothing is unreachable. → Task 4.
- **Auto-collapse off:** with `viv.rail.autocollapse='0'`, no panel ever auto-collapses or auto-expands. → Task 3.
- **Per-workspace customize isolation:** customize state saved under workspace A is not applied under workspace B. → Task 4.
- **Core page un-hideable:** customize cannot hide a WORKSPACE page even if its stored state says `hidden` (reorder-only). → Task 4.

---

### Task 1: Rail regrouped into three labeled groups + Settings in footer

**Files:**
- Modify: `vivarium_workbench/templates/index.html.j2` (rail region, lines ~949–1177)
- Modify: `vivarium_workbench/static/style.css` (group-header + footer styles)
- Test: `tests/test_rail_structure.py` (create)

**Interfaces:**
- Produces: a `WORKSPACE` group (the existing `.viv-rail-section` primary nav, wrapped with a `.viv-rail-group` carrying `data-rail-group="workspace"` + a `.viv-rail-group-head` label "WORKSPACE"); a `STUDY TOOLS` group (`data-rail-group="study-tools"`, label "STUDY TOOLS") holding the five dock toggles; an empty `EXTENSIONS` group container `#viv-rail-extensions` (`data-rail-group="extensions"`, label "EXTENSIONS (PLUGINS)") for Task 2; a footer (`.viv-rail-footer`) holding About **and** the Settings popover-wrap **and** a Plugins link.
- Preserves: all five toggle ids, all `data-page` values, `#viv-settings-toggle`/`#viv-settings-popover`.

- [ ] **Step 1: Write the failing test** in `tests/test_rail_structure.py`

```python
TPL = (Path(__file__).resolve().parent.parent / "vivarium_workbench" / "templates" / "index.html.j2").read_text()

def test_rail_has_three_labeled_groups():
    for label in ("WORKSPACE", "STUDY TOOLS", "EXTENSIONS"):
        assert label in TPL
    for g in ("workspace", "study-tools", "extensions"):
        assert f'data-rail-group="{g}"' in TPL

def test_settings_is_in_footer_not_study_tools():
    footer = TPL.split('viv-rail-footer', 1)[1]
    assert 'viv-settings-toggle' in footer          # Settings moved into the footer
    study = TPL.split('data-rail-group="study-tools"', 1)[1].split('data-rail-group="extensions"', 1)[0]
    assert 'viv-settings-toggle' not in study        # ...and out of STUDY TOOLS

def test_toggle_ids_preserved():
    for i in ("viv-studies-toggle","viv-cycle-toggle","viv-registry-toggle","viv-ai-toggle","viv-code-toggle"):
        assert f'id="{i}"' in TPL
```

- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_rail_structure.py -v` → FAIL (labels/attrs absent).
- [ ] **Step 3: Restructure the rail markup** in `index.html.j2`: wrap the primary-nav `<nav class="viv-rail-section">` in a `.viv-rail-group[data-rail-group="workspace"]` with a `.viv-rail-group-head` "WORKSPACE"; wrap the dock toggles in a `.viv-rail-group[data-rail-group="study-tools"]` "STUDY TOOLS" (remove the Settings wrap + its `.viv-rail-dock-sep` from here); add an empty `#viv-rail-extensions` group "EXTENSIONS (PLUGINS)"; move the `.viv-rail-settings-wrap` and a new Plugins link into the `.viv-rail-footer` beside About. Add `.viv-rail-group-head` CSS in `style.css`.
- [ ] **Step 4: Run to verify it passes** — `pytest tests/test_rail_structure.py -v` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(rail): regroup sidebar into WORKSPACE / STUDY TOOLS / EXTENSIONS + footer"`

---

### Task 2: EXTENSIONS section — one row per plugin, status dot, `[+]`/Plugins → Catalog

**Files:**
- Modify: `vivarium_workbench/static/plugin-loader.js` (`railGroup`/`makeLauncher`/`makePanel`, lines ~85–168)
- Modify: `vivarium_workbench/templates/index.html.j2` (static EXTENSIONS header + `[+]`; footer Plugins link)
- Modify: `vivarium_workbench/static/style.css` (plugin row + `.viv-plugin-status` dot)
- Test: `tests/js/test_plugin_loader.js` (extend), `tests/test_rail_structure.py` (extend)

**Interfaces:**
- Consumes: Task 1's `#viv-rail-extensions` container; the manifest from `/api/plugins/manifest`.
- Produces: exactly one `<div class="viv-plugin-row" data-plugin="<name>">` per plugin (with a `.viv-plugin-status` dot), its declared panels nested as launchers inside that row. `[+]` and footer "Plugins" are links with `data-page="market"`.

- [ ] **Step 1: Write the failing JS test** (extend `tests/js/test_plugin_loader.js`, same DOM-stub idiom): a manifest whose single plugin declares **two** panels yields exactly **one** `viv-plugin-row` for that plugin, that row contains **two** panel launchers, and the row has a `viv-plugin-status` element.

```js
// MANIFEST: one plugin 'example' with panels [p1, p2]
await loadPlugins();
const rows = extensionsRows();                 // helper: rows under #viv-rail-extensions
assert.strictEqual(rows.length, 1, 'one row per plugin');
assert.strictEqual(rows[0].launchers.length, 2, 'both panels nested in the row');
assert.ok(rows[0].status, 'row has a status dot');

// Review Focus — zero plugins: empty manifest yields no rows and a hidden/hint EXTENSIONS state
await loadPluginsWith([]);                      // empty manifest
assert.strictEqual(extensionsRows().length, 0, 'no plugin rows');
assert.ok(extensionsIsHiddenOrHint(), 'EXTENSIONS group shows a hidden/hint zero-state');
```

- [ ] **Step 2: Run to verify it fails** — `node tests/js/test_plugin_loader.js` → FAIL.
- [ ] **Step 3: Implement** — in `plugin-loader.js`, render one row per plugin into `#viv-rail-extensions` (status dot + nested panel launchers) instead of one `makeLauncher` per panel in a generic well; keep `dock.make(...)` per panel unchanged (panels, pop-out, resize all stay). In `index.html.j2` give EXTENSIONS a static header + `[+]` (`data-page="market"`) and point footer "Plugins" at `#market`; when the loader adds zero rows the group shows a hidden/hint zero-state (e.g. a `data-empty` attribute the CSS keys off). Add CSS.
- [ ] **Step 4: Run to verify it passes** — `node tests/js/test_plugin_loader.js` (and `bash scripts/run_js_tests.sh`) → PASS.
- [ ] **Step 5: Add + run the Catalog-link Python test** in `tests/test_rail_structure.py`: the `[+]` and footer "Plugins" both carry `data-page="market"`. Run `pytest tests/test_rail_structure.py -v` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(rail): EXTENSIONS section — one row per plugin; [+]/Plugins open Catalog"`

---

### Task 3: Auto-collapse-inactive — thin route-aware engine layer + setting

**Files:**
- Modify: `vivarium_workbench/static/panel-dock.js` (add `opts.route`, a `hashchange` listener, route-driven collapse/expand)
- Modify: `vivarium_workbench/static/studies-panel.js`, `registry-panel.js`, and the Cycle panel's `make(...)` call (pass `route`)
- Modify: `vivarium_workbench/templates/index.html.j2` (Settings popover: auto-collapse toggle row)
- Test: `tests/js/test_dock_autocollapse.js` (create), `tests/test_rail_structure.py` (extend)

**Interfaces:**
- Consumes: `make(opts)` and the controller (`open/close/collapse/expand/isOpen/isCollapsed`).
- Produces: `make()` accepts optional `opts.route` (a hash route without `#`, e.g. `'investigations'`). A single module-level `hashchange` handler, gated by `localStorage['viv.rail.autocollapse'] !== '0'` and skipped in popout/mobile: for each registered panel with a `route` that is open and not collapsed and whose `route !== currentRoute`, call `collapse()` and mark it auto-collapsed; when a panel's `route === currentRoute` and it was auto-collapsed, call `expand()` and clear the mark. Routes: Studies/Cycle → `'investigations'`, Registry → `'modules'`; Chat/Code pass no route (exempt).

- [ ] **Step 1: Write the failing JS test** `tests/js/test_dock_autocollapse.js` (DOM + `location.hash` stub; stub `window.dispatchEvent`/listener): register panel A `route:'investigations'` (open, expanded) and panel B `route:'modules'`; set hash `#investigations`; fire `hashchange` → A stays, B unaffected (not open) ; set hash `#modules`, fire → A `collapse()` called; set hash back `#investigations`, fire → A `expand()` called. With `viv.rail.autocollapse='0'`, no collapse/expand fires.
- [ ] **Step 2: Run to verify it fails** — `node tests/js/test_dock_autocollapse.js` → FAIL.
- [ ] **Step 3: Implement** the `opts.route` field + `hashchange` layer in `panel-dock.js` (reuse `REGISTRY`; add `route`/`autoCollapsed` to the pushed entry), gate on the setting and `inPopout()`/mobile; add `route` to the three core `make(...)` calls; add the Settings popover row (`viv.rail.autocollapse`, default on) next to the existing rows.
- [ ] **Step 4: Run to verify it passes** — `node tests/js/test_dock_autocollapse.js` + `bash scripts/run_js_tests.sh` → PASS.
- [ ] **Step 5: Python test + run** — `tests/test_rail_structure.py`: the Settings popover contains an auto-collapse toggle control. `pytest tests/test_rail_structure.py -v` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(dock): route-aware auto-collapse of inactive panels (setting, default on)"`

---

### Task 4: Customize popover + automatic EXTENSIONS overflow

**Files:**
- Create: `vivarium_workbench/static/rail-customize.js`
- Modify: `vivarium_workbench/templates/index.html.j2` (customize trigger, `⋯ More` container in EXTENSIONS, `<script>` include)
- Modify: `vivarium_workbench/static/style.css`
- Test: `tests/js/test_rail_customize.js` (create), `tests/test_rail_structure.py` (extend)

**Interfaces:**
- Consumes: the group DOM (`data-rail-group`), `window._workspaceName`.
- Produces pure functions: `loadCustomize(ws) -> {order:{group:[ids]}, hidden:[ids]}`; `saveCustomize(ws, state)`; `applyCustomize(railEl, state)` — reorders within each group and hides entries, but **never hides** an entry in `data-rail-group="workspace"`; `computeOverflow(entries, maxVisible) -> {visible, hidden}`; `resetCustomize(ws)` — removes only `viv.rail.customize.<ws>`. Persistence key `viv.rail.customize.<ws>`.

- [ ] **Step 1: Write the failing JS test** `tests/js/test_rail_customize.js`:

```js
const C = require('../../vivarium_workbench/static/rail-customize.js');
// per-workspace isolation
C.saveCustomize('wsA', {order:{}, hidden:['viv-cycle-toggle']});
assert.deepStrictEqual(C.loadCustomize('wsB').hidden, []);   // A's state not seen in B
// core page un-hideable
const rail = buildRailStub();                                // has a workspace entry 'resources' + study-tool 'viv-cycle-toggle'
C.applyCustomize(rail, {order:{}, hidden:['resources','viv-cycle-toggle']});
assert.ok(isVisible(rail,'resources'), 'core WORKSPACE page cannot be hidden');
assert.ok(!isVisible(rail,'viv-cycle-toggle'), 'study tool hidden');
// overflow split
assert.deepStrictEqual(C.computeOverflow(['a','b','c'], 2), {visible:['a','b'], hidden:['c']});
```

- [ ] **Step 2: Run to verify it fails** — `node tests/js/test_rail_customize.js` → FAIL (module missing).
- [ ] **Step 3: Implement** `rail-customize.js` (the pure functions above + the popover UI that calls them and `resetCustomize`); wire the customize trigger and a `⋯ More (n)` popover scoped to `#viv-rail-extensions` into the template; include the script. `applyCustomize` runs on load and after edits.
- [ ] **Step 4: Run to verify it passes** — `node tests/js/test_rail_customize.js` + `bash scripts/run_js_tests.sh` → PASS.
- [ ] **Step 5: Python test + run** — `tests/test_rail_structure.py`: a customize trigger and a `⋯ More` container exist; the customize reset control is distinct from the dock "Reset layout". `pytest tests/test_rail_structure.py -v` → PASS.
- [ ] **Step 6: Commit** — `git commit -m "feat(rail): customize (show/hide/reorder) + EXTENSIONS overflow, per-workspace"`

---

## Notes for the executor

- Run the full `pytest tests/test_rail_structure.py` and `bash scripts/run_js_tests.sh` after each task; also run the existing `tests/test_chat_panel_frame.py` (it parses `style.css`) since Tasks 1/2/4 edit `style.css`.
- The dock engine, pop-out, and resize behavior merged in #1848 must remain untouched in function — Task 3 only *adds* a route-collapse layer on top.
