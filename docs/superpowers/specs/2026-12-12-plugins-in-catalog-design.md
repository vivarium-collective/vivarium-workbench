# Plugins in the Catalog — Design

**Status:** approved-pending (awaiting human sign-off)
**Date:** 2026-12-12
**Author:** (design discussion)

## Intent & why

A workbench user who wants the parsimony 3D viewer — or any workbench plugin —
has no discovery path. The **EXTENSIONS "+"** button on the left rail opens the
in-app **Catalog** (the "Market"), but the Catalog's **Artifacts** tab filters
only by `process | composite | study | investigation`. Plugins are nowhere in
it, so the "+" dead-ends. Meanwhile the ecosystem already *has* a canonical,
published plugin ledger (`plugins.json` in viva-catalog) that viva-docs consumes
— the workbench and the public hub just don't.

This closes that loop: plugins become a first-class **artifact type** in the
Catalog, **enable-able in one click** from the workbench, and **browsable** on
the public viva-catalog hub — all three surfaces reading the one existing ledger.

The concrete trigger: on viva-mgen the parsimony viewer was migrated from a rail
**plugin** to a per-study **viewer card** (viva-mgen #80), so EXTENSIONS reads
"No plugins yet." The user wants parsimony-3d re-enabled as a plugin there too,
and — more generally — plugins discoverable and installable from the Catalog.

## Goals

- **Plugins are a 5th artifact type** in the workbench Catalog → Artifacts tab,
  rendered from the published `plugins.json`, each showing per-workspace state
  (enabled here / installed in venv / available) and repo/docs links.
- **One-click enable / disable** from a plugin card: install the plugin's pip
  spec into the workspace venv and add/remove its slug in `workspace.yaml
  plugins:`, then tell the user to **restart** to load it.
- **EXTENSIONS "+"** deep-links into Catalog → Artifacts filtered to plugins.
- **Public hub (viva-catalog)** surfaces plugins as a browse-only section of the
  ecosystem Explorer, reading the same `plugins.json`.
- **viva-docs** catalog page keeps showing plugins (already built; verify/align).
- **viva-mgen** re-enables `parsimony-3d` (the per-study 3D card stays as-is).

## Non-goals

- No new plugin ledger or schema. `plugins.json` (viva-catalog, published) is the
  single source of truth; add fields to it only if strictly required (it already
  carries slug, pip, entry_point, requires, repo, description, adds, tags).
- No hot-reload. Enabling a plugin requires a **server restart** to pick up its
  entry point (see Approaches). This matches how module installs already behave.
- No install affordance on the public hub — it is a static site with no venv.
- No change to the per-study viewer-card (`get_viewers`) mechanism. Plugins and
  viewer-cards remain two distinct surfaces; parsimony-3d legitimately appears in
  both after this.
- No redesign of the Market facets (Repositories / Map / Methods / Artifacts).
  Plugins slot into the existing Artifacts type-filter.

## Anti-goals (would make this a failure even if it "works")

- Silent enable that appears to do nothing because the running server hasn't
  reloaded — the UI MUST state plainly that a restart is needed and confirm the
  pip install + yaml edit succeeded.
- A plugin list that drifts from the ledger (hardcoded names). Every surface reads
  `plugins.json`; the only workspace-specific overlay is *enabled-state*.
- Breaking the offline/local path: the workbench must still render the plugins tab
  (from the bundled fallback copy of the ledger) when gh-pages is unreachable.

## Constraints (carried from the codebase)

- **Plugin enablement model** (`vivarium_workbench/plugins/discovery.py`,
  `loader.py`): a plugin is loaded at app-lifespan startup iff its entry point is
  discoverable (pip-installed) AND its slug is in `workspace.yaml plugins:` (or the
  `VIVARIUM_WORKBENCH_PLUGINS` env allowlist). Built-in plugins (e.g.
  `viewers_bridge`) are always-on and exempt. ⇒ enable = pip install + yaml edit +
  restart.
- **Reuse the install path**: `lib/catalog_install_views.py` already pip-installs
  into the workspace venv and mutates `workspace.yaml` inside its `action()`,
  using `lib/workspace_yaml.py` (load/save) and `lib/pyproject_edit.py`. The new
  enable endpoint reuses these, not a parallel implementation.
- **CSRF/origin guard**: every mutating route calls `_csrf_ok()`; the new
  `/api/plugin-enable` / `/api/plugin-disable` are POST and inherit it.
- **Path/value safety**: the plugin slug and pip spec come from the ledger, but
  must still be validated against the ledger (never executed as free user input).
- **Hub is zero-toolchain**: the slim shell (`vivaworkbench` repo root: `app.js`,
  vanilla ESM, no bundler) must keep its plain `python3`/`node` test seam. Plugins
  there = one more `fetch` + render function.
- **No AI attribution** in commits/PRs (repo rule).

## Approaches considered (for the one real fork: how "enable" takes effect)

1. **Restart-based (CHOSEN).** `enable` performs the pip install + the
   `workspace.yaml plugins:` edit, then the UI shows "Enabled — restart the
   workbench to load it." Entry-point discovery and router mounting happen at
   startup, so this is the honest, robust path; it mirrors module installs (which
   also need the server to pick them up) and is a fraction of the work.
2. **Hot-reload (rejected).** Dynamically mount the plugin's `APIRouter` + UI
   manifest into the live app with no restart. Rejected: entry-point discovery and
   FastAPI route/static mounting are import/startup-time; doing it mid-process is
   fragile, hard to unwind on disable, and buys little over a one-line restart.

(The browse-vs-install and keep-card-vs-re-enable forks were settled in
discussion: install-capable in the workbench; re-enable parsimony-3d on mgen.)

## The how (decided)

### Data source
All surfaces read the published ledger
`https://vivarium-collective.github.io/viva-catalog/plugins.json`
(canonical; 4 entries today). The workbench falls back to the bundled copy
(`viva_catalog.load_plugins()` / `viva_superpowers` fallback — the same resolution
`canonical_plugins()` already uses) when the live feed is unreachable, so the tab
works offline. Per-plugin fields consumed: `name` (slug), `display_name`,
`description`, `adds`, `requires`, `repo`, `pip`, `entry_point`, `tags`, `status`.

### Piece 1 — Workbench Catalog → Artifacts tab (`static/walkthrough.js`)
- Add a `plugin` entry to the Artifacts type-filter: the `.market-type-chip`
  `data-type` set becomes `all | process | composite | study | investigation |
  plugin`, and the stored `viv.market-type` allowlist is extended to match
  (`walkthrough.js` ~L6419–6420, L7294).
- Fetch the ledger once (live → fallback) and render plugin cards in the results
  host when `typeFilter === 'plugin'` (and in the `all` view). A card shows:
  display name, description, "adds", `requires` chips, repo/docs links, and a
  **state badge** computed workspace-side:
  - **enabled here** — slug in this workspace's `workspace.yaml plugins:`,
  - **installed** — entry point importable in the venv but not enabled,
  - **available** — neither.
- Action button per card: **Enable** (available/installed) or **Disable**
  (enabled), calling the endpoints below, then surfacing the restart notice.

### Piece 2 — Enable/disable endpoints (`api/app.py` + a new `lib` module)
- `POST /api/plugin-enable` `{ name }`: look the slug up in the ledger; pip-install
  its `pip` spec into the workspace venv (reusing the `catalog_install_views` /
  `install_views` install helper); add the slug to `workspace.yaml plugins:` via
  `workspace_yaml` load/save (idempotent, order-preserving). Return
  `{ ok, name, installed: bool, restart_required: true, log }`.
- `POST /api/plugin-disable` `{ name }`: remove the slug from `workspace.yaml
  plugins:` (leave the pip package installed — uninstall is a separate, later
  concern). Return `{ ok, name, restart_required: true }`.
- Both are thin routes over a new `lib/plugin_enable_views.py` (pure
  `(body, status)` builders, `subprocess`/helpers bound at module level for test
  monkeypatching — the house style of `catalog_install_views`).
- Built-in plugins and unknown slugs are refused (400/404). CSRF-guarded.

### Piece 3 — EXTENSIONS "+" deep-link
The rail's EXTENSIONS "+" already navigates to the Catalog; point it at the
Artifacts facet pre-filtered to `plugin` (set `window._marketFacet='all'` +
`window._marketType='plugin'` on navigation), so the "+" lands on the plugin list.

### Piece 4 — Public hub Explorer (`vivaworkbench` repo, `app.js` + `index.html`)
Add a browse-only **Plugins** section to the slim shell: one more `fetch` of
`plugins.json` in `loadData` (tolerant of failure, like the ecosystem.json load),
and a render function listing plugin cards (name, description, adds, requires,
repo link). No enable action. Surface it either as a group within **Explore** or a
small dedicated view — builder's choice, matching the existing view style; add the
same zero-toolchain node test as the other views.

### Piece 5 — viva-docs
The catalog page already live-fetches `plugins.json` (prior program #39/#40).
Verify it renders the current 4 plugins and is visually consistent with the
"Artifacts/plugins" framing; align copy only if needed. Likely no code change.

### Piece 6 — viva-mgen
Add `plugins:\n  - parsimony-3d` to `viva-mgen/workspace.yaml` (there is no
`plugins:` key today). The per-study "3D Cells" viewer card is unchanged; the
plugin and the card coexist by design. viva-mgen must have `viva-parsimony[workbench]`
resolvable in its publish/runtime env (it already depends on viva-parsimony) — the
builder verifies the entry point loads.

## What's left to the builder

- Exact card markup/CSS to match the existing Market artifact cards.
- Whether the hub surfaces plugins as an Explore sub-group vs a small dedicated
  view (either is fine; follow the sleekest fit).
- The precise install-helper call to reuse (`catalog_install`'s PyPI branch vs
  `import_install`) — whichever installs a `pip`-spec string into the workspace
  venv with the least new code.
- Test coverage per the plan's Review Focus (below), especially: offline ledger
  fallback, enable on an already-enabled plugin (idempotent), disable of a
  not-enabled plugin, unknown/built-in slug refusal, and the restart-notice
  surfacing.
