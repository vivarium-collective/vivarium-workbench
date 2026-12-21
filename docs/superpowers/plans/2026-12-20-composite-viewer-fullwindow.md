# Composite viewer — full-window redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the composite "Process" viewer fill the window with a top menu bar (identity + Share/JSON/Wiring/Code + ▶Run) and a top tab strip (Graph · Outputs/Figures · Wiring · JSON), by promoting the loom's own layout and reducing the workbench card to a thin full-height mount.

**Architecture:** The composite viewer is the **loom** React/Vite app (`vivarium_workbench/loom/src/App.tsx`, compiled to `_dist`), embedded via `loom-embed.js` inside `composite-card.js`. Today the workbench embed runs the loom in `header=off` content-height mode and the card redraws a header + collapse-bar + delegates run/outputs to the loom stacked at the bottom. This plan adds a **full-viewer** loom layout (top bar + top tabs + swappable full-height body), makes it the workbench embed default, and trims the card chrome. Reused by: Registry panel, Study→Model tab, pop-out.

**Tech Stack:** React 18, Vite (`npm run build` = `tsc -b && vite build`), vitest + @testing-library/react (jsdom). Vanilla-JS workbench (`composite-card.js`, `loom-embed.js`).

**Spec:** `docs/superpowers/specs/2026-12-20-composite-viewer-fullwindow-design.md`

## Global Constraints
- Build the loom from `vivarium_workbench/loom/` with `npm run build`; commit the regenerated `_dist` bundle in the final task. Baseline build is clean (~5s) and reproduces the committed bundle.
- `node_modules` is gitignored; it is already present in this worktree (copied).
- No AI attribution on commits/PRs. Dedicated worktree (`feat/composite-viewer-fullwindow`, off `origin/main` 2c6363d4). Squash-merge.
- Keep behavior of the non-workbench embeds: `?static=1` (read-only), `?chrome=off`/`?embed=1` (chromeless), `?only=processes`. The new full-viewer mode is gated by its own param so existing embeds are untouched until Task 5 opts the workbench card in.
- Do NOT change graph internals: node rendering, `DockContainer`, `ProcessPanel`/`InspectorPanel`/`NodesPanel`, Layout/Detail/Views/Download menus, zoom, drill-in `openTabs`.

## Review Focus
- **Study→Model tab embed** still renders and runs (it mounts the loom with the same params as the Registry card). Test: a chromeless/`header=off` render still shows graph + run.
- **Pop-out window** (`_cardPopout`) opens the standalone loom and now shows the full-viewer layout. Test: full-viewer param present → top bar + tab strip render.
- **Static/read-only** (`?static=1`): Run disabled-but-mounted, Outputs tab reachable, no crash when no live server. Test: existing App.test static case adapted to the tab strip.
- **Tab with no data**: Outputs tab before any run shows an idle/empty state (not a blank); JSON/Wiring tabs before `state` resolves show a loading state, never throw.
- **Emit-set + transport**: scrubbing a completed run's trajectory still works with the run control in the top bar (transport folds into the top bar, not the removed bottom bar).

---

### Task 1: Loom — full-viewer layout scaffold (param-gated), Graph tab only

**Files:**
- Modify: `vivarium_workbench/loom/src/App.tsx` (render region ~2468–2941; param parsing ~206–230; `TabId` ~115, `tab` state ~205)
- Create: `vivarium_workbench/loom/src/panels/ViewTabs.tsx` (the top tab strip)
- Test: `vivarium_workbench/loom/src/__tests__/ViewTabs.test.tsx`, and additions to `src/__tests__/App.test.tsx`

**Interfaces:**
- Produces: a `fullViewer` boolean (from `?view=full`, default false) read in `App`; a new main-view tab union `MainTab = 'graph' | 'outputs' | 'wiring' | 'json'` with `const [mainTab, setMainTab] = useState<MainTab>('graph')`; `<ViewTabs active tabs onSelect />` where `tabs: Array<{id: MainTab; label: string; badge?: string}>`.
- Consumes: nothing from later tasks.

- [ ] **Step 1: Write failing test** `ViewTabs renders tabs and fires onSelect` in `ViewTabs.test.tsx` — render `<ViewTabs active='graph' tabs={[{id:'graph',label:'Graph'},{id:'outputs',label:'Outputs'}]} onSelect={fn} />`; assert both labels present, the active one has `aria-selected`/active class, clicking "Outputs" calls `onSelect('outputs')`.
- [ ] **Step 2: Run it, verify it fails** (`npm test -- ViewTabs`) — FAIL (module missing).
- [ ] **Step 3: Implement `ViewTabs`** — a flush tab strip (match the merged dock menu-bar aesthetic: full-bleed, bottom-border, no bubble), `role="tab"` buttons, active styling.
- [ ] **Step 4: Run it, PASS.**
- [ ] **Step 5: Write failing App test** `full-viewer renders top tab strip with Graph active` — `?view=full`, render, `postCompositeLoad`, assert ViewTabs tablist present with Graph active and the graph surface mounted.
- [ ] **Step 6: Verify it fails.**
- [ ] **Step 7: Implement the scaffold in App** — when `fullViewer`: wrap in a flex column at 100% height: (a) placeholder top-bar slot (Task 2 fills it), (b) `<ViewTabs>`, (c) a full-height body that renders the existing graph surface (DockContainer+ReactFlow) when `mainTab==='graph'`. Keep the current stacked layout unchanged when `!fullViewer`. Do NOT yet move run/outputs. Keep `openTabs` drill row inside the graph body.
- [ ] **Step 8: Run App test + full suite** (`npm test`) — PASS, no regressions.
- [ ] **Step 9: Commit** (`feat(loom): full-viewer layout scaffold with top tab strip (graph tab)`).

