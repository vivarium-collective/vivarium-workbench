# Configurable left rail — design

**Status:** proposed (awaiting approval)
**Date:** 2026-12-10
**Author:** Eran + Claude

## Intent & why

The left rail is the app's primary navigation, but it is rigid: items are
fixed in place, the WORKSPACE pages can't be hidden, and when the viewport
gets short the tail of the rail is simply cut off below the fold. Users want
the rail to be *theirs* — to decide what shows, where it shows, and crucially
**how each tool opens** (as a full center page or as a dockable side panel).

Three capabilities, from least to most ambitious:

1. **Responsive "More" overflow** — when the rail is too short to show every
   item, the overflow spills into a **"⋯ More"** box so nothing is ever
   unreachable. Flows back out when the window grows.
2. **Customize every item** — the Customize-sidebar list includes the
   WORKSPACE icons (Search, Investigate, Resources, Catalog, Process, Runs DB,
   Branch), not just study tools + plugins. Any item can be hidden.
3. **Per-tab placement mode** — in Settings, each tab can be set to open as a
   **Main page** or a **Dockable panel** (a "study tool"). This is the big one.

## Goals

- Nothing is ever truly unreachable: a hidden-by-overflow item is one click
  away in **More**; a customize-hidden item returns via **Reset sidebar**.
- Any rail item is show/hide-able and reorderable, WORKSPACE included.
- Every built-in tab can render **both** as a main page and as a dockable
  panel, switchable per-tab in Settings, persisted per-workspace.
- Per-workspace state (keyed `viv.rail.*.<ws>`), matching today's customize
  store — one workspace's layout never bleeds into another.
- Degrade cleanly in the published read-only bundle (no backend).

## Non-goals / anti-goals

- Not a general drag-and-drop canvas; reordering stays in the Customize list
  (as today). Panels keep their existing dock/float/resize behavior.
- Not touching plugin panels' own `mode` capability (page/dock/window) beyond
  reusing its vocabulary — plugins already choose their mode upstream.
- **Anti-goal:** a layout a user can wedge into un-navigability with no
  escape. Reset sidebar + the always-pinned brand/Settings/More affordances
  are the floor. (We allow hiding *everything else*, per the decision below.)

## Decisions already made (with Eran)

- **Placement-mode scope = Full:** *every* tab (WORKSPACE pages + STUDY TOOLS)
  can be set to Main page **or** Dockable panel; the missing representation is
  built for each so both always work.
- **Three modes (Page / Dock / Window):** built-in tabs get the same three
  modes plugins already have — `page`, `dock`, and `window` (a floating
  pop-out). Window reuses `VivPanelDock`'s floating state (`float`/undocked),
  so it's the dock representation shown undocked, not a new renderer.
  `allowedModes = ['page','dock','window']` for built-in tabs; `Search` stays
  `['page']` trigger-only (see "What's left").
- **Hide floor = Anything:** any WORKSPACE icon may be hidden. Reachability is
  guaranteed by the More overflow + Reset, not by pinning nav items.
- **One PR:** overflow + customize + placement ship together as a single
  feature branch, built task-by-task with TDD.

## How it works today (current state)

- `templates/index.html.j2` declares the rail (`#viv-rail`): three
  `.viv-rail-group[data-rail-group=…]` — `workspace` (`<a data-page=…>` links →
  center `#page-*` sections via the SPA router), `study-tools` (`<a
  id="viv-*-toggle">` buttons → `VivPanelDock` panels), `extensions` (plugin
  rows).
- `static/rail-customize.js` (217 lines) persists per-workspace show/hide +
  reorder (`viv.rail.customize.<ws>`), **skipping the workspace group entirely**
  (hardcoded invariant "WORKSPACE pages are never hidden"). It also owns a
  **fixed-count** overflow for EXTENSIONS only (`MAX_EXT = 6` → "⋯ More (n)").
- `static/panel-dock.js` `VivPanelDock.make({panel, key, …})` wraps an
  **existing** DOM element as a dockable panel (dock/float/resize/collapse,
  state persisted `viv.<key>.*`). Panels are built around a pre-existing
  `#viv-*-panel` element — so hosting arbitrary same-document DOM in a panel is
  exactly what the dock already does.
- Pages and panels are **the same document** — no iframes — so a tab's content
  element can be **reparented** between the center stage and a dock panel
  without re-rendering or losing state.

## Approaches considered (for capability 3)

**A. iframe both ways.** Render each tab's route in an iframe; a page = iframe
filling center, a panel = iframe in a dock panel. *Rejected:* built-in tabs are
`#page-*` sections in one document, not separate routes; iframing them is a
regression (heavier, loses in-app integration, cross-frame state). The Study
panel already iframes a route, but that's the exception, not the rule.

**B. Dual render paths per tab.** Hand-write both a page renderer and a panel
renderer for every tab. *Rejected:* ~12 tabs × 2 = a maintenance tax, and most
tabs' content is identical in both modes — duplicating it invites drift.

