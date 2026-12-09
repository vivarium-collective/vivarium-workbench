# Local "Publish this branch" — Implementation Plan (Phase 1c)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline). Steps use checkbox (`- [ ]`) syntax.

**Goal:** From the local workbench's Branch page, publish the current git branch's read-only bundle to the repo's `gh-pages` under `workbench/branch/<name>/` and hand back its `vivaworkbench.org/app/?data=…` URL — so any branch is viewable on the hub on demand, without CI.

**Architecture:** A new `lib/branch_publish.py` does the work: resolve branch + repo slug (`provenance_manifest.git_branch`, `gen_readme.repo_slug`/`pages_base`), guard (git repo, clean tree, authed GitHub session, not detached), build the bundle (`publish.build_bundle`) at base-path `/<repo>/workbench/branch/<name>`, push it to `gh-pages:workbench/branch/<name>/` with the session token (`github_auth.basic_auth_header`, never clobbering `workbench/` or other branches), and return the hub URL. A CSRF-guarded `POST /api/source/publish-branch` wraps it (local only). A button on `#page-github` (`branch-source.js`) triggers it when the backend is local + authed.

**Tech Stack:** Python (FastAPI route + lib), pytest (`inproc_client`), vanilla JS.

**Spec:** docs/superpowers/specs/2026-12-08-branch-tab-and-hub-publish-design.md

## Global Constraints

