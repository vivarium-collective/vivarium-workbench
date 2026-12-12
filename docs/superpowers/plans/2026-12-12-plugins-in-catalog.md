# Plugins in the Catalog — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make workbench plugins a first-class, one-click-enable artifact type in the in-app Catalog, a browse-only section on the public hub, and keep viva-docs aligned — all reading the one published `plugins.json`.

**Architecture:** `plugins.json` (viva-catalog, published; read via `viva_superpowers.catalog.load_plugins()` with offline fallback) is the single ledger. The workbench adds a read endpoint that merges the ledger with per-workspace enabled/installed state, two mutating endpoints that reuse the existing install path + `workspace_yaml`, and a `plugin` type in the Market Artifacts tab. Enabling is **restart-based** (entry points load at app startup). The hub slim shell adds one more `fetch` + render. viva-mgen re-enables parsimony-3d.

**Tech Stack:** FastAPI + vanilla-JS workbench (`vivarium-workbench`); zero-toolchain ESM hub (`vivaworkbench`); mkdocs (`viva-docs`); workspace YAML (`viva-mgen`). Tests: `pytest` (workbench), `node tests/js/*.js` with `fake_dom.js` (workbench JS), `node tests/js/*.mjs` (hub).

**Spec:** `docs/superpowers/specs/2026-12-12-plugins-in-catalog-design.md`

## Repos & isolation

This plan spans **four repos**; each repo's work is its own worktree/branch/PR.
- **Tasks 1–4** → `vivarium-workbench` (one branch; sequential, coupled).
- **Task 5** → `vivaworkbench` (hub).
- **Task 6** → `viva-docs`.
- **Task 7** → `viva-mgen`.
Tasks 5/6/7 are independent of 1–4 and of each other.

## Global Constraints

- **No AI attribution** in any commit message or PR body/title.
- **Never hardcode a plugin list.** Every surface reads the ledger
  (`load_plugins()` server-side; `plugins.json` / the `/api/plugins-catalog`
  endpoint client-side). The only workspace-specific data is enabled/installed state.
- **Offline-safe.** The workbench plugin tab must render when the live gh-pages
  ledger is unreachable: the server endpoint uses `viva_superpowers.catalog.load_plugins()`,
  which already resolves live→bundled-fallback. The hub plugins section must degrade
  gracefully (empty/hidden) on fetch failure, exactly like its `ecosystem.json` load.
- **Reuse, don't re-implement.** Enable reuses `lib/install_views.import_install`
  (pip into the workspace venv) and `lib/workspace_yaml.{load,save}_workspace`.
  New `lib` modules are pure `(body, status)` / `(dict, status)` builders with
  `subprocess`/helpers bound at module level for monkeypatching (the
  `catalog_install_views` house style). No `import server`.
- **CSRF-guarded.** `/api/plugin-enable` and `/api/plugin-disable` are POST and
  inherit `_csrf_ok()`.
- **Restart-based enable is explicit.** Every enable/disable response carries
  `restart_required: true`; the UI states plainly that a restart is needed and only
  claims success after the install + yaml edit both succeed.
- **workspace.yaml round-trips.** Edits go through `workspace_yaml` load/save,
  preserve existing keys, and are idempotent (no duplicate slug).
- **Hub stays zero-toolchain** (plain `python3`/`node` tests; no bundler).

## Review Focus

- **Offline ledger:** live `plugins.json` fetch fails → workbench plugin tab still
  renders from the bundled fallback; hub plugins section hides/empties without error.
- **Idempotent enable:** enabling an already-enabled plugin does not duplicate the
  slug in `workspace.yaml plugins:` and returns ok.
- **Bad-target refusal:** enable/disable of an unknown slug → 404; of a built-in
  plugin → 400; neither mutates `workspace.yaml`.
- **Install-failure isolation:** a failed pip install returns an error + log and
  leaves `workspace.yaml` unmutated (no half-enable).
- **YAML preservation:** enable/disable keeps every other `workspace.yaml` key and
  value intact (round-trip), and `plugins:` ends well-formed.

---

### Task 1: `GET /api/plugins-catalog` — ledger + per-workspace state

**Repo:** vivarium-workbench

**Files:**
- Create: `vivarium_workbench/lib/plugins_catalog_views.py`
- Modify: `vivarium_workbench/api/app.py` (register the route in the thin-route table near the other `Registry & catalog` routes)
- Test: `tests/test_plugins_catalog_views.py`