**C. DOM-relocation registry (chosen).** One **tab registry** maps each tab id
→ `{ label, icon, contentEl, defaultMode, allowedModes }`. A **placement
controller** reads the per-tab mode and *moves the single content element*
between the center **stage** container and a `VivPanelDock` panel slot. Page
mode = content in stage (SPA shows it); panel mode = content wrapped by
`VivPanelDock.make()`. Because it's same-document reparenting, state is
preserved and there is exactly one copy of each tab's content.

Chosen because it reuses the dock's existing "wrap an element" contract, keeps
one source of truth per tab, and extends the plugin-mode vocabulary already in
the codebase. Trade-off: a few tabs need light CSS so their content looks right
at both widths (a full-width page vs. a ~360px panel); handled per-tab.

## Design

### 1. Responsive "More" overflow (`rail-overflow`)

- A `ResizeObserver` on the rail's scroll container measures available height
  vs. the summed height of visible rail entries (brand, Settings, and the More
  button itself are reserved and never overflow).
- Entries beyond what fits — in current (customized) document order, across
  **all** groups — get a `viv-rail-overflowed` class and are listed inside a
  single **"⋯ More (n)"** popover anchored at the rail's bottom. Clicking an
  item in More activates it exactly as the rail entry would.
- Replaces the EXTENSIONS-only fixed-count overflow with one height-driven
  mechanism spanning the whole rail. Recomputes on resize, on
  customize/placement changes, and after plugins add rows (`refresh()`).
- Overflow is automatic + temporary; it is independent of customize-hide
  (deliberate) — the two never fight (hidden items aren't measured).

### 2. Customize every item (extend `rail-customize`)

- Drop the `group === 'workspace'` skip in `applyCustomize` +
  `openCustomizePopover`: the Customize list now shows WORKSPACE items too,
  under their group headers, each a checkbox + drag-reorder as today.
- Any item (WORKSPACE included) can be hidden; the hidden set already persists
  per-workspace. **Reset sidebar** clears it. No special floor — the brand,
  Settings gear, and More button live outside the customizable groups, so the
  user can always re-open Customize and Reset.

### 3. Per-tab placement mode (`rail-placement` + tab registry)

- **Tab registry** (`static/rail-tabs.js`): a declarative list of every
  built-in tab — `id`, `label`, `group`, `contentSelector` (its `#page-*` or
  `#viv-*-panel` element), `defaultMode` (`page` for WORKSPACE, `dock` for
  STUDY TOOLS — today's behavior), `allowedModes`
  (`['page','dock','window']`; `['page']` for `Search`).
- **Placement store** (`viv.rail.placement.<ws>`):
  `{ <tabId>: 'page' | 'dock' | 'window' }`, overriding `defaultMode`. Empty
  store ⇒ today's exact layout (zero-change default).
- **Placement controller:** on load and on change, for each tab, reparent its
  `contentEl`:
  - `page` → element sits in the center **stage**; the rail entry becomes a
    `data-page` navigation link; SPA shows/hides it as a page.
  - `dock` → element is wrapped by `VivPanelDock.make({panel: contentEl, key:
    tabId, …})` docked; the rail entry becomes a dock toggle (`aria-pressed`).
  - `window` → same `VivPanelDock` wrapping but set to its **floating**
    (undocked) state, so the tool pops out as a movable window.
  - Switching modes tears down the old wiring and sets up the new, moving the
    same element — no duplicate content, state preserved where the DOM allows.
- **Settings UI:** a new "Tabs" section in the Settings popover (below
  Customize sidebar) lists every tab with a three-way **Page / Panel / Window**
  segmented control (only the tab's `allowedModes` are offered). Changing it
  calls the placement controller live.
- **Reset layout** (existing button) also clears the placement store.

### Persistence summary (all per-workspace)

| Store key                     | Owns                                  |
|-------------------------------|---------------------------------------|
| `viv.rail.customize.<ws>`     | hidden set + per-group order (today)  |
| `viv.rail.placement.<ws>`     | per-tab page/dock override (new)       |
| `viv.<tabId>.*`               | each dock panel's dock/size/open (today)|

## What's left to the builder

- Exact per-tab CSS tweaks so a page-sized section reads well inside a ~360px
  panel and vice-versa (case-by-case; most need none).
- Whether `Search` (a ⌘K overlay, not a page) participates in placement — it
  has no center page today; proposed: registry marks it `allowedModes:['page']`
  trigger-only (stays as-is) rather than forcing a panel. Flagged for the plan.
- Icons/labels in the More popover reuse each entry's existing icon+label.

## Test strategy (TDD, Node-run pure functions + DOM fixtures)

Mirror the existing `rail-customize` test style (pure state functions +
`jsdom`-ish DOM assembled in the test):
- `computeOverflow` height math → which entries overflow at a given height.
- customize now includes workspace entries; hiding a workspace entry persists
  and re-applies.
- placement store round-trips; controller reparents the content element to
  stage (page) vs. a dock panel (dock) and updates the rail entry's role.
- zero-change default: empty stores ⇒ identical DOM to today.
