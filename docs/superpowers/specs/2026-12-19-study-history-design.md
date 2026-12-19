# Study history — a read-only version record with diffs (Project A)

**Date:** 2026-12-19
**Scope:** vivarium-workbench · Project A of two (B = study archive via membership visibility, shipped on `feat/study-archive-membership`).
**Context:** Realizes the user's standing vision — *"a reproducible simulation record, using version control… as a model improves we have a record… go back to previous commits"* — and the **reference-execution** reservation Project B laid down. Companion to the 18 Dec design.

## Intent & why

As a study and its model improve, each change should leave a record you can scrub
backward through — how the **study** (hypothesis, config, findings, verdict), its
**model** (the composite it runs), and its **results** looked at earlier points,
with **diffs** between them. Like a commit log for one study. Read-only: you look
back and compare, you do not revert.

The workspace is already a git repository the workbench commits authored edits to,
so the record of the study's and model's *text* already exists; this project
**surfaces** it. Results are not reliably git-committed (they live in `runs.db` as
append-only rows), so results history is read from there. The feature is therefore
a **read + render** layer over two existing stores, not a new versioning system.

## Goals

- A **History** view in the study detail: one time-ordered timeline merging
  - **commits** that touched this study's authored files (`study.yaml`), and the
    files of the **composite(s)** it declares (the model), and
  - **runs** recorded for this study in `runs.db` (the results/figures).
- Click any timeline entry to **view that past state read-only**:
  - a commit → the `study.yaml` / composite file as it was at that commit;
  - a run → that run's recorded outcome + figures.
- **Diffs**:
  - between two commits (or a commit and the working tree) → a unified text diff
    of `study.yaml` and/or the composite file;
  - between two runs → the existing run-to-run comparison (params + graded-test
    margin deltas), generalized to any two runs rather than only latest-vs-previous.
- Degrade gracefully where a source is absent (no git repo; no runs; published
  read-only snapshot).

## Non-goals / anti-goals

- **No restore / revert / checkout.** Read-only. Never writes to the workspace git
  or `study.yaml`. (Anti-goal: mutating the live branch or racing concurrent edits.)
- Not a general repo history browser — scoped to **one study's** files + runs.
- Not a new storage format or an app-level execution log that duplicates git — the
  record is git (text) + `runs.db` (results), read as they already are.
- Not binary-diffing `runs.db` — results are compared structurally (params,
  outcomes, graded margins), not as bytes.
- Not cross-study or cross-investigation history.

## Constraints

- Study files resolve through `WorkspacePaths` (`study_dir(slug)` → `studies/<slug>/`,
  canonical nested layout); never hardcode paths.
- Git access is read-only `git -C <ws_root> log|show|diff` via subprocess, run
  against the workspace root. Must tolerate: not-a-git-repo, a path never committed,
  and a detached/odd HEAD — each degrades, never raises to the user.
- Results come from `runs.db` via the existing `lib/simulations_index` /
  run-registry helpers — do not open the SQLite file directly in new code.
- New read endpoints follow the repo pattern: route in `api/app.py` (GET, no CSRF
  concern), logic in a new `lib/` module, pydantic response where practical.
- Must degrade in the published static bundle (no live backend, no git): the
  History tab shows what the bundle baked (the run timeline + any baked commit
  list/diffs) or a clear "full history is available in the live workbench" note —
  decided below.
- Frontend is vanilla JS; the study detail renders from `templates/study-detail.html`
  + `static/study-detail.js` (tabs via `_setStudyTab` / `_resolveStudyTab`).
- The study page is shown standalone AND embedded in the Study panel; the tab must
  work in both.

## Approaches

- **Picked — hybrid (git for text, `runs.db` for results).** Timeline = merge of
  `git log` entries for the study's declared paths and the study's runs. Past text
  versions via `git show <sha>:<path>`; text diffs via `git diff`; result views +
  comparisons via the run-registry. This is the only approach that covers all three
  chosen scopes (study.yaml, model, results) with real provenance and free text
  diffs, and it adds **no write path** (read-only).
