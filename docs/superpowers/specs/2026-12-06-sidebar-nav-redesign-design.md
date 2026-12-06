# Sidebar navigation redesign — content-in-page, managed panels, plugin-extensible

Date: 2026-12-06
Status: Draft (pending approval)
Related: `2026-11-23-workbench-plugin-system-design.md`, `2026-11-24-plugin-reorg-design.md`,
PR #1848 (plugin panels get a dock frame + resize, merged).

## Intent & why

The left rail mixes two kinds of destinations in one flat list — SPA **pages**
(Investigate, Resources, Catalog, Process, Runs DB, Explore) and **dockable
panels** (Studies, Registry, Cycle, Chat, Code) — plus a plugin launcher well.
The panels auto-open and then **never close**, so whatever opened on one page rides
along onto every other page. The result is visual clutter and an unclear mental
model of what belongs where.

Two concrete symptoms, confirmed in the code today:
- The panels don't even follow the same rule. **Registry** is page-gated (opens on
  Process, `#modules`). **Studies** is *not* page-gated — it opens once as soon as
  any studies exist (`studies-panel.js applyDefault`), then persists everywhere. So
  "Investigate owns Studies" is an illusion; Studies opens because *data exists*.
- **Nothing auto-closes.** Leaving a page does not retract its panel.

We want the rail to express real relationships cleanly, remove the clutter, make
pages scope to the loaded investigation where it helps, and give **plugins** a
first-class, well-organized way to extend the sidebar.

## Goals

- A rail whose organization makes "what belongs where" obvious at a glance.
- The browsers that *are* a page's content (Studies, Discovery, Registry, Cycle)
  live **inside their page**, not as free-floating windows.
- Panels that remain (plugins, Chat, Code, knowledge views) are **managed**: they
  come and go with context and don't accumulate.
- Plugins are a **first-class rail section** and can contribute **pages / in-page
  sections**, not just a floating panel.
- The rail degrades gracefully when it can't fit everything (**overflow**) and the
  user can **curate** what shows.
- Pages can be **scoped to the active investigation** (`window._currentInvestigation`,
  which already exists and is read by several views).

## Non-goals

- Rebuilding the dock engine. The merged `panel-dock.js` (unified `.vp-grip`,
  engine-guaranteed `.vp-resize`, pop-out parity) stays as-is and is the substrate
  for the panels that remain.
- Changing the study/investigation **data model** or on-disk shapes.
- A full re-architecture of navigation around the investigation (that is the
  "north-star" Approach C; this design only keeps the door open to it).

## Anti-goals (what would make this a failure even if it "works")

- Replacing "panels that never close" with "tabs that hide everything" — burying
  content the user needs at a glance is as bad as clutter.
- A plugin contract so different from today's that the merged plugin-panel work or
  existing plugins (e.g. the vivaapi plugin) break.
- A rail that silently drops destinations when it overflows with no way to reach them.
- **Removing the dockable-panel capability.** Content-in-page is additive; taking
  away the floating/pop-out panel form (so a browser can only be seen inside its page)
  is a regression. The lever against clutter is *managing* panels (auto-collapse), not
  deleting them.

## Constraints

- Must not regress the merged dock engine or existing plugins.
- The investigation-context plumbing exists (`_currentInvestigation`,
  `_currentInvestigationStudy`) and should be reused, not reinvented.
- Mobile: the rail already collapses and panels open as full-screen sheets
  (`responsive.css`); the new grouping + overflow must have a sane mobile form.
- The SPA page shell lives in `walkthrough.js`; each browser is its own module
  (`studies-panel.js`, `registry-panel.js`, …). Changes are spread across these.

## Approaches considered

- **A — Page with a context column.** Each page absorbs its browser as a resizable
  in-page column; investigation-scoping is a filter; plugins declare a page or a
  section in a page. Content-in-page, lowest risk, keeps today's pages.
- **B — Tabbed pages.** Browsers become tabs within each page. Cleaner for many
  sections but hides content behind tabs (hits an anti-goal) — kept only as an
  option *inside* a page where a section has sub-views.
- **C — Investigation workspace shell.** Loading an investigation reframes the whole
  app around its facets. Most directly realizes "everything investigation-specific"
  but is a navigation re-architecture — too big/risky for now.

