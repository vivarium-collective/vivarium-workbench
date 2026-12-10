# Import-free read-only publish from a committed workspace snapshot

Status: draft for approval · Owner: Eran · Date: 2026-12-10

## Intent and why

The read-only workbench bundle (`vivarium-workbench-publish`) exists to **share a
workspace's results and let a reader explore its composites** as a static site
(gh-pages). For a heavy workspace — v2ecoli, sms-ecoli — publishing has become
unusable: every CI run of `publish-dashboard.yml` is killed at ~11–20 minutes.

Root cause (confirmed by a memory trace on an actual run, 2026-12-10): the publish
does the same work the *live* server does — it **imports the entire workspace
module tree** to discover and resolve composites (process-bigraph's
`discover_packages`/`discover_generators` fires every `@composite_generator` by
importing every module that might define one; then each composite is resolved via
`build_core`). For v2ecoli that drags in ParCa + wholecell + every analysis. On
the ~8 GB GitHub runner the resident set climbs past physical RAM and the job is
**OOM-killed** (surfaced as the generic "The operation was canceled"). The
slowness and the cancellation are one disease: *discovery means importing the
world, and a read-only snapshot should not have to.*

The fix is to make publishing **import-free**: a thin static build that reads
committed JSON and never imports the workspace package or spawns the env-worker.
The one unavoidably-heavy step (importing + resolving composites) moves **out of
CI** to where RAM and the on-disk caches (e.g. v2ecoli's ParCa cache) already
exist — the author's machine / the mini / the live workbench — and its output is
committed as a reviewable git artifact.

## The enabling fact

In a static bundle, "explore composites" **already** means viewing a *pre-resolved
snapshot*: the loom Explorer loads `api/composite-state/<id>.json` and the reader
runs no Python. And `publish.py` **already** honors a *committed* override —
`reports/composite-state/<id>.json`, `reports/composite-resolve/<id>.json`,
`reports/composite-viz/<id>.json`, `reports/composite-inner-state/*.json` — and
skips live resolution whenever one is present. The heavy path at publish time is
therefore avoidable in principle. It still runs today only because:

1. v2ecoli has not committed composite snapshots, so resolution falls back to live
   `build_core`; and
2. even **enumerating** composites (`build_registry`, `build_catalog`,
   `composites_data`, `build_audit`, `list_visualization_classes`) still calls the
   env-worker, which runs the discovery walk = imports the world — and these have
   **no committed-override path** today.

## Goals

- `vivarium-workbench-publish` for v2ecoli and sms-ecoli completes in CI on a
  standard runner, well under the timeout, without OOM.
- In snapshot mode the publish **never imports the workspace package and never
  spawns the env-worker** — this is an enforced invariant, not a best-effort.
- The published bundle is unchanged for the reader: results sharing and composite
  exploration look and behave exactly as they do today.
- The heavy snapshot step is explicit, repeatable, and **drift-checked**: CI fails
  if the committed snapshot no longer matches the committed composites.
- The mechanism is general — any heavy workspace adopts it the same way; it is not
  v2ecoli-specific plumbing.

## Non-goals

- Changing the bundle's format or the frontend/`data-source.js` contract. The
  snapshot feeds the *same* `api/*.json` files publish already writes.
- Making the *live* interactive server lighter (that is #3, below — a follow-on).
- Making composite *resolution itself* cheap (it is inherently heavy for a ParCa
  baseline). We move it, we do not shrink it.
- Re-running simulations at publish time (unchanged; runs remain committed
  artifacts under `studies/<slug>/runs.db`).

## Anti-goals (would make this a failure even if it "works")

- A publish that *silently* falls back to the live/import path when the snapshot is
  missing or stale, re-introducing the OOM. Snapshot mode must fail loudly, not
  degrade into the old behavior.
- A snapshot that can drift from the committed composites without CI noticing —
  that would ship a reader a stale or wrong composite structure.
- Pushing the heavy cost onto contributors' every commit. Regeneration is
  occasional (composites change rarely) and explicitly invoked.

## Constraints

- **process-bigraph / discovery-engine are PyPI-pinned** in the workbench
  (`process-bigraph>=1.11`, `viva-discovery-engine>=0.9.8,<0.10`). Any change there
  needs a release + pin bump — slow. #2 therefore lives **entirely in the
  workbench + the workspaces**, touching no pinned framework code. (#3 does touch
  the framework; that is its cost.)
- **Snapshot generation needs the full workspace environment** — the workspace's
  own `.venv` and any on-disk caches (v2ecoli's baseline composite needs the ParCa
  cache). It cannot run on a bare CI runner; it runs where that environment exists.
- **The workbench is the server/tooling; data lives in the workspace.** The
  snapshot artifacts are workspace data, committed in the *workspace* repo under
  `reports/`, never in the workbench repo.
- **AI-free dashboard / publish** remains (no model calls in the publish path).
- Worktree discipline per `~/AGENTS.md`; squash-merge; no auto-merge; no AI
  attribution.

## Approaches considered

**1. Just commit composite-state snapshots for v2ecoli (smallest).** Generate
`reports/composite-state/*.json` once locally and commit; publish skips live
resolution. *Rejected as the spine:* it fixes resolution but not enumeration —
`build_registry`/`build_catalog`/`composites_data` still import the world in CI, so
it is lighter but not light, and it is manual and goes stale. It is effectively a
*subset* of #2 and becomes the first increment of it.

**2. Import-free publish from a committed workspace snapshot (chosen).** Extend the
existing committed-override pattern from the per-composite builders to the
*enumeration* builders, add a command that regenerates the whole snapshot where
the environment is cheap, and add a publish mode that reads only committed JSON and
structurally forbids the env-worker. Fully solves goals; lives only in
workbench + workspaces; the snapshot is a reviewable artifact. **Picked** because
it is the direct hit on "lightweight publish" and carries no framework-release
dependency.

**3. Lazy/declarative discovery in process-bigraph (deepest, deferred).** Register
generators via a generated index / entry-points so enumeration reads metadata
without importing, and restructure v2ecoli so generator modules lazy-import
ParCa/wholecell only when a composite is built. *Deferred to a follow-on:* it wins
ecosystem-wide (live serve, local dev, tests), but it is the biggest/riskiest
change, spans pinned framework repos, and still does not make *resolution* cheap —
so publish would still want #2's snapshots on top. **Decision: do #2 first, then
#3**, with #3 feeding the same snapshot step (lazy discovery makes snapshot
*generation* cheaper too). A thin forward section is included below; #3 gets its
own design doc when we start it.

## The design (#2)

### The snapshot artifact

A workspace snapshot is a set of committed JSON files under the workspace's
`reports/` directory — the outputs that publish's env-worker-backed builders would
otherwise compute live. Four per-composite families already exist and are honored
by publish today:

- `reports/composite-state/<id>.json` — resolved state for the loom Explorer
- `reports/composite-resolve/<id>.json` — the Model-tab card payload
- `reports/composite-viz/<id>.json` — baked run-visualization HTML
- `reports/composite-inner-state/<key>.json` — pre-built inner-composite states

This design adds the **enumeration layer** as committed files (names are a builder
call; listed here as the proposal):

- `reports/snapshot/registry.json` — `build_registry(ws_root)` output
- `reports/snapshot/catalog.json` + `catalog-full.json` — `build_catalog` (normal +
  `full=True`)
- `reports/snapshot/composites.json` — `composites_data(ws_root)` (the list that
  drives every per-composite loop)
- `reports/snapshot/audit.json` — `build_audit(ws_root)` (if it imports; see
  builder task B4)
- `reports/snapshot/visualization-classes.json` — `list_visualization_classes`
- `reports/snapshot/data-sources.json` — `enumerate_data_sources(ws_root)` output
  (also env-worker-backed; added after the builder check).
- `reports/snapshot/manifest.json` — the **drift manifest**: a content hash over
  the snapshot's inputs. The inputs are chosen to be **computable on a bare runner
  without importing the workspace** — the composite spec files under `composites/`,
  the workspace git tree hash/commit, and the snapshot tool version — and
  explicitly **not** the set/versions of installed simulator distributions (those
  aren't bare-computable, and a composite-spec change is the real drift signal). So
  `snapshot --check` runs on the *same* bare CI runner as `publish --from-snapshot`;
  they share a runner.

### Regeneration — `vivarium-workbench snapshot`

A new CLI verb (name is my call; `snapshot` proposed) that runs the exact
env-worker-backed builders above **once**, in the workspace's own environment, and
writes the enumeration layer plus the **resolve-based** per-composite families
(`composite-state`, `composite-resolve`, `composite-inner-state`) into `reports/`.
It is the one place the heavy import/resolve happens.

**`snapshot` is resolve-only — it runs no simulations (my call, builder check Q3).**
`composite-viz/<id>.json` is baked from an actual composite *run* (not a resolve),
so it stays produced by the workspace's existing bake flow and committed as it is
today; `snapshot` neither absorbs nor replaces that. This keeps the non-goal "no
re-running simulations" clean and keeps `snapshot` = enumerate + resolve.
It is run by a human / the mini / a fat self-hosted job — wherever the workspace
`.venv` and caches live — and the result is committed. `snapshot --check`
recomputes the drift manifest and exits non-zero if the committed snapshot is stale
(same ergonomics as `gen-readme --check`), for the workspace's CI.

My call on *where it runs*: **explicit, run locally/on the mini and committed**,
because the ParCa-cache constraint forces it there anyway and an explicit committed
artifact is reviewable and drift-checkable. A secondary, additive path — the live
workbench writing these files as a side effect of resolving a composite for the
Explorer, so normal authoring keeps the snapshot warm — is attractive but
**deferred** to keep the first cut deterministic; noted as a future enhancement.

### Consumption — `publish --from-snapshot`

Publish gains a snapshot mode (a `--from-snapshot` flag; also auto-detected when
`reports/snapshot/manifest.json` is present). In this mode:

- Each enumeration touchpoint and the per-composite resolution reads the committed
  JSON instead of calling its live builder. (Lines in `publish.py` today:
  `build_registry` 1621, `build_catalog` 1285/1319, `composites_data` 1353,
  `build_audit` 1344, `list_visualization_classes` 1614, `resolve_composite`/
  `attach_process_docs` 1381/1393, `resolve_composite_for_request` 1437.)
- **Three more world-importing touchpoints the builder check found** (so the list
  is not the "six" an earlier draft implied):
  1. `enumerate_data_sources` (env-worker-backed) → reads committed
     `reports/snapshot/data-sources.json`.
  2. the per-run simulations-registration annotation (`known_composite_ids` →
     `discover_all_composites` → the worker, publish.py ~1570) → fed from the
     committed `composites.json` id list, no worker.
  3. `build_catalog`'s venv-subprocess import probe → neutralized for free, because
     in snapshot mode `build_catalog`'s *output* is read from the committed
     `catalog.json`/`catalog-full.json`, so the subprocess never spawns.
- Each touchpoint's reader **replaces** the live builder call outright — the live
  call does not execute and then get caught — so a committed file is read instead
  of a builder running. (builder check Q1)
- The env-worker pool is additionally **disabled** for the process as a
  belt-and-suspenders: any attempt to spawn it raises. Crucially, publish's
  per-builder error handling already swallows `Exception` into an empty payload
  (`build_registry` → `{"processes":[],...}`, `composites_data` →
  `{"composites":[]}`, etc.), so a catchable exception here would produce a
  *successful-but-blank* bundle — exactly the anti-goal. The seam therefore raises
  a dedicated **non-`Exception`** error (a `BaseException`/`SystemExit`-derived
  `SnapshotModeViolation`) that those `except Exception` wrappers cannot catch, so
  a missed touchpoint aborts the publish loudly instead of blanking a section.
  (builder check Q1; the exact class/placement is B5, but it must be
  swallow-proof.)
- Snapshot mode is **strict**: a missing or stale snapshot refuses the publish with
  a clear message (anti-goal: no silent fallback). `--from-snapshot` and the old
  live mode stay selectable; CI for heavy workspaces uses snapshot mode.

### What the workspaces do

- **v2ecoli, sms-ecoli:** run `vivarium-workbench snapshot`, commit `reports/`;
  change `publish-dashboard.yml` to `publish --from-snapshot`; add `snapshot --check`
  to the workspace's own CI so a composite change without a snapshot refresh fails.
- **viva-template:** the publish scaffolder learns to scaffold the snapshot step
  (so new workspaces get it for free). Tracked as a follow-up task, not a blocker
  for v2ecoli/sms-ecoli.

### Report / chart rendering

Study-report and chart rendering (`single_study_report`, `study_charts`,
per-study HTML shells) read `runs.db` + `study.yaml` + committed figures and are
comparatively light. Builder task B6 verifies they do **not** transitively import
the heavy workspace package under snapshot mode (v2ecoli's package `__init__`
import weight is the thing to check); if any path does, it is routed to a committed
artifact or the import is made lazy. The target invariant is literal: snapshot-mode
publish imports no workspace code.

## Open decisions for the owner

Two forks the builder check surfaced that change what gets built and are the
owner's to settle (recorded here for when they're answered):

- **O1 — completeness contract.** When a composite has no committed resolved state
  in snapshot mode, does the publish (a) **degrade gracefully** to `has_wiring=False`
  — the composite is listed but not explorable, exactly as heavy composites behave
  today, with only the *enumeration* layer strict; or (b) **fail** the publish, so
  every composite must be explorable in the bundle (a hard quality bar)? This
  defines how much `snapshot` must resolve and the pass/fail logic of
  `--from-snapshot`. *Proposed default: (a)* — it matches today's reader experience
  and the "bundle unchanged for the reader" goal; (b) is available if a complete,
  fully-explorable bundle is a hard requirement. [ANSWER: ____]

- **O2 — sms-ecoli snapshot feasibility.** v2ecoli resolves with a local venv + the
  on-disk ParCa cache, so its snapshot can be generated off-CI and committed. Does
  sms-ecoli's composite resolution similarly work off a local venv + cache, or does
  it require the hosted SMS/compose-api backend (AWS/GovCloud)? If the latter, there
  is no deterministic laptop/mini place to generate its snapshot and sms-ecoli needs
  a different B8 plan (e.g. generate against the live backend, or a backend-stub
  resolve). [ANSWER: ____]

## Forward note on #3 (follow-on, separate design)

After #2 ships, lazy/declarative discovery in process-bigraph removes the
import-the-world cost from *enumeration everywhere* — live serve, local dev, tests
— and makes snapshot *generation* itself cheaper. It does not replace #2 (resolution
stays heavy), so the snapshot pipeline remains. #3 will get its own design doc; it
is out of scope here beyond this pointer.

## What's left to the builder

- **B1** Finalize the enumeration-snapshot file set + names and the exact shape
  each publish touchpoint expects (match the live builder's return verbatim so the
  `api/*.json` outputs are byte-identical).
- **B2** Implement `vivarium-workbench snapshot` (+ `--check`) and the drift
  manifest (choose the hash inputs so it catches a composite change but is stable
  across irrelevant churn).
- **B3** Implement `publish --from-snapshot` reading each committed file; keep the
  live mode intact.
- **B4** Determine whether `build_audit` imports the world; if not, it may stay
  live.
- **B5** Choose + implement the env-worker-disabled enforcement seam.
- **B6** Verify report/chart/viz rendering imports no heavy workspace code in
  snapshot mode; fix any path that does.
- **B7** Tests: an inproc test that snapshot-mode publish of a fixture workspace
  spawns no env-worker and imports no workspace package; a drift `--check` test.
- **B8** Wire v2ecoli + sms-ecoli (generate/commit snapshot, switch the workflow,
  add `--check` to their CI). viva-template scaffolding as a follow-up.
