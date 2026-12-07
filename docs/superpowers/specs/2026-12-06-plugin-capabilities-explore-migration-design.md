# Plugin capabilities + context injection, and the Explore → plugins migration — Design

**Status:** Draft for approval (brainstorming output). Not yet planned or built.
**Depends on:** Phase 1 sidebar-nav redesign (PR #1884) landing first — it ships the
rail EXTENSIONS group, `plugin-loader.js`, and the `panelContext()` seam this builds on.

## Intent / why

Today the workbench has **two** ways to extend it, and neither scales:

1. **Plugins** (`vivarium_workbench.plugins` entry-point) — a FastAPI router + static
   dir + UI manifest; surfaces as a **global** rail EXTENSIONS row. No declared access
   to workspace data, and no idea which run/study the user is looking at.
2. **Contributed viewers** (`workbench_viewers.get_viewers(ws_root)`) — discovered in
   the workspace env-worker, surfaced on the **Explore / Visualizations** tab and the
   Simulations table; **run/study-contextual** but shoehorned (Blueprint Studio has to
   anchor itself to an arbitrary study just to get a clickable card).

The goal is **one** extension mechanism that **scales by what a plugin can access**. A
plugin *declares the workspace aspects it needs* and the workbench grants exactly those,
plus it **injects the current context** (the selected run/study/investigation) so a
result-viz plugin shows the right data automatically. Three access tiers seed it, drawn
from real consumers:

- **`runs.db:read`** — deep result visualization (most of today's viewers, incl. the
  parsimony 3D scene view, read run outputs).
- **`registry:read` / `registry:run`** — enumerate composites and **live-run**
  simulations (Blueprint Studio).
- **`investigation-graph:read`** — Matt Akamatsu's investigation-graph integration.

The `workbench_viewers` mechanism folds into this, and the **Explore tab is removed** —
its content (3D scenes from runs.db, ptools, etc.) surfaces through plugins instead.

## Goals

- A single plugin contract carrying **declared capabilities** + **automatic context
  injection**, backed by scoped accessors the workbench wires up.
- A **compatibility bridge** that surfaces every existing `workbench_viewers` tool as a
  plugin row, so removing Explore **loses no existing view** (parsimony 3D included).
- **Blueprint Studio** migrated to a first-class plugin as the end-to-end proof
  (`registry:run` + context).
- The **Explore / Visualizations tab removed**; saved 3D scenes remain reachable via the
  parsimony viewer (now a bridged/plugin row reading runs.db).
- Matt can build an investigation-graph plugin against `investigation-graph:read`
  immediately after 2a.

## Non-goals

- **Not** a hard security sandbox. Plugins run **in-process** (their router is merged
  into the app), so a plugin *could* import `lib` directly. Declared capabilities exist
  to (a) wire the right accessors + context and (b) show the user/Catalog what a plugin
  touches (consent/transparency) — **not** to contain untrusted code. (AI route exclusion
  stays the separate explicit `ai_excluded` mechanism; see §1.) Stated plainly so no one
  mistakes capabilities for isolation.
- **Not** migrating every viewer repo in 2a — the bridge covers them; they convert
  repo-by-repo in 2b+.
- **Not** touching the dock engine, pop-out, or resize (Phase-1 anti-goal holds).

## Anti-goals (failure even if it "works")

- Ending up with **three** mechanisms (plugins + viewers + a new thing). The bridge is a
  temporary adapter with a clear removal path, not a third contract.
- A plugin panel that opens empty because it never learned which run to show.

## Global constraints

- Phase 1 (PR #1884) must land first; 2a branches off `origin/main` once it merges
  (else it stacks on `feat/sidebar-nav-redesign`).
- No AI attribution in commits/PRs. Dedicated worktree per session. Squash-merge to main.
- Blueprint Studio migration touches **viva-multicell-blueprint** (second repo).
- Context flows one way (workbench → plugin). Viewer discovery stays in the **env
  worker** (workspace Python never runs in the HTTP process).

## Approaches considered

1. **Big-bang unification** — define the contract and convert every viewer repo
   (parsimony, ptools, human-atlas, v2ecoli, blueprint) in lockstep; delete
   `workbench_viewers` + Explore at once. *Rejected:* blocks on 5+ repos landing together.
2. **Incremental with a compatibility bridge** *(chosen)* — add capabilities + context
   to the plugin contract; a built-in adapter surfaces existing `workbench_viewers` as
   plugin rows (so Explore can be removed safely); migrate **one** viewer (Blueprint
   Studio) as the proof; convert the rest behind the bridge over time.
3. **UI-only move** — relocate the Explore gallery into the rail with no capability
   model. *Rejected:* doesn't deliver scalable declared access.

**Chosen: Approach 2**, phased (below).

## The design (decided)

### 1. Declared capabilities (backend)

`PluginRegistry` gains `capabilities(list[str])`; the names seed to:
`runs.db:read`, `registry:read`, `registry:run`, `investigation-graph:read`.
The loader records them in `PluginContributions` and in the `/api/plugins/manifest`
entry (so the frontend + Catalog can show them).

**`runs.db:read` scope (decided):** the accessor grants **enumeration** — list + read
*all* runs in the workspace — with the injected context supplied as the **default /
preselected** run. A context-only accessor would break every "open panel → pick which
run to view" viewer (parsimony, Simularium, Blueprint Studio open with no run
preselected); enumeration + a context default preserves the pickers *and* shows the right
data automatically.

**AI-route exclusion (decided):** capabilities do **not** auto-exclude routes — that is
too implicit. The existing explicit `reg.ai_excluded([...])` stays the only mechanism;
the Blueprint Studio live-run route declares itself excluded there.

Grant mechanism: the loader exposes a FastAPI dependency `plugin_access(name)` yielding a
**scoped accessor** whose sub-APIs are present **iff** declared — e.g. `access.runs`
(read runs.db for the current context), `access.registry` (enumerate / `.run()` iff
`registry:run`), `access.graph` (read the investigation graph). A plugin router uses
`Depends(plugin_access)`; an undeclared accessor is simply absent. The accessors are thin
wrappers over existing `lib/` helpers (`run_registry`, `simulations_index`,
`composite_runs`/`run_runner`, `investigations`), scoped to the request's workspace +
injected context.

### 2. Automatic context injection (frontend + backend)

- The workbench maintains a **current context**: `{run, study, investigation}`, derived
  from the SPA route + the user's selected run (there's already a run-hash seam in
  `study-detail.js`). A small `VivContext` holds it and emits change events.
