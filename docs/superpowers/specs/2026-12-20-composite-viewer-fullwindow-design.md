# Composite viewer — full-window redesign (loom-owned)

**Intent / why.** The composite "Process" view reads as a cramped card: a
workbench-drawn header that duplicates the loom's own identity bar, a
collapsible graph treated as a card section, and the run controls + outputs +
emit line stacked at the bottom. Eran wants the viewer to **fill the window**,
the composite's identity + controls promoted to a **top menu bar**, the
**outputs/figures moved to a top tab**, and the **Run button up top**. The
React-Flow graph with its Process / Inspector / Nodes docks — the part that
works — is kept as-is.

## Goals
- The composite viewer **fills its container** (Registry dock panel, pop-out
  window, Study → Model tab). No bordered card, no collapse-graph-as-card,
  no bottom-stacked run/outputs.
- A single **top bar** (the "top menu") carries: name · module address ·
  counts (params · processes) · expandable description · run-command chip, and
  the actions **🔗 Share · { } JSON · § Wiring · </> Code · ▶ Run** (+ step/
  transport when a trajectory exists).
- A **top tab strip**: **Graph** (default) · **Outputs / Figures** ·
  **Wiring** · **JSON**. The body fills remaining height and swaps per tab.
  - Graph = the existing `DockContainer` + `ReactFlow` (Process/Inspector/
    Nodes docks, Layout/Detail/Views/Download, zoom) — unchanged.
  - Outputs = the existing `OutputsPanel` content (trajectory, figures, viz,
    download), full-height.
  - Wiring = the wiring audit (what the §Wiring button shows today).
  - JSON = the resolved composite JSON (what the { } JSON button shows today).
- **Single source of truth in the loom**, so pop-outs and the Study → Model
  tab get the same layout for free.

## Non-goals
- No change to graph internals: node rendering, the Process/Inspector/Nodes
  docks, the Layout/Detail/Views/Download menus, zoom, or drill-in sub-
  composite tabs.
- No change to run execution, local/cloud dispatch, or results storage.
- No change to the composite data model or `/api/*` endpoints.

## Anti-goals
- Don't regress the Study → Model tab embed or the standalone pop-out.
- Don't duplicate run/outputs logic workbench-side (that was Approach B).

## Constraints
- Loom is React + Vite; rebuild via `npm run build` (`tsc -b && vite build`)
  in `vivarium_workbench/loom/`, commit the regenerated `_dist` bundle.
  Baseline build verified clean (5s) and reproduces the committed bundle.
- Working-mode: dedicated worktree off current `origin/main` (which now has
  PR #2132), no AI attribution, squash-merge.
- The viewer is reused in: Registry panel (`composite-card.js` +
  `loom-embed.js`), Study → Model tab (`study-detail`), and pop-out windows.

## Approaches considered
- **A — redesign inside the loom (CHOSEN).** The loom renders a full-window
  layout (top bar + top tabs + body); the workbench card becomes a thin
  full-height mount. Clean, portable, single source of truth. Cost: a React
  refactor of `App.tsx` + a few panels, and a bundle rebuild.
- **B — workbench chrome wraps a graph-only loom (rejected).** No rebuild, but
  run + outputs live inside the loom today, so this duplicates them workbench-
  side and pop-outs / the standalone loom would miss the new layout.

## The decided how
1. **New loom layout** (the default for the workbench embed): a flex column —
   (a) **TopBar**, (b) **TabStrip**, (c) **Body** (fills remaining height,
   swaps on the active tab). Drill-in sub-composite tabs (`openTabs`) stay as a
   thin secondary row (they pick *which* composite; the main tabs pick *which
   view* of it).
2. **TopBar** = `CompositeInfo` extended: module address, counts, description
   toggle, run-command chip, and the action buttons Share / JSON / Wiring /
   Code / ▶ Run. The run trigger (from `ExploreRunBar`) and the transport
   scrubber move here.
3. **Main view switch**: replace the stacked body with a `tab` state
   (`'graph' | 'outputs' | 'wiring' | 'json'`, default `graph`), honouring the
   existing `?tab=` embed param. Each tab's body is the component that renders
   it today (graph surface / `OutputsPanel` / wiring audit / JSON viewer),
   re-parented from the stack into the swappable body.
4. **Retire**, for the workbench embed, the bottom run/outputs dock, the
   graph↔runbar grip, and the content-height (`header=off`) card mode. The
   embed becomes full-window (100% of its container).
5. **`composite-card.js` / `loom-embed.js`**: drop the duplicate header, the
   collapse-graph bar, and the pcard chrome; mount the loom iframe full-height
   in the panel. Keep the registry list + "Back to full registry". Pop-out
   stays (already works).
6. **Rebuild** `_dist`; verify Registry panel, Study → Model tab, and pop-out.

## Left to the builder
- Exact TopBar button order; whether Run shows step controls inline vs. only
  once a run exists.
- Whether to drop the per-card "maximize" now that the viewer fills the window.
- Tab-strip CSS to match the dock aesthetic (flush, like the merged menu bars).
- Whether the drill-in row sits above or below the tab strip.
