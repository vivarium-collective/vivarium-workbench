# Panel tab-merge — design

**Date:** 2026-12-08
**Status:** awaiting approval

## Intent / why

Let a user combine two docked panels into one tabbed container by dragging one
panel's **title bar** onto another panel's **title bar**. The two panels then
share a single space: only one is visible at a time, and a tab strip switches
between them. This reclaims screen real-estate when you want several panels
available in the same footprint without seeing them all at once.

Today the workbench can only put two panels in one column **co-visible** (both
showing, split by a drag-resize bar — Studies above Registry in the reference
screenshot). There is no "one-visible, switch-by-tab" container. This adds one.

## Behavior (confirmed with user)

- **Merge gesture:** drag panel A by its title bar, release over panel B's title
  bar (or over an existing tab strip) → A joins B's slot as a tab group. The
  **dragged** panel becomes the active tab.
- **Coexists with existing stacking** (user decision: *add alongside*). Title-bar
  → title-bar = tabs. Dropping on a panel **edge** still does today's
  `insert`/`split`/`edge` behavior, unchanged.
- **Switch:** click a tab → that panel fills the group body; the others are
  hidden (kept in the DOM) but still count as "open".
- **Un-tab** (user decision: *drag a tab out*): drag a tab chip out to an edge /
  drop-zone → it detaches back into its own docked panel through the existing
  dock commit path. When a group drops to one member it dissolves back into a
  plain panel.
- **N tabs:** a group holds 2+ panels; dragging a third title bar onto the strip
  adds it.
- **Reorder:** dragging a tab sideways within its own strip reorders it
  (nice-to-have; include only if it falls out cheaply).
- **Close (×):** closes the active tab's panel. If members remain, the next
  becomes active; if one remains, the group dissolves to a plain panel.
- **Pop-out (↗):** pops the active tab's panel to a native window (existing
  behavior); that panel leaves the group.
- **Persistence:** tab groups and the active tab persist in `localStorage`
  across reload, consistent with all other dock state.

## Goals / non-goals / anti-goals

- **Goal:** title-bar-onto-title-bar merge, tab switching, drag-out detach, with
  persistence and tests — localized to the existing engine.
- **Non-goal:** a third-party docking library. Everything here is bespoke
  vanilla JS; adopting dockview/golden-layout/etc. would be a rewrite against the
  grain and is explicitly rejected.
- **Non-goal:** tabbing native pop-out browser windows (they aren't in-app).
- **Anti-goal:** regressing the existing edge/insert/split stacking, or wedging
  upgraded browsers on the new layout shape.

## Approaches considered

1. **Extend the bespoke engine (chosen).** Add a `tab` drop kind to the pure
   dock math and a tab-group renderer to the DOM layer. Reuses the existing drag
   pipeline, ghost/label, persistence, and pop-out machinery almost verbatim.
   Blast radius: `panel-dock.js`, `chat-core.js`, `chat.css`, `tests/js/`.
2. **Adopt a docking library** (dockview / golden-layout / rc-dock). Rejected:
   the whole app is library-free vanilla JS served statically with no bundler;
   introducing a framework-coupled docking lib would mean rebuilding every panel
   consumer and a build step. Disproportionate to the ask.

## The how (decided design)

Files: `vivarium_workbench/static/panel-dock.js` (DOM/drag glue),
`vivarium_workbench/static/chat-core.js` (pure, unit-tested dock math),
`vivarium_workbench/static/chat.css`, `tests/js/`.

1. **Data model.** A side's layout is `viv.dock.order = { side: lanes }`, each
   lane an ordered list of panel keys. Introduce a **tab-group node** as a lane
   member: a tagged object `{ t: ["a","b"], active: "a" }` alongside bare string
   keys. A lane becomes a list of `(string | tabgroup)`. Update the accessors
   that read/write lanes: `sideLanes`/`setSideLanes`/`laneOf`/`ensureInOrder`/
   `replaceSide`, with legacy normalization (a bare key stays a bare key).

2. **Pure dock math (`chat-core.js`).** Add drop kind `{kind:'tab', relKey}`
   (merge into the group that owns, or will be created around, `relKey`).
   Extend `dropZone`/`dropTarget` so a release over a title-bar band (or an
   existing tab strip) yields `tab`, while edges still yield
   `edge`/`insert`/`split`. Unit-tested in `tests/js/`.

3. **Renderer (`panel-dock.js` `replaceSide`).** When a lane member is a
   tab-group, render a `.vp-tabgroup` wrapper = a tab strip (`.vp-tabs`, one
   `.vp-tab` per member built from its `.vp-tb-label`) + a body showing only the
   active member. Decouple `isOpen()` from `hidden` so an inactive tab is
   in-DOM-but-hidden yet still "open". Clicking a tab sets `active` and persists.

4. **DnD commit (`panel-dock.js`).** Handle the `tab` outcome: merge the dragged
   key into the target group (creating a group if the target is a plain panel,
   dissolving a group back to a panel at one member). Make each tab chip a drag
   handle feeding the **same** drag pipeline, so dragging a tab out reuses the
   existing edge/insert/split commit to re-dock it.

5. **CSS (`chat.css`).** `.vp-tabgroup`, `.vp-tabs`, `.vp-tab` (+ active state),
   borrowing `.registry-tabs` styling. Add a "Tab" outcome hint to the drag
   label/ghost.

6. **Migration.** Bump the one-time reset guard (`viv.panels.reset.v3`) so the
   new lane shape can't wedge upgraded browsers; normalize legacy `viv.dock.order`
   on read.

7. **Tests.** JS tests for the new `tab` dock-math kind and for the
   merge / add / detach / dissolve / close transitions on the layout model,
   alongside the existing dock-math suite.

## Left to the builder

- Exact tab-strip DOM (reuse `.registry-tabs` markup/CSS).
- Precise drop-zone geometry distinguishing "over title bar" from "over edge".
- Active-tab-after-close ordering details.
- Mobile (`responsive.css` full-screen sheets): keep at least not-worse; the tab
  strip should still switch members.