**Chosen: a combination (the user's "b").** Take Approach **A** (fold the core
browsers into their pages) for content that *is* a page, **plus** the organization
and management ideas from the reference mockup (labeled rail groups; plugins as a
named section; auto-collapse-inactive; customize show/hide/reorder; overflow) for
everything that stays a panel. Design A's investigation **filter** so it is the
same plumbing C would later promote to a top-level shell — so we can grow into C
without rework. B's tabs are reserved for sub-views within a page.

## The decided design

### Rail structure (labeled groups)

```
┌─ workspace switcher (name ▾  ↗) ─────────┐
│                                           │
│  WORKSPACE            ← SPA pages         │
│    Search                                 │
│    Investigate                            │
│    Resources                              │
│    Catalog                                │
│    Process                                │
│    Runs DB                                │
│    Explore                                │
│                                           │
│  STUDY TOOLS          ← browsers + tools  │
│    Studies   ·  Discovery  ·  Registry    │
│    Cycle                                  │
│    Chat      ·  Code       (tools)        │
│                                           │
│  EXTENSIONS (PLUGINS)          [ + ]      │
│    ● EcoCyc                                │
│    ● Marine Microbiome                    │
│    ○ Simulation Hub                       │
│    …                                      │
│    ⋯ More (n)         ← overflow popover   │
├───────────────────────────────────────────┤
│  Plugins (n)  ·  Settings  ·  About        │  ← footer
└───────────────────────────────────────────┘
```

- Three labeled zones + a footer. **Settings moves to the footer with About and
  Plugins** (it is not a study tool).
- **WORKSPACE** = the SPA pages, unchanged destinations.
- **STUDY TOOLS** = the browsers (Studies, Discovery, Registry, Cycle) and the tools
  (Chat, Code). After Phase 2 the browsers' rail entries become **page jumps** (go to
  the page + focus its section), not panel toggles; the tools stay as summon surfaces.
- **EXTENSIONS (PLUGINS)** = one row per plugin with a status dot (● active / ○
  inactive) and a **+** to add; replaces today's floating launcher-above-a-well.

### Content-in-page (browsers get an in-page home — additive, panels kept)

- **Studies, Discovery, Cycle → Investigate page.** **Registry → Process page.** The
  browser renders as an in-page pane (resizable left column by default; a page may
  use B-style sub-tabs internally where it already has many sub-views). This in-page
  home is the **default** way to see the browser on its page.
- **The floating/dockable panels are NOT retired.** Content-in-page is *additive*:
  the same browser stays available as a managed dockable panel (pop-out / dock via
  the engine) for users who want it alongside another page or in its own window.
  `_openStudiesPanel` / `_openRegistryPanel` keep opening the panel; a new affordance
  focuses the in-page section. The managed treatment (auto-collapse-inactive) is what
  keeps the panel form from re-accumulating into clutter — removal is not the lever.
- **Chat and Code stay as summon-on-demand surfaces** (pop-out / overlay via the dock
  engine) — they are tools, not page content — and get the managed treatment below.

### Managed panels (for what remains)

