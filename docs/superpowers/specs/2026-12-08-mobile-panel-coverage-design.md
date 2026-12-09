# Mobile panel coverage — design

**Date:** 2026-12-08
**Branch:** `fix/mobile-responsive-refresh` (off `origin/main`)
**Status:** awaiting approval

## Intent & why

The phone layout (`static/responsive.css` + `static/mobile-nav.js` +
`static/mobile-panels.js`) has drifted ~2.5 weeks / ~5 feature PRs behind the
desktop panel set. It enumerates panels **by hand in two places**, so every new
`VivPanelDock` panel is invisible on a phone until both lists are hand-edited —
and several recent ones were never added. Concretely, today on a phone:

- **Discovery-cycle panel** (`viv-cycle-panel`) is in the bottom nav
  (`mobile-panels.js` `PANELS`) but **missing from the full-screen-sheet CSS**
  (`responsive.css:270-274`, a hardcoded 5-ID list). Tapping *Cycle* opens a
  panel that lives in a zeroed `.vp-stack` and is clipped/invisible. **Live bug.**
- **Study-detail panel** (`viv-study-panel`, key `study`) is in **neither** the
  bottom nav nor the sheet CSS → invisible on a phone. **Live bug** (core
  reading/authoring surface).
- **Plugin dock panels** (`plugin-panel-<id>`) and **contributed-viewer panels**
  (`viewer-panel-<id>`, the recent #1900/#1911 work) have **no mobile
  representation** at all — not in the nav, not sheet-styled.
- **`.registry-tabs` / `.iset-browse-tabs`** (a 7-tab strip) overflow with no
  scroll at 375px inside the Registry sheet and on the Investigations browse view.
- **Customizable/grouped rail** (`rail-customize.js`, #1884) reorder/pin controls
  are unverified for touch inside the 86vw drawer.

**Goal:** mobile covers every current dockable panel *and stays compatible going
forward* — a new panel registered with `VivPanelDock` appears on a phone with no
mobile-specific edit.

## Goals / non-goals / anti-goals

**Goals**
- Replace the two hardcoded panel lists with **runtime discovery** from
  `VivPanelDock`'s `REGISTRY`, so core + cycle + study + plugin + viewer + future
  panels all work on a phone automatically.
- Full-screen-sheet CSS keys off the shared **`.vp-dockable`** class, not an ID list.
- Bottom nav uses a **Core + "More" overflow menu** so a long panel set stays legible.
- Fix the `.registry-tabs` / `.iset-browse-tabs` horizontal overflow at phone width.
- Make the bottom-bar **icon come from the panel's own registered icon**
  (`opts.ghostIcon`), removing the hand-copied `ICON` map that silently drifts.
- A quick **touch-fit pass** on the redesigned/customizable rail inside the drawer.

**Non-goals**
- No change to desktop docking, the tab-merge feature, or any panel's content.
- No change to the breakpoint (`max-width:640px`) or the drawer/topbar mechanics.
- No new panel *modes* — plugin page/window modes already work (page renders in
  the content gutter; window opens a tab).
- Not touching the published-bundle data path beyond what already ships
  (`mobile-*.js` ride along as static assets).

**Anti-goals**
- Don't reintroduce a second hardcoded list anywhere (that's the bug).
- Don't make a contextual panel (study/graph, launcher-less) show in the bar when
  it isn't reachable.

## Approaches considered

1. **Targeted:** add `cycle`/`study` to the two hardcoded lists + a sheet rule per
   plugin/viewer id. Rejected — leaves the structural trap; plugin/viewer ids are
   dynamic so a per-id rule can't even be written ahead of time.
2. **Structural (chosen):** discover panels at runtime from `VivPanelDock.REGISTRY`
   and drive the sheet off `.vp-dockable`. One source of truth; future panels free.
3. **Full mobile rebuild** (dedicated mobile component tree). Rejected — far more
   than the problem needs; the sheet+bar model is sound, only its inputs are stale.

**Chosen: #2, with a Core + "More" overflow bottom nav.** (User-selected.)

## The design

### A. Class-based full-screen sheet (`responsive.css`)
Replace the 5-ID selector block (`responsive.css:270-274`) and the per-ID
inner-fill block (`:290-293`) with selectors keyed on the shared class every dock
panel already carries (`panel-dock.js` renders panels as `.vp-dockable`):

- `.vp-dockable:not([hidden])` gets the `position:fixed; inset:48px 0 calc(56px+safe-area) 0; z-index:600; …` sheet treatment (same values as today).
- The panel inner fills via a generic rule (`.vp-dockable:not([hidden]) > *` or an
  explicit `height:100%` on the known inner wrappers — builder picks the least
  invasive that keeps all panels filling; verify against chat/code/graph/studies/
  registry/cycle/study + a plugin panel).

This single change makes Cycle, Study, plugin and viewer panels render as proper
sheets. The affordance-hiding block (`:296-305`, resize/dock/pop-out) likewise
becomes class-based (`.vp-resize`, `.vp-dock-menu`, `.vp-icon[data-act="dock"]`
already are; drop the per-id resize-handle ids in favor of the `.vp-resize` class
they also carry — verify each handle has it).

### B. Runtime panel discovery (`panel-dock.js` + `mobile-panels.js`)
Add a small public accessor to `VivPanelDock` (it already has `REGISTRY` with
`key`, `panel`, `isOpen()`, `getDock()` and the `opts` holding `label`,
`ghostIcon`, `launcher`):

```
VivPanelDock.panels() -> [ { key, label, icon, panel, launcher, isOpen, setOpen } ]
```

one entry per registered panel (icon = `opts.ghostIcon || ''`, launcher =
`opts.launcher || null`, `setOpen(bool)` the panel's own open/close).

Rewrite `mobile-panels.js` to build its bar from `VivPanelDock.panels()` instead of
the hardcoded `PANELS`/`ICON`:

- **Relevance** of a panel on a phone = its launcher is `rendered()` **OR** it is
  currently open. This generalizes today's rules without naming panels: live-only
  panels (chat/code) and wrong-page panels (graph) have a hidden/absent launcher
  and drop out; a contextually-opened panel (study/graph) shows in the switcher
  while open so you can swap away and back, then drops out when closed.
  (Snapshot/read-only: launchers are `display:none` → correctly absent.)
- **Open semantics** unchanged: `openOnly(key)` iterates the discovered panels and
  calls each panel's `setOpen` — one open at a time. `setOpen` from the registry
  replaces the per-panel toggle closures (chat/code toggles are reached through
  the panel's own controller, so behavior is identical).
- **Icon** comes from each panel's `icon`; delete the hand-copied `ICON` map.
  Keep the bespoke `content` ("return to page") glyph only.

### C. Core + "More" overflow
Cap the inline bar at a core set (the launcher-ordered core panels, up to a small
N that fits a narrow phone — e.g. Content + up to 5). Any relevant panels beyond N
go into a **"More" button** that opens a simple sheet/popover listing them (label +
icon), each tapping through to `openOnly(key)`. The active panel, if it lives in
the overflow, is surfaced (bar shows "More" highlighted / or promotes the active
one). Builder picks the simplest highlight rule that keeps the active panel visible.

### D. `.registry-tabs` / `.iset-browse-tabs` overflow (`responsive.css`)
Inside the `@media (max-width:640px)` block, give these the same treatment
`.market-facets-row` already gets (`responsive.css:62-85`): `flex-wrap:nowrap;
overflow-x:auto; -webkit-overflow-scrolling:touch` + hidden scrollbar, so the
7-tab strip scrolls instead of overflowing. Desktop untouched.

### E. Rail-customize touch-fit (`responsive.css`)
Within the drawer at phone width, ensure `rail-customize.js` reorder/pin/customize
controls meet a ~44px touch target and don't overflow the 86vw drawer. CSS-only,
inside the media query; if a control can't be made usable with CSS alone, report
it rather than add JS (defer to a follow-up).

## What's left to the builder
- Exact selector for the panel-inner fill that covers all panels (A).
- The precise `VivPanelDock.panels()` shape and where to push the accessor (B) —
  must not disturb the tab-merge `REGISTRY` entry shape.
- The overflow threshold N and the active-in-overflow highlight rule (C).
- Which rail-customize controls need touch rules (E).

## Testing
- **JS unit tests** (`tests/js/`, `bash scripts/run_js_tests.sh`): a `fake_dom`
  test that registers several panels via `VivPanelDock.make` (incl. a launcher-less
  one and a plugin-style key) and asserts `VivPanelDock.panels()` returns them with
  label/icon/open; a `mobile-panels` test driving discovery → bar contents →
  overflow split → `openOnly` single-open invariant, incl. a contextual panel
  showing only while open.
- **Boot smoke:** serve a fixture workspace; confirm the new assets load and the
  app boots (as in the tab-merge branch).
- **Review Focus (phone-width behaviors tests won't fully cover):**
  1. Cycle/Study/plugin/viewer each open as a full-screen sheet (not clipped).
  2. A relevance set larger than N splits into Core + More with the active panel
     still reachable.
  3. A contextual panel (study) appears in the switcher while open and disappears
     when closed — no dangling button.
  4. Registry 7-tab strip scrolls horizontally at 375px; desktop unchanged.
  5. Snapshot/read-only: live-only panels (chat/code) stay absent from the bar.
- **Human acceptance:** a real phone-width eyeball of the sheets, overflow menu,
  and rail-customize touch targets (the layer JS can't verify).

## Risks
- `.vp-dockable` sheet rule could catch a non-panel element sharing the class —
  verify only true dock panels carry it (grep shows it's panel-only).
- Discovery relevance must exactly reproduce today's live-only/contextual hiding —
  pinned by the Review-Focus tests.
- Keep every change on this branch off `origin/main`; the tab-merge branch (PR
  #1919) is independent and must not be touched.
