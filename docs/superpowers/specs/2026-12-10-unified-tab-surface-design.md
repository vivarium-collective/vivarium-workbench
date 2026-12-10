# Unified Tab Surface — Design

**Status:** proposed (supersedes the DOM-relocation *override layer* in
`2026-12-10-configurable-rail-design.md` for the placement controller only;
overflow + customize + the `rail-tabs` registry carry over unchanged).

**Date:** 2026-12-10

## Intent / the why

The configurable rail let a user place any tab as a **page**, a **dockable
panel**, or a **pop-out window**. Building it revealed *why* that was hard:
workspace pages, study-tool panels, and plugins are three parallel systems
with no shared glue, so "place tab X as a window" means retrofitting an
override on top of whichever system owns X. A whole-branch review found the
seams — page-mode didn't register with the SPA router, window-mode blanked
because the pop-out CSS hides the page area, a tab with both a page and a
panel rendered twice.

The user's question cut to it: *why don't pages and study tools use the same
underlying infrastructure?* They don't because they were built in three
layers at different times:

- **Workspace pages** (oldest): static `#page-*` sections, shown/hidden by
  the SPA router (`walkthrough.js:_switchPage`), gated by a valid-page
  allowlist. No dock involvement.
- **Study tools** (later): each a `VivPanelDock` panel wired by its *own*
  module (`chat.js`, `studies-panel.js`, `registry-panel.js`,
  `discovery-cycle.js`, `process-code.js`, `study-panel.js`) that calls
  `VivPanelDock.make()` itself.
- **Plugins** (newest): `plugin-loader.js` *already* has the unified
  abstraction — a panel declares `mode: page | dock | window` and the loader
  renders it through the SPA page machinery **or** `VivPanelDock`. The
  primitives are shared; only the glue isn't.

**This design makes the glue shared.** Every rail tab — workspace page,
study tool, plugin — registers one **surface descriptor** with a single
module, `viv-surface.js`, which owns the one implementation of page / dock /
window. Placement becomes "ask the surface to render in mode M." Plugins and
built-ins then differ only in their descriptor's `defaultMode`, not in code
path.

## Goals

- One renderer for page / dock / window, used by pages, study tools, and
  plugins alike.
- "Place every tab either way" (the configurable-rail feature) works through
  that one path — the review's C1/C2/C3 become structurally impossible
  because there is only one code path, and it is the one plugins already
  exercise in production.
- Window-mode works for workspace pages (the open C2), via the same generic
  pop-out rehydration plugins use — not bespoke page-popout glue.
- No behavior change for a user who never customizes: default placement is
  byte-for-byte today's layout.

## Non-goals

- Not redesigning `VivPanelDock` itself (dock edges, resize, float) — it
  stays the dock primitive; `viv-surface` *calls* it.
- Not changing the SPA router's contract — `viv-surface` *registers* pages
  through the existing `__vivPluginPages` allowlist + `#page-<id>` +
  `_switchPage`, exactly as `plugin-loader.makePageView` does today.
- Not touching the backend, publish bundle, or any `/api/*` route — this is
  static-frontend only.
- Not changing each tool's *content* or its build logic — only *how it is
  mounted* moves from the module into `viv-surface`.

## Anti-goals (what would make this a failure even if it "works")