### Task 2: Loom — top bar (identity + actions + ▶Run) in full-viewer

**Files:**
- Modify: `vivarium_workbench/loom/src/panels/CompositeInfo.tsx` (extend to a full top bar), `src/App.tsx` (mount it in the full-viewer top slot; relocate the run trigger + transport here)
- Reference: `src/panels/ExploreRunBar.tsx` (run trigger to surface), `_compositeContractBtn`/`_compositeJsonBtn`/`_compositeCodeBtn` in `static/composite-card.js` (button semantics being replaced)
- Test: `src/__tests__/App.test.tsx` additions

**Interfaces:**
- Consumes: `fullViewer`, `mainTab/setMainTab` (Task 1).
- Produces: a top bar containing name · module address · counts · description toggle · run-command chip · buttons **🔗 Share** (onShare) · **{ } JSON** (setMainTab('json')) · **§ Wiring** (setMainTab('wiring')) · **</> Code** (onOpenCode) · **▶ Run** (run trigger). Run + transport live here in full-viewer.

- [ ] **Step 1: Failing test** `full-viewer top bar shows name, address, and a Run button` — `?view=full`, load a composite with id/name/params, assert name + id text + `role=button name=/Run/` in the top bar region.
- [ ] **Step 2: Verify fail.**
- [ ] **Step 3: Implement** — extend `CompositeInfo` with the address, counts, run-command chip, and an actions slot; in App (full-viewer only) render it in the top slot and pass Share/JSON/Wiring/Code/Run handlers. Wire ▶Run to the existing run logic (lift `ExploreRunBar`'s run action, or render a compact run control in the bar); JSON/Wiring buttons call `setMainTab`.
- [ ] **Step 4: Run test, PASS.**
- [ ] **Step 5: Failing test** `clicking JSON/Wiring in the top bar switches mainTab` — click each, assert the corresponding body placeholder shows (bodies land in Tasks 3–4; assert `mainTab` effect via a data-testid on the body container).
- [ ] **Step 6: Verify fail, implement wiring, PASS.**
- [ ] **Step 7: Full suite PASS. Commit** (`feat(loom): full-viewer top bar with Run + Share/JSON/Wiring/Code`).

### Task 3: Loom — Outputs/Figures tab body

**Files:**
- Modify: `src/App.tsx` (render `OutputsPanel` as the `outputs` tab body in full-viewer; keep the bottom dock for non-full-viewer)
- Reference: `src/panels/OutputsPanel.tsx` (props unchanged)
- Test: `src/__tests__/App.test.tsx`

**Interfaces:**
- Consumes: `mainTab` (Task 1), `trajectory`/`vizHtml`/`activeRunId`/`downloadable`/`runStatus`/`declaredViz` state (already in App).
- Produces: Outputs tab body + an `outputs` tab entry (with a "run ready" badge when a trajectory/viz exists).

- [ ] **Step 1: Failing test** `full-viewer Outputs tab shows Results + Visualizations` — `?view=full&static=1`, load, click Outputs tab, assert Results + Visualizations present (as the current static test asserts, but reached via the tab).
- [ ] **Step 2: Verify fail.**
- [ ] **Step 3: Implement** — when `fullViewer && mainTab==='outputs'`, render `<OutputsPanel .../>` full-height in the body (reuse the exact props from the current bottom dock at App.tsx ~2905). Add the `outputs` tab to the `tabs` array with a badge when `trajectory!==null || vizHtml!==null`. In full-viewer, do NOT render the bottom outputs dock / graph grip / outputs bottombar.
- [ ] **Step 4: Run test, PASS.**
- [ ] **Step 5: Full suite PASS. Commit** (`feat(loom): Outputs/Figures as a top tab in full-viewer`).

### Task 4: Loom — Wiring (audit) + JSON tab bodies

**Files:**
- Create: `src/panels/WiringAuditPanel.tsx` (fetches `/api/composite-contract-audit`), `src/panels/JsonSpecPanel.tsx` (renders resolved composite JSON)
- Modify: `src/App.tsx` (render them as `wiring`/`json` bodies; reuse `downloadCompositeJson`'s data source ~568 for JSON)
- Reference: `_compositeContractPanelBody` in `static/composite-card.js` for the audit shape
- Test: `src/__tests__/WiringAuditPanel.test.tsx`, `src/__tests__/JsonSpecPanel.test.tsx`

**Interfaces:**
- Consumes: `compositeId`, resolved `state`/spec (App), `mainTab`.
- Produces: `<WiringAuditPanel compositeId />` (loading → findings/empty), `<JsonSpecPanel value />` (JSON tree), rendered as the `wiring`/`json` tab bodies.

- [ ] **Step 1: Failing test** `JsonSpecPanel renders keys of the composite spec` — pass a small object, assert top-level keys shown.
- [ ] **Step 2: Verify fail, implement, PASS** (a simple JSON viewer; reuse any existing tree util or a minimal `<pre>`).
- [ ] **Step 3: Failing test** `WiringAuditPanel shows loading then findings` — stub fetch to return `{status, findings:[...]}`; assert loading then a finding row; empty findings → "type-consistent" message.
- [ ] **Step 4: Verify fail, implement, PASS** (fetch on mount keyed by compositeId; lazy — only when the tab is active).
- [ ] **Step 5: Wire both into App** full-viewer bodies for `mainTab==='wiring'|'json'`; App test asserts switching to each renders the panel.
- [ ] **Step 6: Full suite PASS. Commit** (`feat(loom): Wiring-audit and JSON as top tabs in full-viewer`).

### Task 5: Workbench — mount the loom full-viewer; trim the card chrome

**Files:**
- Modify: `vivarium_workbench/static/loom-embed.js` (add `&view=full` for the Registry/Study full-surface embed; full-height iframe), `vivarium_workbench/static/composite-card.js` (`_renderCompositeCardFull` ~1158: drop the duplicate header, the `pcard-graph-bar` collapse control, the pcard summary/desc/run-cmd that the loom now owns; keep the registry-entry wrapper + "Back to full registry"; decide on maximize/pop-out — drop per-card maximize, keep pop-out)
- Modify: `vivarium_workbench/static/style.css` / relevant CSS for the full-height iframe fill
- Test: `tests/test_composite_viewer_fullwindow.py` (server/HTML assertions) + manual in-browser QA

**Interfaces:**
- Consumes: the loom full-viewer (Tasks 1–4) via `?view=full`.

- [ ] **Step 1: Failing test** (Python, inproc_client or HTML scan) that the composite full card no longer emits the duplicate header/collapse-bar markup and that the loom iframe is requested with `view=full`. Pick assertions on the rendered registry HTML / `loom-embed.js` output.
- [ ] **Step 2: Verify fail.**
- [ ] **Step 3: Implement** — `loom-embed.js`: for the full-surface embed append `&view=full`, make the iframe fill its host (100% height), drop the content-height auto-grow for this mode. `composite-card.js`: reduce `_renderCompositeCardFull` to a thin full-height mount (registry wrapper + back link + iframe), removing the header/summary/collapse markup the loom now owns.
- [ ] **Step 4: Run test, PASS.**
- [ ] **Step 5: Rebuild loom** (`cd vivarium_workbench/loom && npm run build`) and **stage the regenerated `_dist`**.
- [ ] **Step 6: Manual QA** — serve against multiscale-BATS (`:8791` pattern), open a composite in the Registry panel, verify: fills window, top bar with Run, tabs Graph/Outputs/Wiring/JSON switch, graph + Process/Inspector/Nodes docks unchanged, a run populates Outputs tab; check Study→Model tab + pop-out.
- [ ] **Step 7: Commit** (`feat(workbench): mount composite viewer full-window; trim card chrome; rebuild loom`).

### Task 6: Cleanup + regression sweep

**Files:** touched files above; `tests/` (Python suite), loom `npm test`.

- [ ] **Step 1:** Remove now-dead code paths in `composite-card.js` (collapse/maximize helpers no longer referenced) and any loom bottom-dock code made dead *only* in full-viewer (keep non-full-viewer paths intact).
- [ ] **Step 2:** `npm test` (loom) green; `npm run build` clean.
- [ ] **Step 3:** Python: run the composite/registry/study-detail tests that touch the viewer (`pytest -k "composite or registry or study"` via the worktree venv / `uv run`); fix fallout.
- [ ] **Step 4:** Commit (`chore: remove dead card-viewer code; test sweep`).

## Notes for the executor
- Serve for manual QA from THIS worktree; the BATS workspace venv was repaired separately (has `viva-core`/`discovery_engine`), so its 7 composites resolve.
- `npm` commands run in `vivarium_workbench/loom/`. The Python editable install points at the canonical checkout — run Python tests with the worktree on `PYTHONPATH` or `uv run`, and confirm `import vivarium_workbench` resolves to this worktree.
- The loom `_dist` bundle is a committed build artifact: rebuild and stage it in Task 5 (and again in Task 6 if source changed after).
