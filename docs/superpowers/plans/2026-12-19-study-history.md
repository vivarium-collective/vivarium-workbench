# Study history (read-only version record + diffs) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each study a read-only "History" tab — a time-ordered record of the commits that touched its `study.yaml` + declared model, and its runs — with view-a-past-version and diffs.

**Architecture:** A new read-only `lib/study_history.py` reads the workspace git repo (`git log/show/diff` on the study's tracked paths) for authored-text history and `lib/simulations_index.list_simulations` for the run timeline, merges them, and serves them through three GET endpoints. A new study-detail "History" tab renders the timeline + a view/diff pane. `publish.py` bakes a per-study history JSON so view+diff of the study record work offline. No write path — never mutates the workspace.

**Tech Stack:** Python (FastAPI, subprocess git), vanilla JS (study-detail.js), Jinja (study-detail.html), pytest, `inproc_client` fixture.

**Spec:** `docs/superpowers/specs/2026-12-19-study-history-design.md`

## Global Constraints

- Read-only: no task may write to the workspace, its git, or `study.yaml`. Git is invoked only with `log`, `show`, `diff`, `rev-parse`, `cat-file`.
- All git calls go through one helper: `git -C <ws_root> …`, `capture_output=True, text=True`, `timeout` ≤ 10s. A non-git workspace or any git error degrades to an empty/`git_available: false` result — never raises to the caller/UI.
- Request values that become git refs or paths route through `lib/path_safety.py`; a `path` arg must resolve inside the workspace and a `ref` must match `^[0-9a-zA-Z._/-]{1,200}$`. `tests/test_traversal_sweep.py` must stay green.
- Resolve study paths through the workspace paths API (the same one Project B used: `WorkspacePaths.load(ws).study_dir(slug)`), never hardcode `studies/<slug>`; compute the repo-relative path from it.
- Run history comes from `lib/simulations_index.list_simulations` — do not open `runs.db` directly.
- New endpoints: route in `api/app.py`, logic in `lib/study_history.py`, pydantic response models in `lib/models.py` where practical (mirror existing study routes).
- Frontend is vanilla JS; the tab must work both standalone (`/studies/<slug>`) and embedded in the Study panel, and degrade in `__DASH_CONFIG__.mode === "snapshot"`.
- Run `uv run --frozen python -m pytest -q` for the suite; `node --check` every edited JS file; parse `index.html.j2`/`study-detail.html` with Jinja before claiming done.

## Review Focus

- **Non-git workspace** (e.g. a plain dir): `study_history` returns `git_available: false` with runs-only entries; the tab shows runs + a "no git history" note, no 500. → Task 1 + Task 4 tests.
- **Study never committed / no `study.yaml` in git** (freshly seeded): commit history empty, timeline = runs only. → Task 3 test.
- **Study with no declared composite** (e.g. a design-only study): model-path set is just `study.yaml`; no crash resolving composite files. → Task 1 test.
- **Traversal via `ref`/`path`** (`?path=../../etc/passwd`, `?ref=--output=x`): rejected before reaching git. → Task 4 test + traversal sweep.
- **Large history** (hundreds of commits): `study_commit_history` accepts a `limit` (default 200) so the endpoint never streams an unbounded log. → Task 1 test.

---

## Task 1: Commit timeline for a study's tracked paths

**Files:**
- Create: `vivarium_workbench/lib/study_history.py`
- Test: `tests/test_study_history.py`

**Interfaces:**
- Consumes: `WorkspacePaths` (study dir), `subprocess`.
- Produces:
  - `is_git_workspace(ws_root: Path) -> bool`
  - `study_tracked_paths(ws_root: Path, slug: str) -> list[str]` — repo-relative paths: the study's `study.yaml`, plus each declared `baseline[].composite`'s composite file/dir if resolvable (else just `study.yaml`).
  - `study_commit_history(ws_root: Path, slug: str, *, limit: int = 200) -> list[dict]` — each `{"sha", "short", "timestamp" (ISO), "subject", "touched": [rel_paths]}`, newest first; `[]` when not a git repo or nothing tracked.
  - `_git(ws_root, *args, timeout=10) -> tuple[int, str]` (module-private).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_study_history.py — build a real git workspace in tmp_path
def test_commit_history_lists_study_yaml_commits(tmp_git_ws):
    ws, slug = tmp_git_ws  # 2 commits touching studies/<slug>/study.yaml
    hist = study_commit_history(ws, slug)
    assert [h["subject"] for h in hist] == ["edit verdict", "seed study"]  # newest first
    assert all("studies/" in p for h in hist for p in h["touched"])

def test_history_empty_on_non_git_workspace(tmp_path):
    (tmp_path / "studies" / "s").mkdir(parents=True)
    assert study_commit_history(tmp_path, "s") == []
    assert is_git_workspace(tmp_path) is False

def test_tracked_paths_without_composite_is_just_study_yaml(tmp_git_ws_no_composite):
    ws, slug = tmp_git_ws_no_composite
    assert study_tracked_paths(ws, slug) == [f"studies/{slug}/study.yaml"]

def test_history_respects_limit(tmp_git_ws_many):  # 5 commits
    ws, slug = tmp_git_ws_many
    assert len(study_commit_history(ws, slug, limit=2)) == 2
```

- [ ] **Step 2: Run tests, verify they fail** (`ImportError`/`NameError`). Run: `uv run --frozen python -m pytest tests/test_study_history.py -q`
- [ ] **Step 3: Implement** the four functions. `study_commit_history` runs `git -C <ws> log --follow -n <limit> --date=iso-strict --format=%H%x1f%cI%x1f%s --name-only -z -- <paths…>` (or a robust `%x00`-delimited format), parses records, dedups touched paths. Guard every call with `is_git_workspace`; map git failure to `[]`. `study_tracked_paths` loads the study spec (reuse the study-spec loader the detail route uses) and resolves composite files best-effort.
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit** (`feat: study commit-history reader`).

## Task 2: View a past version + text diff

**Files:**
- Modify: `vivarium_workbench/lib/study_history.py`
- Test: `tests/test_study_history.py` (extend)

**Interfaces:**
- Consumes: Task 1's `_git`, `is_git_workspace`; `lib/path_safety`.
- Produces:
  - `study_version_at(ws_root, slug, ref: str, rel_path: str) -> str | None` — `git show <ref>:<rel_path>`; `None` if absent.
  - `study_text_diff(ws_root, slug, a: str, b: str | None, rel_path: str) -> str` — `git diff <a> [<b>] -- <rel_path>` (b `None` ⇒ working tree); `""` when no diff.
  - Both validate `ref` (regex) and `rel_path` (must be one of `study_tracked_paths`), raising `ValueError` on a bad arg (the route maps it to 400).

- [ ] **Step 1: Write the failing tests**

```python
def test_version_at_returns_old_study_yaml(tmp_git_ws):
    ws, slug = tmp_git_ws
    first = study_commit_history(ws, slug)[-1]["sha"]
    text = study_version_at(ws, slug, first, f"studies/{slug}/study.yaml")
    assert "verdict: pending" in text  # the original value

def test_text_diff_shows_the_change(tmp_git_ws):
    ws, slug = tmp_git_ws
    h = study_commit_history(ws, slug)
    d = study_text_diff(ws, slug, h[-1]["sha"], h[0]["sha"], f"studies/{slug}/study.yaml")
    assert "-verdict: pending" in d and "+verdict: supported" in d

def test_version_rejects_path_outside_tracked(tmp_git_ws):
    ws, slug = tmp_git_ws
    with pytest.raises(ValueError):
        study_version_at(ws, slug, "HEAD", "../../etc/passwd")
```

- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement** both functions with validation.
- [ ] **Step 4: Run, verify pass.**
- [ ] **Step 5: Commit** (`feat: study version-at + text diff`).

## Task 3: Merge runs into the timeline

**Files:**
- Modify: `vivarium_workbench/lib/study_history.py`
- Test: `tests/test_study_history.py` (extend)

**Interfaces:**
- Consumes: Task 1; `lib/simulations_index.list_simulations`.
- Produces:
  - `study_history(ws_root, slug) -> dict` = `{"git_available": bool, "entries": [...]}` where each entry is either `{"kind": "commit", …Task1 fields}` or `{"kind": "run", "run_id", "timestamp", "status", "label", "config"}`, sorted by timestamp descending. A run whose timestamp has no commit within the record carries `"orphan_run": true` (honesty flag).

- [ ] **Step 1: Write the failing test**

```python
def test_history_merges_runs_and_commits_time_desc(tmp_git_ws_with_run):
    ws, slug = tmp_git_ws_with_run
    h = study_history(ws, slug)
    assert h["git_available"] is True
    kinds = [e["kind"] for e in h["entries"]]
    assert "run" in kinds and "commit" in kinds
    ts = [e["timestamp"] for e in h["entries"]]
    assert ts == sorted(ts, reverse=True)

def test_runs_only_when_not_git(tmp_path_with_runsdb):
    h = study_history(ws, slug)
    assert h["git_available"] is False
    assert all(e["kind"] == "run" for e in h["entries"])
```

- [ ] **Step 2–4:** fail → implement (filter `list_simulations(ws)` by `study_slug == slug`, map to run entries, merge+sort) → pass.
- [ ] **Step 5: Commit** (`feat: merge runs into study history timeline`).

## Task 4: History / version / diff endpoints

**Files:**
- Modify: `vivarium_workbench/api/app.py`; `vivarium_workbench/lib/models.py` (response models)
- Test: `tests/test_study_history_endpoints.py`

**Interfaces:**
- Consumes: Task 1–3 functions; `get_workspace`, `path_safety`.
- Produces three GET routes:
  - `GET /api/study/{slug}/history` → `study_history(ws, slug)`
  - `GET /api/study/{slug}/version?ref=&path=` → `{"text": …}` (404/`None` → empty text + `found:false`)
  - `GET /api/study/{slug}/diff?a=&b=&path=` → `{"diff": …}` (`b` optional)

- [ ] **Step 1: Write failing tests** (use `inproc_client(workspace=tmp_git_ws)`):

```python
def test_history_route_returns_entries(client_on_git_ws): ...        # 200, entries non-empty
def test_version_route_returns_old_text(client_on_git_ws): ...       # text has original value
def test_diff_route_returns_unified_diff(client_on_git_ws): ...      # contains +/‑ lines
def test_history_route_on_non_git_ws_is_200_empty(client_plain_ws):  # git_available False, no 500
def test_version_route_rejects_traversal(client_on_git_ws):          # ?path=../.. → 400
```

- [ ] **Step 2: Run, verify fail** (routes 404).
- [ ] **Step 3: Implement** the three routes (mirror `study_detail_route` registration + `path_safety` on `slug`; validate `ref`/`path`; map `ValueError` → `JSONResponse(status_code=400)`).
- [ ] **Step 4: Run, verify pass**; also run `tests/test_traversal_sweep.py`.
- [ ] **Step 5: Commit** (`feat: study history/version/diff endpoints`).

## Task 5: History tab in the study detail

**Files:**
- Modify: `vivarium_workbench/templates/study-detail.html` (pillar + panel)
- Modify: `vivarium_workbench/static/study-detail.js` (render)
- Modify: `vivarium_workbench/static/data-source.js` (history URL: live vs snapshot)
- Test: `tests/test_study_history_tab.py` (served-HTML assertion) + `node --check`

**Interfaces:**
- Consumes: `GET /api/study/{slug}/history|version|diff` (live) or `api/study-history/<slug>.json` (snapshot).
- Produces: a `data-kind="history"` pillar + `#panel-history`; `window._loadStudyHistory(slug)`; `DataSource.loadStudyHistory(slug)`.

- [ ] **Step 1: Write the failing test**

```python
# served study page carries the History pillar + panel
def test_study_page_has_history_tab(inproc_client, git_ws):
    html = inproc_client(workspace=git_ws).get("/studies/alpha").text
    assert 'data-kind="history"' in html
    assert 'id="panel-history"' in html
```

- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement.** Add the pillar button + `<section data-kind="history" id="panel-history" hidden>` to `study-detail.html`. In `study-detail.js`, when the history tab activates, fetch the timeline and render: left = entries (icon by kind, newest first, relative time + subject/label); click a commit → fetch `version` + `diff` and show a read-only text + a minimal unified-diff renderer (added/removed line classes, no library); click a run → show its outcome/figures (reuse the results view) + a "compare to…" picker that diffs two runs via the existing run-compare. `data-source.js` appends nothing for live, resolves `api/study-history/<slug>.json` under snapshot.
- [ ] **Step 4: Verify** — test passes; `node --check study-detail.js data-source.js`; Jinja parses `study-detail.html`.
- [ ] **Step 5: Commit** (`feat: study History tab`).

## Task 6: Bake study history into the published bundle

**Files:**
- Modify: `vivarium_workbench/publish.py`
- Test: `tests/test_publish_history.py`

**Interfaces:**
- Consumes: `study_history`, `study_version_at`, `study_text_diff`.
- Produces: per study, `api/study-history/<slug>.json` = `{git_available, entries, versions: {sha: study_yaml_text}, diffs: {sha: unified_vs_prev}}` (study.yaml only at minimum; composite bodies only if under a size budget).

- [ ] **Step 1: Write the failing test**

```python
def test_published_bundle_has_study_history(tmp_git_ws, tmp_path):
    publish.build_bundle(tmp_git_ws, tmp_path / "bundle")
    data = json.loads((tmp_path / "bundle" / "api" / "study-history" / "alpha.json").read_text())
    assert data["entries"] and any(e["kind"] == "commit" for e in data["entries"])
    assert data["versions"]            # study.yaml text baked per commit
```

- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement** the bake in `build_bundle`'s per-study loop (guarded: skip gracefully when `git_available` is false). Keep payload bounded (study.yaml text + vs-prev diffs; composite bodies only under a size budget).
- [ ] **Step 4: Verify** — test passes; run the publish suite `tests/test_publish*.py` (note the pre-existing `test_golden_v2e_invest` timeout is unrelated).
- [ ] **Step 5: Commit** (`feat: bake study history into the published bundle`).
