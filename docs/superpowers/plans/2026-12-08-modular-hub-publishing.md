# Modular hub publishing — Implementation Plan (Phase 1b)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Make workspace publishing modular and non-fragile: one reusable `workflow_call` publish workflow in `vivarium-workbench`, `add-dashboard` scaffolds a thin caller of it, and `gen-readme` points README links at the shared hub shell (`vivaworkbench.org/app/?data=…`).

**Architecture:** Today `add-dashboard` scaffolds a ~100-line self-contained `publish-dashboard.yml` into each repo (template `_DASHBOARD_WORKFLOW` in `cli.py`), which does a loose `uv pip install vivarium-workbench @ main` — a fresh re-resolve that broke when `viva-superpowers 0.33.0` shipped (it picked a `viva-superpowers` needing `discovery-engine>=0.9.8` against vivarium-workbench's `<0.8` pin). Move the build+push logic into a reusable `.github/workflows/publish-workbench.yml` (`workflow_call`) in `vivarium-workbench` that builds from a **lockfile** (the validated hub-shell fix): check out `vivarium-workbench@<ref>`, `uv sync` *its* `uv.lock` (a consistent, CI-tested, current toolchain that includes the publish CLI), then add the caller workspace's own package `--no-deps` (for rendering its composites). Make `add-dashboard` emit a ~15-line caller. `gen-readme`'s README link changes from `<pages>/workbench/` to the hub shell.

> **Why not pin `vivarium-workbench` from PyPI:** that still re-resolves *its* deps, so `uv` picks the latest `viva-superpowers` and reproduces the `discovery-engine` conflict. Only a lockfile (vivarium-workbench's own) pins the whole graph consistently. The workspace package goes in `--no-deps` so its sim-deps (which don't resolve on a clean runner and aren't needed for a static render) never enter resolution.

**Tech Stack:** GitHub Actions reusable workflow (YAML), Python (`gen_readme.py`, `cli.py`), pytest.

**Spec:** docs/superpowers/specs/2026-12-08-branch-tab-and-hub-publish-design.md

## Global Constraints

- No AI attribution in commits/PRs.
- The reusable workflow builds the toolchain from `vivarium-workbench`'s own `uv.lock` (checkout `@<ref>` + `uv sync`), NOT a loose git/PyPI install, then adds the caller workspace with `--no-deps` (sim-deps aren't needed for a static render and don't resolve on a clean runner).
- Preserve both publish modes the scaffold supports today: default `workbench/` subdir (served at `<org>.github.io/<repo>/workbench/`) and `--domain` root-publish + CNAME (e.g. `v2ecoli.vivaworkbench.org`).
- The hub bundle URL for a repo is `<pages_base>/workbench` (e.g. `https://<owner>.github.io/<repo>/workbench`); the README link is `https://vivaworkbench.org/app/?data=<url-encoded bundle URL>`.
- Keep `scripts/publish_dashboard.sh` as the build step the caller/reusable workflow invokes (it already encodes base-path/interactive-URL).

## Review Focus

- **The broken re-resolve must not come back:** the reusable workflow builds from `vivarium-workbench`'s `uv.lock` (checkout `@<ref>` + `uv sync`), never a loose `uv pip install vivarium-workbench @ …` that re-resolves the whole graph. → Task 2 asserts the workflow runs `uv sync`, adds the workspace `--no-deps`, and has no `vivarium-workbench.git@` / unpinned whole-graph install.
- **Custom-domain mode still writes the CNAME and publishes at root:** a repo using `--domain` must keep its subdomain. → Task 3 keeps the custom-domain test green (caller passes `domain`/`publish_dir=""`).
- **README link must be a valid hub URL before the repo has published:** the link is built from the pages base; when there's no remote it must still fall back to the local-serve instruction (no broken `?data=`). → Task 1 keeps the no-remote fallback test green.
- **gh-pages push still creates the branch if absent and leaves the `/dashboard` redirect** (back-compat) in subdir mode. → Task 2 asserts the reusable workflow carries `--orphan gh-pages` and the redirect for subdir mode.

---

### Task 1: gen-readme points README links at the hub shell

**Files:**
- Modify: `vivarium_workbench/gen_readme.py` (`render_dashboard`, `render_badges`; add a helper to build the hub URL)
- Test: `tests/test_gen_readme.py` (update `test_render_dashboard_with_base`, `test_render_badges_with_remote`; keep `test_dashboard_block_local_fallback`)

**Interfaces:**
- Consumes: `pages_base(ws_root)` → `https://<owner>.github.io/<repo>`; the bundle lives at `<base>/workbench`.
- Produces: `hub_url(base)` → `https://vivaworkbench.org/app/?data=<urllib.parse.quote(base + "/workbench", safe="")>`; `render_dashboard`/`render_badges` link to it.

- [ ] **Step 1: Write the failing tests** — update the two base tests to assert the hub URL and a new `test_hub_url` for the encoding:

```python
def test_hub_url():
    assert gen_readme.hub_url("https://owner.github.io/repo") == \
        "https://vivaworkbench.org/app/?data=https%3A%2F%2Fowner.github.io%2Frepo%2Fworkbench"

def test_render_dashboard_with_base():
    out = gen_readme.render_dashboard("https://owner.github.io/repo")
    assert "https://vivaworkbench.org/app/?data=" in out
    assert "Open the read-only workbench" in out

def test_render_badges_with_remote(tmp_path):
    out = gen_readme.render_badges(tmp_path, "owner/repo", "https://owner.github.io/repo")
    assert "https://vivaworkbench.org/app/?data=" in out
```

- [ ] **Step 2: Run them, verify they fail** — `pytest tests/test_gen_readme.py -k "hub_url or render_dashboard_with_base or render_badges_with_remote"` → FAIL (still `<base>/workbench/`).
- [ ] **Step 3: Implement** — add `hub_url(base)` using `urllib.parse.quote(f"{base}/workbench", safe="")`; point the badge target and the dashboard link at `hub_url(base)`. Leave the no-remote branches (local-serve fallback) unchanged.
- [ ] **Step 4: Run, verify pass** — the updated tests + the whole file: `pytest tests/test_gen_readme.py` → PASS (incl. the unchanged `test_dashboard_block_local_fallback`, `test_render_badges_no_remote_is_empty`). Note: `test_render_investigations_links_to_published_report_path` points at `<base>/workbench/reports/...` and is **unchanged** (investigation report deep-links stay on the bundle, not the hub).
- [ ] **Step 5: Commit** — `git commit -m "gen-readme: link the README at the hub shell (vivaworkbench.org)"`

---

### Task 2: reusable publish-workbench.yml (workflow_call)

**Files:**
- Create: `.github/workflows/publish-workbench.yml` (in `vivarium-workbench`)
- Test: `tests/test_reusable_publish_workflow.py` (new — structural/YAML assertions)

**Interfaces:**
- Produces a `workflow_call` workflow with inputs: `publish_dir` (default `"workbench"`), `domain` (default `""`), `workbench_ref` (default `"main"` — the `vivarium-workbench` ref to build from; the caller passes the same ref it pins in `uses:@<ref>`). Steps: checkout the caller workspace (`GITHUB_WORKSPACE`); checkout `vivarium-collective/vivarium-workbench@{workbench_ref}` into `_wb`; `cd _wb && uv sync` (its lock); `cd _wb && uv pip install -e "$GITHUB_WORKSPACE" --no-deps || true`; run `_wb/.venv/bin/vivarium-workbench-publish --workspace "$GITHUB_WORKSPACE" --out reports/published/<publish_dir>` with the base-path derived from `publish_dir`/`domain`; push to the caller's `gh-pages` (subdir mode → `workbench/` + `/dashboard` redirect; domain mode → root + CNAME). `permissions: contents: write`.
- Consumes: the gh-pages push shell currently embedded in `cli.py`'s `_DASHBOARD_WORKFLOW` (move that logic here, parameterized by `publish_dir`/`domain`), and the base-path/interactive-URL computation currently in `scripts/publish_dashboard.sh`.

- [ ] **Step 1: Write the failing test** — `test_reusable_publish_workflow.py` loads the YAML and asserts: top-level `on.workflow_call` with the three inputs (`publish_dir`, `domain`, `workbench_ref`); the build runs `uv sync` and installs the workspace with `--no-deps`; the text contains **no** `vivarium-workbench.git@` and no loose whole-graph `uv pip install "vivarium-workbench @`; `--orphan gh-pages` present; subdir branch leaves a `url=../` redirect; domain branch writes `CNAME`.
- [ ] **Step 2: Run, verify it fails** — file doesn't exist yet → FAIL.
- [ ] **Step 3: Implement** — write the reusable workflow: checkout caller + `vivarium-workbench@{workbench_ref}`, `uv sync` its lock, add the workspace `--no-deps`, publish with the right base-path, and push to gh-pages (porting the push logic from `_DASHBOARD_WORKFLOW`). Parameterize subdir-vs-domain on `domain`/`publish_dir`.
- [ ] **Step 4: Run, verify pass**; also `python -c "import yaml,glob; [yaml.safe_load(open(f)) for f in glob.glob('.github/workflows/*.yml')]"` parses clean.
- [ ] **Step 5: Commit** — `git commit -m "CI: add reusable publish-workbench.yml (pinned PyPI install, no @main re-resolve)"`

---

### Task 3: add-dashboard scaffolds a thin caller

**Files:**
- Modify: `vivarium_workbench/cli.py` (`_DASHBOARD_WORKFLOW` → a caller template; keep the `scripts/publish_dashboard.sh` scaffolding)
- Test: `tests/test_add_dashboard_cli.py` (rewrite the workflow-body assertions for the caller shape; keep the script + custom-domain assertions)

**Interfaces:**
- Consumes: the reusable workflow at `vivarium-collective/vivarium-workbench/.github/workflows/publish-workbench.yml@<ref>` (ref = a pinned tag/`main`), Task 2's input names.
- Produces: a scaffolded `publish-dashboard.yml` that is a `jobs.publish.uses:` caller passing `publish_dir`/`domain`/`workbench_ref` (with `workbench_ref` matching the `@<ref>` it pins), `permissions: contents: write`, and the push-to-main trigger retained.

- [ ] **Step 1: Rewrite the failing tests** — `test_add_dashboard_writes_valid_files`: the workflow now `uses:` the reusable workflow (`publish-workbench.yml`), `with:` passes `publish_dir: workbench`, and no longer embeds `vivarium-workbench.git@main` / `--orphan gh-pages` (those moved to the reusable workflow); `scripts/publish_dashboard.sh` still scaffolded with the right `BASE_PATH`/`INTERACTIVE_URL`. `test_add_dashboard_custom_domain_publishes_at_root`: the caller passes `domain: v2ecoli.vivaworkbench.org` and `publish_dir: ""`; script `BASE_PATH=""`.
- [ ] **Step 2: Run, verify they fail** — current template still self-contained → FAIL.
- [ ] **Step 3: Implement** — replace `_DASHBOARD_WORKFLOW` with the caller template; keep the `scripts/publish_dashboard.sh` writer and the `--domain` branch (now expressed as caller inputs).
- [ ] **Step 4: Run, verify pass** — `pytest tests/test_add_dashboard_cli.py` → PASS; then the whole suite minus the known local-only failure.
- [ ] **Step 5: Commit** — `git commit -m "add-dashboard: scaffold a thin caller of the reusable publish workflow"`

---

### Pilot validation (not a pytest task — the live test of Task 2)

After Tasks 1–3: in a `viva-genesis` worktree, replace its hand-diverged `publish-dashboard.yml` with the scaffolded caller (and regen its README), push, and confirm the reusable workflow runs green and republishes `workbench/`. This is the real test the reusable workflow can't get from pytest. Record the run result in the ledger. (Full fan-out to the other ~29 repos is Phase 2, a separate effort.)