**Interfaces:**
- Produces: `plugins_catalog(ws_root: Path) -> tuple[dict, int]` returning
  `({"plugins": [ {name, display_name, description, adds, requires, repo, pip, entry_point, tags, status, installed: bool, enabled: bool} ]}, 200)`.
  Build by reading the ledger via `viva_superpowers.catalog.load_plugins()` (bind the
  import at module level so tests monkeypatch it) and overlaying state from
  `vivarium_workbench.plugins.discovery.plugin_status(ws_root)` (rows
  `{name, installed, enabled, api_version}`, matched by `name`). A ledger entry with
  no status row is `installed=False, enabled=False`.
- Consumed by Task 3.

- [ ] **Step 1: Write the failing test** — `test_plugins_catalog_merges_ledger_and_state`: monkeypatch the module's `load_plugins` to return two fake ledger entries (`parsimony-3d`, `knowledge-layer`) and `plugin_status` to report `parsimony-3d` installed+enabled; assert the returned `plugins` list carries both, with `parsimony-3d` `installed=True, enabled=True` and `knowledge-layer` both `False`, and that ledger fields (description, pip, requires) pass through. Add `test_plugins_catalog_offline_fallback`: `load_plugins` raising is caught and yields `({"plugins": []}, 200)` (never a 500).
- [ ] **Step 2: Run it to confirm it fails** — `pytest tests/test_plugins_catalog_views.py -x`; Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `plugins_catalog(ws_root)` in `lib/plugins_catalog_views.py` per the interface; wrap the ledger read in try/except → `[]`.
- [ ] **Step 4: Register the route** in `api/app.py`: `R('get', '/api/plugins-catalog', (_plugins_catalog_views, 'plugins_catalog'), 'plugins_catalog', response_model=dict, summary='Plugin ledger with per-workspace enabled/installed state', tags=['Registry & catalog'])` (follow the exact thin-route pattern used by `/api/catalog`).
- [ ] **Step 5: Run tests** — `pytest tests/test_plugins_catalog_views.py -x`; then `pytest -k "plugins_catalog or openapi"` to confirm the route registers and the structural golden still builds. Expected: PASS.
- [ ] **Step 6: Commit** — `feat(catalog): /api/plugins-catalog — plugin ledger + per-workspace state`.

### Task 2: `POST /api/plugin-enable` + `/api/plugin-disable`

**Repo:** vivarium-workbench

**Files:**
- Create: `vivarium_workbench/lib/plugin_enable_views.py`
- Modify: `vivarium_workbench/api/app.py` (two POST routes + request models in the installs model block near `CatalogUninstallRequest`)
- Test: `tests/test_plugin_enable_views.py`

**Interfaces:**
- Consumes: `lib/install_views.import_install(ws_root, body) -> (dict, int)` for the
  pip install; `lib/workspace_yaml.{load_workspace,save_workspace}`; the ledger via
  the same module-level `load_plugins`; `plugins.discovery.BUILTIN_PLUGIN_NAMES`.
- Produces:
  - `plugin_enable(ws_root: Path, body: dict) -> tuple[dict, int]` — `body={"name": <slug>}`.
    Resolve the slug in the ledger (404 if absent; 400 if it is a built-in name).
    Call `import_install` with the ledger entry's `pip` spec (bound at module level
    so tests monkeypatch it); on non-2xx, return that error + log, **no yaml edit**.
    On success, load `workspace.yaml`, append the slug to `plugins:` if not present
    (create the list if missing), save. Return `({"ok": True, "name", "installed": True, "restart_required": True, "log": ...}, 200)`.
  - `plugin_disable(ws_root: Path, body: dict) -> tuple[dict, int]` — remove the slug
    from `workspace.yaml plugins:` (400 on a built-in; ok-noop if not present). Do
    **not** pip-uninstall. Return `({"ok": True, "name", "restart_required": True}, 200)`.

- [ ] **Step 1: Write failing tests** — in `tests/test_plugin_enable_views.py`, monkeypatch `load_plugins` (ledger with `parsimony-3d` → `pip="viva-parsimony[workbench]"`) and `import_install` (stub returning `({"ok": True, "log": "installed"}, 200)`), pointed at a temp workspace with a minimal `workspace.yaml`:
  - `test_enable_installs_and_adds_slug`: enable `parsimony-3d` → 200, `restart_required True`, and `workspace.yaml` `plugins:` now contains `parsimony-3d`.
  - `test_enable_idempotent`: enabling twice leaves a single `parsimony-3d` entry.
  - `test_enable_unknown_slug_404` / `test_enable_builtin_400`: no yaml mutation.
  - `test_enable_install_failure_leaves_yaml_untouched`: `import_install` stub returns `({"error": "boom"}, 500)` → endpoint returns 500 + log, `plugins:` unchanged.
  - `test_disable_removes_slug` and `test_disable_not_enabled_noops`.