- A second registration path surviving alongside the shared one ("pages go
  through surface, tools still call `make()` directly") — that is the
  current split with extra indirection, not unification.
- Default layout drifting (a panel that used to open on the left now
  floats; a page that used to be default-active isn't).
- A study tool losing a bespoke behavior it has today (code's pop-out
  carries an address/composite; chat/cycle sync to context; panels have a
  resize grip).

## Constraints

- Vanilla JS, no bundler. UMD-style modules (`module.exports` + global),
  Node-runnable unit tests under `tests/js/`.
- Script load order is not guaranteed to be convenient: `viv-surface.js`
  must tolerate registrations arriving before or after its own init
  (collect, then place once on DOMContentLoaded + on each later register).
- Per-workspace placement store already exists: `viv.rail.placement.<ws>`.
- The `rail-tabs.js` registry (id/group/selectors/defaultMode/allowedModes)
  already enumerates the built-in tabs — it becomes the seed list the
  bootstrap registers.

## Approaches considered

1. **Keep the override layer, add bespoke page-popout glue** (the path in
   flight). Ships soonest, but leaves three systems and a fourth layer over
   them; every future mode or tab re-hits the seams. The review's C1/C2/C3
   are symptoms of this structure. *Rejected — the user explicitly chose
   unification over this.*

2. **Unify on `plugin-loader`'s renderer (chosen).** Extract its
   page/dock/window logic into `viv-surface.js`; every tab registers a
   descriptor; one code path renders all three modes. Bigger refactor
   (6 study-tool modules + plugin-loader + a pages bootstrap + the placement
   controller), but it is the design plugins already prove in production, and
   it dissolves the seam class rather than patching instances.

3. **Make `VivPanelDock` itself the universal surface** (teach it a "page"
   dock target). Rejected: conflates the dock engine (edges, resize, float)
   with SPA routing; the router already is the page engine, and plugins
   already bridge the two without merging them.

**Chosen: approach 2.**

## The shared module: `viv-surface.js`

```
VivSurface.register({
  id,            // 'studies' | 'simulations' | 'plugin-foo' | …  (SPA page id when paged)
  label, icon, group,          // rail identity + which rail group
  el | elSelector,             // the content element: a #page-* section OR a panel aside
  build,                       // optional (ctx)=>void — render/rehydrate the content
  defaultMode,                 // 'page' | 'dock' | 'window'
  allowedModes,                // subset of the three
  side,                        // default dock edge (dock/window)
  resizeHandle,                // optional grip element (panels)
  popout,                      // optional custom pop-out (code passes address/composite)
})
VivSurface.place(id, mode)     // render the surface in a mode (the ONE implementation)
VivSurface.surfaces()          // registry read (tests, rail-placement-ui)
VivSurface.initPopout()        // in a ?popout=<id> window, rehydrate that surface
```

`place(id, mode)` — one implementation per mode, generalized from
`plugin-loader`:

- **page:** give `el` `id="page-<id>"`, class `page`, `data-page`; move into
  `#viv-content`; push `id` into `window.__vivPluginPages`; rail link drives
  `_switchPage(id)`. (This is `makePageView`, applied to an existing element
  instead of a fresh one.)
- **dock:** `VivPanelDock.make({panel: el, key: id, label, launcher,
  resizeHandle, docks, defaultDock: side, popout, onOpen: build})`; rail link
  toggles. (This is `makePanel`'s dock call.)
- **window:** rail link → `VivPanelDock.popout(id)`; the popped window runs
  `VivSurface.initPopout()`, which rehydrates by the surface's natural kind —
  a **paged** surface navigates (`_switchPage`) with a `viv-popout-pagemode`
  body class that un-hides `.viv-content` and shows only that page; a
  **panel** surface opens its panel (today's `_open<X>Panel` path). This is
  the generic version of what `plugin-loader` already does for plugin
  pop-outs, so window-mode for workspace pages (C2) falls out of it.

Idempotent and reversible-enough: `place` is driven once per load from the
stored mode; `setMode` persists + reloads (today's behavior — `make()` has no
un-make), so `place` only ever runs on a fresh DOM.

## How each system plugs in

- **Workspace pages** — a small bootstrap (`rail-surface-bootstrap.js`, or a
  block in `rail-tabs`) registers each `rail-tabs` WORKSPACE entry with its
  existing `#page-*` element and `defaultMode: 'page'`. No page markup
  changes; the router already knows these ids, so default behavior is
  identical.
- **Study-tool modules** — each module's `init()` changes from
  `ctl = VivPanelDock.make({…})` to `VivSurface.register({… el, build,
  defaultMode:'dock', popout, resizeHandle …})`. `viv-surface` performs the
  `make()` for them when the mode resolves to dock/window. The module keeps
  its content/build/context-sync; it stops owning the mount. Migrated one at
  a time (chat, studies, registry, cycle, study, code), each verified.
  - `process-code` keeps its address/composite pop-out via the `popout`
    override hook; `code` stays `defaultMode:'dock'`.
- **Plugins** — `plugin-loader.loadOne` replaces its `mode` switch
  (`makeWindowLauncher`/`makePageView`/`makePanel`) with
  `VivSurface.register({… defaultMode: spec.mode || 'dock' …})`. The icon,
  `panelContext`, and API plumbing stay in `plugin-loader`; only the
  mount/mode logic moves to `viv-surface`.
- **`rail-placement`** — collapses to a thin driver: read the stored
  per-tab overrides and, for any tab whose mode ≠ its `defaultMode`, call
  `VivSurface.place(id, mode)`. The DOM-relocation internals
  (`makePageFromPanel`, `ensureDocked`, `setRailAs*`) move into/are replaced
  by `viv-surface`. `rail-placement-ui` is unchanged (still calls `setMode`).

## Phased rollout (each phase ships green, no big-bang)

1. **`viv-surface.js`** — registrar + `place` + the three transforms +
   `initPopout`, unit-tested in isolation against a fake `VivPanelDock` and a
   fake router (asserting the real integration points: `#page-<id>`,
   `__vivPluginPages`, `popout` kind, pagemode body class). No wiring yet.
2. **Workspace pages** — bootstrap registers the 10 `#page-*` surfaces;
   `rail-placement` delegates page/dock/window for *pages* to `VivSurface`.
   Pages have no owning module, so this is the low-risk first wiring. C2
   (window for pages) closes here. Verify default layout unchanged + a page
   placed as dock/window works.
3. **Study-tool modules** — migrate chat, studies, registry, cycle, study,
   code to `register()` (one commit each, each verified against its default
   behavior + a re-placement). C1/C3 close here (one path, router-registered,
   no twin).
4. **Plugins** — fold `plugin-loader`'s mode switch onto
   `VivSurface.register`; verify a dock/page/window plugin still loads
   (existing plugin tests + a manifest fixture).
5. **Cleanup** — remove the superseded override-layer internals from
   `rail-placement`; the controller is now a thin driver. Delete dead code
   paths; confirm `rail-structure` + all `tests/js` green.

## What's left to the builder

- Exact `viv-surface` function signatures and the fake-dock/fake-router test
  doubles (Phase 1 defines them; later phases consume them).
- Per-module migration mechanics (each module's `build`/context-sync is
  module-specific; the plan names the file + the `make()` call site to
  convert, listed above).
- Whether the pages bootstrap lives in `rail-tabs.js` or its own file
  (builder's call; both are loaded before `rail-placement`).

## Review focus (inputs the tests must pin)

- A user who never customizes: default layout, default-active page, every
  panel's default dock edge and resize grip — all identical to today.
- A tab with BOTH a page and a panel (studies): exactly one representation
  renders in any mode.
- Window-mode for a workspace page: the popped window shows the page
  full-window, not a blank panel area.
- `code` placed as window: pop-out still carries its address/composite.
- Script-order independence: a `register()` before `viv-surface` init and
  one after both end up placed.
- Plugin in each mode still loads after the fold-in.