- **Auto-collapse inactive:** a panel/surface that loses focus or whose context is
  left collapses automatically instead of persisting. (From the mockup's "Dock
  Layout → Auto-collapse inactive".)
- **Customize:** a popover to show / hide / reorder / add / reset rail entries
  (mockup's "Customize Menu Bar"). User curation is the primary overflow control.
- **Dock-layout presets + saved layouts:** power-user layer (Phase 4).

### Overflow

- The rail shows what fits in each group, then a **⋯ More (n)** control opens a
  popover/icon-grid of the hidden entries. Works with customize: curated-away entries
  live in the same popover. Never silently drop a destination.

### Plugin contract (contributable pages / sections)

- Extend the manifest/registration so a plugin can declare, in addition to today's
  panel: a **page** (a WORKSPACE/EXTENSIONS destination with its own view) and/or an
  **in-page section** (slotted into a named page region), each **optionally
  investigation-scoped**. Backward-compatible: a plugin that declares only a panel
  keeps working. (Aligns with and extends `2026-11-23-workbench-plugin-system-design.md`.)

### Investigation scoping

- Pages read `_currentInvestigation`; where it makes sense (Resources, Runs DB, and
  the folded browsers) they filter to the loaded investigation, with a clear "all /
  workspace-level" state when none is loaded. This filter is the seam that a future
  Approach-C shell would promote to top-level.

## Phasing

| Phase | Ships | Risk |
|---|---|---|
| **1** | Rail regroup into WORKSPACE / STUDY TOOLS / EXTENSIONS; plugins as a named section with status + add; Settings→footer with About+Plugins; auto-collapse-inactive; customize (show/hide/reorder/add/reset) + automatic overflow | low — pure nav; no page internals touched |
| **2** | Give core browsers an in-page home (Studies/Discovery/Cycle→Investigate, Registry→Process) as the default view, **keeping them available as managed dockable panels** (not retired); Chat/Code stay as managed summon surfaces | medium |
| **3** | Investigation-scoping of pages + the contributable page/section plugin contract | medium |
| **4** | Saved dock layouts; headroom to grow toward the investigation shell (C) | low, optional |

**Phase 1 is approved to lead** (visible clutter fix first, no page-internal risk).

### Phase 1 detail (the first implementation target)

1. Restructure `.viv-rail` in `index.html.j2` into the three labeled groups
   (WORKSPACE / STUDY TOOLS / EXTENSIONS) + footer; move the Settings trigger into
   the footer next to About and Plugins. Keep today's STUDY TOOLS entries as-is.
2. Promote the plugin launcher well into a named **EXTENSIONS (PLUGINS)** section:
   **one row per plugin** (status dot ● = loaded OK), expandable to its panels; the
   header + `[+]` live statically in the template, `plugin-loader.js` populates rows.
   `[+]` and footer "Plugins" both open the existing **Catalog** (no new endpoints).
   Only enabled plugins appear (the manifest serves enabled only) — surfacing
   installed-but-disabled plugins and enable/disable-from-rail is a later phase.
3. Add **auto-collapse-inactive** as a **thin engine-level layer**: a declarative
   panel→route map; the dock engine calls `ctl.collapse()` (the recoverable 16px
   strip, not `close()`) when the user navigates away from a panel's bound route.
   Generic — it does not rewrite each module's auto-open; behind a setting
   (`viv.rail.autocollapse`, default on) in the Settings popover.
4. Add the **Customize** popover (show / hide / reorder / add / reset), persisted
   per workspace (`viv.rail.customize.<workspace>`); customize-reset clears only
   rail state, never dock geometry (distinct from the existing dock "Reset layout" /
   `_vivResetPanels`). Core WORKSPACE pages are **reorderable but not hideable**;
   STUDY TOOLS + EXTENSIONS can be hidden and reordered. Add **automatic overflow**
   (`⋯ More (n)`) scoped to the EXTENSIONS group (the fixed groups always fit).
5. No change to page internals or the browser/page association yet (that is Phase 2).

### Builder-check resolutions (2026-12-06)

Owner decisions (from the brainstorm):
- **Auto-collapse** = thin engine-level layer (panel→route map + `collapse()`), not a
  per-panel rework and not deferred.
- **Plugin management** = nav only in Phase 1; `[+]`/footer Plugins open the Catalog;
  no new enable/install/disabled-listing endpoints yet.
- **Plugin rows** = one row per plugin (expandable), not one per panel.
- **Customize scope** = reorder anything; hide only STUDY TOOLS + EXTENSIONS (core
  WORKSPACE pages can't be hidden).

Builder's calls (settled, not owner-facing):
- Settings stays a **popover** (`#viv-settings-popover` / `_vivToggleSettings`),
  re-anchored in the footer — no new Settings page.
- Overflow scoped to EXTENSIONS; `viv.rail.autocollapse` default `'1'`; customize key
  `viv.rail.customize.<_workspaceName>`; EXTENSIONS header static + loader-populated,
  with a hidden/hint state at zero plugins.
- "Discovery" as its own STUDY TOOLS entry is deferred to Phase 2 (a content-in-page
  question); Phase 1 keeps the current entries (Studies, Cycle, Registry, Chat, Code).

## What's left to the builder

- Exact visual spec of group headers, status dots, the overflow popover, and the
  customize popover (match the merged design system; `dataviz`/style tokens).
- The panel→route map contents for auto-collapse (which panel binds to which route;
  Chat/Code as route-exempt tools) — fill from the current panel modules.
- Persistence shape/keys for Phase 4 **saved layouts** (follow existing `viv.*`
  conventions; the Phase 1 keys are fixed above).
- Whether a folded browser uses a column or sub-tabs *within* its page (Phase 2,
  per page).
- Mobile form of the groups + overflow.
```