- `panelContext()` (plugin-loader.js) is extended: `ctx.context` = the current
  `{run, study, investigation}`, and `ctx.onContextChange(cb)` lets a panel re-render on
  navigation/selection. `ctx.api()` **auto-attaches** the context as query params, so the
  backend accessor is scoped to the same run/study without the plugin plumbing it.
- Panels mount in-page via the existing `global[spec.entry](ctx)` call — unchanged; they
  just receive more on `ctx`.

### 3. The bridge — every Explore surface becomes a plugin surface (decided: preserve all)

Explore (`/api/analysis-tools` + `/api/saved-visualizations`) surfaces **more than**
`workbench_viewers`. All of it is preserved as plugin/bridged surfaces (user decision):

- **`workbench_viewers` contributions** (parsimony 3D, ptools, human-atlas, v2ecoli…) —
  a **built-in** plugin (`plugins/viewers_bridge`) calls the existing env-worker
  `analysis_viewers` discovery and surfaces each as a manifest row + panel. Kinds seen in
  the wild: `launcher`, `embed`, `embed-3d`, `embed-simularium`. Launcher → runs the
  descriptor's `launch(ws, study, run, ctx)` with the injected context (no study-anchor
  hack) and keeps the baked-href snapshot fallback. Embed → mount the declared `assets`.
- **Built-in Simularium viewer** (`analysis_tools.builtin_tools()` →
  `kind: embed-simularium`, discovers `*.simularium`) — moved into the built-in bridge
  plugin as an embed panel; not a `workbench_viewers` contribution, so it is handled
  explicitly.
- **Saved 3D scene packs** (`viz/3d/*.pack.json` + `.meta.json`, **disk files** served
  via `/contributed-viewer/<pkg>/`, NOT runs.db) and **report cards**
  (`viz/report_card/*.html`) from `/api/saved-visualizations` — surfaced by a built-in
  "saved visualizations" plugin panel reading the same `saved_visualizations` scan.