- [ ] **Step 2: Run to confirm failure** — `pytest tests/test_plugin_enable_views.py -x`; Expected: FAIL (module missing).
- [ ] **Step 3: Implement** both builders in `lib/plugin_enable_views.py` per the interface, helpers bound at module level.
- [ ] **Step 4: Register routes** in `api/app.py`: `R('post', '/api/plugin-enable', ...)` and `R('post', '/api/plugin-disable', ...)` with `PluginEnableRequest`/`PluginDisableRequest` (`{name: str}`) models, `Registry & catalog` tag, mirroring `/api/catalog-install`'s JSONResponse wrapping of the `(body, status)` return.
- [ ] **Step 5: Run tests** — `pytest tests/test_plugin_enable_views.py -x`, then `pytest -k "plugin_enable or csrf or traversal or openapi"` (CSRF guard + traversal sweep + schema still green). Expected: PASS.
- [ ] **Step 6: Commit** — `feat(catalog): one-click plugin enable/disable endpoints (restart-based)`.

### Task 3: Market Artifacts — `plugin` type, cards, enable/disable UI

**Repo:** vivarium-workbench

**Files:**
- Modify: `vivarium_workbench/templates/index.html.j2` (add the type chip at L1455–1459 block)
- Modify: `vivarium_workbench/static/walkthrough.js` (ledger fetch + render + actions)
- Test: `tests/js/test_plugins_market.js` (uses `tests/js/fake_dom.js`)

**Interfaces:**
- Consumes: `GET /api/plugins-catalog` (Task 1); `POST /api/plugin-enable|disable` (Task 2).

- [ ] **Step 1: Add the type chip** — a sixth `.market-type-chip` after `investigation`: `<button class="market-type-chip" data-type="plugin" onclick="_setMarketType('plugin')" title="Workbench plugins">Plugins</button>`. Extend the stored-type allowlist in `walkthrough.js` (L6420 and the L6419 comment) to include `'plugin'`.
- [ ] **Step 2: Write the failing JS test** — `tests/js/test_plugins_market.js` loads `fake_dom.js`, stubs `fetch('/api/plugins-catalog')` to return two plugins (one `enabled`, one `available`), calls the render function for `typeFilter='plugin'`, and asserts: two cards render; the enabled one shows an "enabled" badge + a **Disable** button; the available one shows **Enable**; each card shows description + `requires` + a repo link.
- [ ] **Step 3: Run it** — `node tests/js/test_plugins_market.js`; Expected: FAIL.
- [ ] **Step 4: Implement** in `walkthrough.js`: when the Artifacts type filter is `plugin`, fetch `/api/plugins-catalog` (cache per page load), render a plugin card per entry (display name, description, `adds`, `requires` chips, repo/docs links, state badge). Enable/Disable buttons POST to the endpoints, then show a non-dismissable-until-seen **"Enabled — restart the workbench to load it"** notice (reuse the existing toast/notice helper) and refresh the card state. A failed call surfaces the returned error.
- [ ] **Step 5: Run tests** — `node tests/js/test_plugins_market.js`; Expected: PASS.
- [ ] **Step 6: Commit** — `feat(catalog-ui): Plugins artifact type with one-click enable + restart notice`.

### Task 4: EXTENSIONS "+" deep-links to the plugin filter

**Repo:** vivarium-workbench

**Files:**
- Modify: `vivarium_workbench/templates/index.html.j2:1145` — the EXTENSIONS [+] link `<a class="viv-rail-ext-add" data-page="market" ...>+</a>` (already navigates to the market page via its `data-page` menu-link handler).
- Possibly modify: `vivarium_workbench/static/walkthrough.js` if `_setMarketType` needs to also force the facet to `all`.
- Test: `tests/js/test_extensions_plus.js`.

**Interfaces:**
- Consumes: `_setMarketType(...)` and the Market facet/type globals (`window._marketFacet`, `window._marketType`) from Task 3.