- *Rejected — pure git.* Can't show results history/diffs: runs aren't reliably
  committed, and `runs.db` is git-ignored. Half the requested scope missing.
- *Rejected — app-level append-only execution log.* Reinvents versioning for text
  that git already records with better provenance, and adds a write path (more
  failure surface) for no gain over reading git. (The reserved `reference_execution`
  field stays available for a *future* "compare against this pinned execution"
  selector, but it is not needed for this read-only history.)

## Decided (the hows)

- **New lib module `lib/study_history.py`** (read-only), roughly:
  - `study_history(ws_root, slug) -> {entries: [...], git_available: bool}` — the
    merged, time-descending timeline. Each entry is `{kind: "commit"|"run", id,
    timestamp, summary, touched: [...paths] | run_meta}`. Commits come from
    `git log --follow` over `study.yaml` + declared composite files; runs from the
    run-registry for the slug.
  - `study_version_at(ws_root, slug, ref, path) -> text` — `git show ref:path`
    for `study.yaml` or a composite file (path validated through `path_safety`).
  - `study_text_diff(ws_root, slug, a, b, path) -> unified_diff` — `git diff a b -- path`
    (b optional ⇒ working tree). Returned as structured hunks or raw unified text.
  - Result view + run-vs-run comparison reuse existing results/compare helpers;
    this module only *locates* the two runs to compare.
- **Three GET endpoints** in `api/app.py`:
  - `GET /api/study/{slug}/history`
  - `GET /api/study/{slug}/version?ref=<sha>&path=<rel>`
  - `GET /api/study/{slug}/diff?a=<sha>&b=<sha|worktree>&path=<rel>`
  Each routes request values through `path_safety`; `slug`/`ref`/`path` are
  validated; a non-repo or missing ref returns a clean empty/`git_available:false`,
  not a 500.
- **Frontend: a new top-level "History" tab** in the study detail (added to
  `study-detail.html` tab strip + `study-detail.js` `_resolveStudyTab`/`_setStudyTab`).
  Left: the timeline (commits + runs, iconed by kind, newest first). Selecting an
  entry populates the right pane:
  - commit → rendered past `study.yaml`/composite (read-only) + a **diff vs the
    previous commit** (toggle: vs current working tree);
  - run → the run's outcome/figures + a **compare picker** to diff against another
    run (params + graded-test deltas).
  A lightweight unified-diff renderer (added/removed line styling) is sufficient;
  no external diff library.
- **Snapshot / published bundle:** `publish.py` bakes a **history JSON** per study
  — the commit list (sha, timestamp, message, touched paths) and the run timeline,
  plus the `study.yaml` text at each commit so offline *view* + *diff* of the study
  record work from baked data. Composite-file baking and run-vs-run compare follow
  if cheap; otherwise the snapshot shows the study/commit history and notes that
  deeper compare is live-only. (Decision: bake the study.yaml history at minimum so
  the headline "go back + diff" works offline; richer baking is a plan-time size
  call.)
- **Commit coverage caveat is surfaced, not hidden:** because not every authoring
  action commits, the timeline notes when runs exist with no corresponding commit,
  so the record reads honestly rather than implying a commit per change.

## What's left to the builder

- Exact function signatures, pydantic models, and the `git log`/`show`/`diff`
  invocations and their parsing (porcelain/`-z` formats), pinned in the plan.
- Which composite files count as "the model" for a study (the declared
  `baseline[].composite` → its files via the registry/paths), and `--follow` across
  renames.
- The diff renderer's exact markup/CSS and the run-compare reuse point.
- The precise snapshot bake payload shape and where `publish.py` emits it, with a
  size check before baking composite/run bodies.
- Tab placement details (icon, order) and embedded-vs-standalone behavior.