`/contributed-viewer/<pkg>/` keeps serving (the 3D viewer needs its pack files + per-pack
viewer config). The `viewers_bridge` plugin is removed once no repo ships
`workbench_viewers`; the built-in Simularium + saved-viz panels stay (they are core).

### 4. Blueprint Studio → first-class plugin (the proof)

Convert viva-multicell-blueprint's `workbench_viewers` Blueprint Studio into an
entry-point plugin: declares `registry:run` (+ `runs.db:read` to show results), serves
`blueprint_studio.html` as plugin static, and runs composites through the granted
`access.registry.run()` (or a namespaced plugin route) instead of the study-anchored
`/api/composite-test-run` href. Surfaces as a rail EXTENSIONS row; validates declared
capabilities + context end-to-end.

### 5. Remove the Explore tab

Remove the rail **Explore** link (`data-page="visualizations"`) and the
`#page-visualizations` page + `analyses-gallery`, plus dead refs (`_showExplore`,
`_loadAnalysesPage`/`_renderToolCard` nav cases). Every surface it hosted — contributed
viewers, the built-in Simularium viewer, saved 3D scene packs, and report cards — is
preserved as plugin/bridge panels per §3, so the view inventory is unchanged. The 3D
scenes are **disk packs served via `/contributed-viewer/`** (the earlier "scenes live in
runs.db" premise was wrong); the bridge keeps that route, so the view is identical.
This task lands **after** §3 is confirmed to surface every one of those views.

### 6. Published read-only bundle — snapshot plugins (decided: yes, in 2a)

Today `publish.py` snapshots `api/analysis-tools.json` + `api/saved-visualizations.json`,
and the Explore gallery renders offline from them; but `plugin-loader.js` no-ops when
`/api/plugins/manifest` is unreachable, so plugins don't render in a static bundle. Since
Explore's content moves to plugins, 2a adds a **plugin snapshot path**: `publish.py`
writes `api/plugins/manifest.json` + each plugin's static assets into the bundle, and
`plugin-loader.js` + `data-source.js` read the snapshot when there's no live server — so
published showcase sites keep the 3D-scene / report-card / viewer panels. Panels that
require a live backend (e.g. Blueprint Studio's `registry:run`) degrade to view-only
offline, exactly as the Launch buttons do today.

## Phasing

- **Phase 2a** (this effort, one branch): §1 capabilities + §2 context injection, §3
  bridge (incl. built-in Simularium + saved-viz panels), §4 Blueprint Studio migration,
  §5 Explore removal, §6 published-bundle plugin snapshot. Ships the mechanism and retires
  Explore with the full view inventory preserved both live and in published bundles. This
  is a larger 2a than the minimal option — a consequence of "preserve all + keep offline."
- **Phase 2b+**: migrate parsimony / ptools / human-atlas / v2ecoli viewers from the
  bridge to first-class plugins, repo-by-repo; retire the bridge; Matt's
  investigation-graph plugin on `investigation-graph:read`.

## What's left to the builder

- Exact shape of the scoped accessor objects (method names, return models) and how
  `plugin_access` reads the injected context from the request.
- `VivContext` event wiring (where "current run" is authoritative vs the route) and how
  `onContextChange` is debounced.
- Whether the bridge is a built-in plugin package or a loader-level adapter (lean: a
  built-in plugin, so it uses the same manifest path).
- Test seams: capability-gating (declared vs granted), context-param attachment, bridge
  descriptor→manifest mapping (incl. `embed-3d`/`embed-simularium` kinds), Blueprint Studio
  run through the accessor, Explore removal (no orphaned refs; every view still reachable),
  and the published-bundle plugin snapshot (manifest + panels render offline).
- Exact kind→panel mapping for each `workbench_viewers` kind, and whether the built-in
  Simularium + saved-viz panels live in the `viewers_bridge` plugin or a sibling built-in.
- The plugin-snapshot format in `publish.py` (manifest + per-plugin assets layout) and how
  `data-source.js` chooses live vs snapshot for `/api/plugins/*`.