- [ ] **Step 1: Write the failing test** — assert that triggering the `.viv-rail-ext-add` click path sets `window._marketType='plugin'` and `window._marketFacet='all'`.
- [ ] **Step 2: Run it** — `node tests/js/test_extensions_plus.js`; Expected: FAIL.
- [ ] **Step 3: Implement** — add `onclick="_setMarketType('plugin')"` to the L1145 link (keeping its `data-page="market"` navigation), and ensure `_setMarketType` sets `_marketFacet='all'` so the Catalog opens on the Artifacts/plugins list. `_setMarketType` already persists to `localStorage 'viv.market-type'`.
- [ ] **Step 4: Run tests** — `node tests/js/test_extensions_plus.js`; Expected: PASS.
- [ ] **Step 5: Commit** — `feat(ui): EXTENSIONS + opens the Catalog's plugin list`.

### Task 5: Hub slim shell — browse-only Plugins section

**Repo:** vivaworkbench (own worktree/branch/PR)

**Files:**
- Modify: `app.js` (add a `loadData` fetch of `plugins.json` + a render function; wire a nav entry or Explore sub-group)
- Modify: `index.html` (nav entry + minimal CSS)
- Test: `tests/js/test_plugins.mjs`

**Interfaces:**
- Consumes: `https://vivarium-collective.github.io/viva-catalog/plugins.json` (same-origin not available; fetch cross-origin — gh-pages serves `Access-Control-Allow-Origin: *`). Tolerate failure like the `ecosystem.json` load (→ `plugins: null`, section hidden/empty).

- [ ] **Step 1: Write failing node tests** — `tests/js/test_plugins.mjs`: a `renderPlugins(host, plugins)` pure function renders one card per plugin (name, description, adds, repo link) and an empty/hidden state for `null`; and `loadData` tolerates a rejected `plugins.json` fetch (`plugins === null`, other data intact). Mirror `test_router.mjs`/`test_explore.mjs` style.
- [ ] **Step 2: Run** — `node tests/js/test_plugins.mjs`; Expected: FAIL.
- [ ] **Step 3: Implement** — add the `plugins.json` fetch to `loadData` (reject-tolerant), export `renderPlugins`, and surface it (Explore sub-group "Plugins" or a small dedicated view — pick the sleekest fit). Browse-only; no enable action. Cache-bust note: if a new nav view is added, bump the existing `app.js?v=` per the hub's convention.
- [ ] **Step 4: Run tests** — `node tests/js/test_plugins.mjs` and the existing `tests/js/*.mjs`; Expected: PASS.
- [ ] **Step 5: Commit** — `feat(hub): browse-only Plugins section from the viva-catalog ledger`.

### Task 6: viva-docs — verify/align the plugins section

**Repo:** viva-docs (own worktree/branch/PR, only if a change is needed)

**Files:**
- Inspect: `docs/javascripts/catalog.js`, `docs/catalog.md`, `scripts/gen_plugins.py`.

- [ ] **Step 1:** Confirm the catalog page live-fetches `plugins.json` and renders the current 4 plugins (the prior program #39/#40). If `scripts/gen_plugins.py --check` exists, run it.
- [ ] **Step 2:** If it renders correctly and is visually consistent with the "plugins as catalog artifacts" framing, make **no change** and record "verified, no change" in the ledger. Only if it is broken/stale, align copy/markup minimally and commit `docs(catalog): align plugins section`.

### Task 7: viva-mgen — re-enable parsimony-3d

**Repo:** viva-mgen (own worktree/branch/PR)

**Files:**
- Modify: `workspace.yaml` (add a `plugins:` key — none exists today).

- [ ] **Step 1:** Add:
  ```yaml
  plugins:
    - parsimony-3d
  ```
  to `viva-mgen/workspace.yaml` (top-level key; preserve all other keys).
- [ ] **Step 2: Verify** the entry point resolves in viva-mgen's env: the workspace already depends on `viva-parsimony`; confirm `viva-parsimony[workbench]` is resolvable (its `workbench` extra = fastapi) so `load_plugins` discovers `parsimony-3d`. If the `[workbench]` extra is not in viva-mgen's deps, add it (pyproject / the publish install step) — Ruling territory: match how other hub repos pull the extra.
- [ ] **Step 3: Commit** — `feat(workspace): re-enable the parsimony-3d plugin`. (The per-study "3D Cells" viewer card is unchanged; plugin + card coexist by design.)