- No AI attribution in commits/PRs.
- The push is scoped to `workbench/branch/<name>/` only — it must never touch `workbench/` (main's page), the `/dashboard` redirect, or another branch's dir.
- Branch name is sanitized for a path (`lib/path_safety.plain_name`-style, or slashes→`-`) so `feat/x` → a safe dir; the hub URL uses the sanitized path.
- The push authenticates via `github_auth` (token on no command line / in no URL — use `basic_auth_header` as a `-c http.…extraHeader` or `git_https_env`). No token in logs.
- Fail loudly (4xx + message), never half-publish: dirty tree, no git, detached HEAD, no authed session → clear error the UI shows.
- Snapshot/published mode has no backend → the endpoint and button exist only when served live.

## Review Focus

- **Dirty tree / no auth / detached HEAD:** each must return a clear 4xx and publish nothing. → Task 1 tests each guard; Task 2 asserts the endpoint surfaces them.
- **Path isolation:** a branch named `../evil` or `feat/x` must resolve to a safe `workbench/branch/<slug>/` and never escape it or hit `workbench/`. → Task 1 tests sanitization.
- **URL correctness:** the returned hub URL must be `…/app/?data=<encoded <pages_base>/workbench/branch/<slug>>`. → Task 1 tests it.
- **CSRF:** the POST is guarded like every mutating route (the middleware already covers `/api/*` POSTs). → Task 2 relies on the existing guard; no bypass added.

---

### Task 1: `lib/branch_publish.py` — resolve, guard, URL (no network)

**Files:**
- Create: `vivarium_workbench/lib/branch_publish.py`
- Test: `tests/test_branch_publish.py`

**Interfaces:**
- Produces:
  - `branch_slug(name: str) -> str` — path-safe dir (`feat/x`→`feat-x`; rejects empties / traversal).
  - `branch_hub_url(pages_base: str, slug: str) -> str` — `https://vivaworkbench.org/app/?data=<quote(pages_base + "/workbench/branch/" + slug)>`.
  - `plan_publish(ws_root) -> dict` — the pure pre-flight: returns `{branch, slug, repo_slug, pages_base, base_path, gh_pages_subdir, hub_url}` or raises `BranchPublishError(code, message)` for a guard failure (dirty / no-git / detached / no-remote). Does NOT build or push.
- Consumes: `provenance_manifest.git_branch`, `gen_readme.repo_slug`/`pages_base`, `github_auth.current_session` (for the auth guard — but auth is re-checked at push time in Task 2).

- [ ] **Step 1: Write failing tests** — in a tmp git repo fixture:
  - `test_branch_slug` — `feat/x`→`feat-x`; `""`/`..`/`../e` raise.
  - `test_branch_hub_url` — exact encoded URL for `pages_base="https://o.github.io/r"`, `slug="feat-x"`.
  - `test_plan_publish_clean` — a clean repo on branch `feat/x` with an `origin` github remote returns the expected dict (`base_path == "/r/workbench/branch/feat-x"`, `gh_pages_subdir == "workbench/branch/feat-x"`, `hub_url` as above).
  - `test_plan_publish_dirty_raises` / `test_plan_publish_detached_raises` / `test_plan_publish_no_remote_raises` — each raises `BranchPublishError` with a distinct `code`.
- [ ] **Step 2: Run, verify they fail** (`pytest tests/test_branch_publish.py`).
- [ ] **Step 3: Implement** `branch_publish.py` with the three functions + `BranchPublishError`.
- [ ] **Step 4: Run, verify pass**; ruff clean.
- [ ] **Step 5: Commit** — `git commit -m "branch-publish: pure pre-flight (resolve, guard, hub URL)"`

---

### Task 2: build + push + the endpoint

**Files:**
- Modify: `vivarium_workbench/lib/branch_publish.py` (add `publish_branch(ws_root) -> dict` = plan + build + push)
- Modify: `vivarium_workbench/api/app.py` (add `POST /api/source/publish-branch`)
- Modify: `vivarium_workbench/lib/models.py` (a `PublishBranchResponse` model)
- Test: `tests/test_branch_publish.py` (push factored behind a seam, asserted via a fake), `tests/test_source_endpoints.py` or the nearest source-route test (endpoint guard paths via `inproc_client`)

**Interfaces:**
- `publish_branch(ws_root, *, _runner=subprocess.run)` — calls `plan_publish`, requires an authed `github_auth.current_session()` (else `BranchPublishError("no_auth", …)`), builds the bundle to a temp dir at `base_path`, pushes it to `gh-pages:<gh_pages_subdir>/` via a git worktree + `basic_auth_header` (token via `-c http.https://github.com/.extraHeader=…`, never argv/URL), scoped so only that subdir changes. Returns `{ok: True, url, branch, slug}`. The `_runner` seam lets tests assert the git invocation without a network.
- `POST /api/source/publish-branch` → `publish_branch(get_workspace())`; maps `BranchPublishError.code` → 400/409/401; success → `PublishBranchResponse(ok, url, branch)`.

- [ ] **Step 1: Write failing tests** — `test_publish_branch_pushes_only_subdir` (fake `_runner` captures git args; assert the bundle is staged under `workbench/branch/<slug>/` and the push targets `gh-pages`, token never in argv); `test_publish_branch_no_auth_raises`; endpoint tests: `test_publish_branch_endpoint_dirty_409` / `_no_auth_401` via `inproc_client` (monkeypatch a dirty tree / absent session).
- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement** `publish_branch` + the route + the model.
- [ ] **Step 4: Run, verify pass**; then the nearest route-suite slice + ruff/mypy on the changed modules.
- [ ] **Step 5: Commit** — `git commit -m "branch-publish: build + push to gh-pages/branch + POST /api/source/publish-branch"`

---

### Task 3: the Branch-page button

**Files:**
- Modify: `vivarium_workbench/static/branch-source.js` (a "Publish this branch to vivaworkbench.org" action, local scope only)
- Modify: `vivarium_workbench/templates/index.html.j2` (the button's container on `#page-github`, if not built purely in JS) + any CSS
- Test: `tests/js/` (a small guard: the file wires `/api/source/publish-branch`) and/or `tests/test_publish.py` markup presence

**Interfaces:**
- Consumes: `POST /api/source/publish-branch`; shows the returned `url` (a copyable link / opens it). Shown only when `state.scope === "local"` and not snapshot; on a guard error, shows the message (e.g. "commit your changes first", "sign in on the Branch page first").

- [ ] **Step 1: Write failing test** — assert `branch-source.js` references `/api/source/publish-branch` and a "Publish this branch" label (string guard), or a rendered-markup assertion if the button lives in the template.
- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement** the button + its fetch + result/err rendering.
- [ ] **Step 4: Run, verify pass**; `node tests/js/…` green.
- [ ] **Step 5: Commit** — `git commit -m "Branch page: 'Publish this branch to vivaworkbench.org' button"`
