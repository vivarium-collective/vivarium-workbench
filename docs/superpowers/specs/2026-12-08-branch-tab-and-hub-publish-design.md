# Branch tab + modular hub publishing — design

**Date:** 2026-12-08
**Status:** approved (pending plan)
**Repos touched:** `vivarium-workbench` (frontend + publish CLI + local backend endpoint + reusable workflow + gen-readme), `vivaworkbench` (hub — already serves the shared shell), and per-workspace repos (thin workflow caller + regenerated README, rolled out in a later phase).

## Intent and why

Today a workspace's read-only workbench is published per-repo on push to `main` by a **copied, drifted** `publish-dashboard.yml`, and the README links point at each repo's own `*.github.io/<repo>/workbench/` page. The user wants:

1. **GitHub as the source of truth, the hub always current with `main`.** Already true in spirit (push-to-main republishes), but the mechanism is ~30 duplicated workflows that each do a fragile `uv pip install vivarium-workbench @ main` — the exact loose re-resolve that broke the hub's own shell rebuild when `viva-superpowers 0.33.0` shipped. Make it **one reusable workflow** so the logic has a single source of truth and the fragile install is fixed once.
2. **See any GitHub branch on the hub, easily** — as a **local "publish this branch" action**, triggered from the workbench running on someone's computer (which already has the git checkout + the publish CLI), not a CI dispatch.
3. **README links point at `vivaworkbench.org`** (the shared, always-latest shell), not the per-repo gh-pages page.
4. **Split the left-rail UI:** the avatar/workspace-switcher chip becomes *workspace switching only*; the branch/source feature moves to its own **Branch tab** in the rail.

### Why the bundle makes this easy (grounding)

`vivarium-workbench-publish` emits a fully static, self-contained snapshot: `index.html` (a **workspace-agnostic** SPA shell, byte-identical to the hub `/app/`), `assets/`, `api/*.json` (`workspace.json`, `composites.json`, `iset/<id>.json`, `study/<slug>.json`, …), `config.json`, and `snapshot.json` (provenance: `repo_slug`, `commit`, `commit_url`, `branch`, `lockfile`, `generated_at`). Because the shell is workspace-agnostic, one shared shell renders any repo's or branch's `api/*.json` via `?data=<bundle>`. So "see a branch" needs **no new bundle format** — just the same publish run from that branch's checkout, deployed to a per-branch path, and a link into the shared shell.

## Goals

- One **reusable `workflow_call`** publish workflow in `vivarium-workbench`; per-repo workflows become ~10-line callers. Main auto-publishes on push, as today, but from the **lockfile** (CI-tested dependency set), not a loose `@main` install.
- A **local "Publish this branch"** action on the Branch page that publishes the current branch and returns its `vivaworkbench.org/app/?data=…/branch/<name>` URL.
- `gen-readme` emits README links pointing at the hub shell (`https://vivaworkbench.org/app/?data=<repo bundle>`), so re-pointing all repos is one generator change.
- A **Branch tab** in the left rail opening the existing `#page-github`; the avatar chip no longer carries the `↗` Source entry point.

## Non-goals

- Hub directory auto-registration (`workspaces.json` deriving from repos) and a branch-picker *in the hub UI* — deferred to a later phase (Phase 3). `workspaces.json` stays hand-curated for now.
- Per-branch **CI** auto-publishing. Branches publish on demand from the local button only; CI publishes `main` only. (Keeps Actions minutes flat across ~30 repos.)
- Changing the snapshot bundle format or the `/api/source/*` contract beyond adding the branch-publish action.
- Tearing down branch bundles automatically. (A later phase can prune stale `workbench/branch/*`.)

## Anti-goals (would make this a failure even if it "works")

- Reintroducing per-repo drift — if the reusable workflow still lets each caller diverge in the fragile part, we've failed.
- A branch-publish button that silently pushes to the wrong place or clobbers `main`'s published page.
- The avatar chip still being a dual-purpose control (switch + branch settings) after the split.
- The README badge pointing somewhere that 404s before a repo has published, or that pins a stale snapshot without any provenance.

## Constraints

- **No AI attribution** in any commit/PR (overrides tool defaults).
- Worktree-per-session; squash-merge; verify CI green before merge; never auto-merge.
- The shared shell and the per-repo bundles must stay byte-compatible (the hub `/app/` and a repo bundle are the same frontend) — the Branch-tab/avatar UI changes ship in that one shell.
- `snapshot.json` must keep recording the real branch + commit for every bundle, including branch bundles (that's how a viewer knows which GitHub state a page reflects).
- Local publish requires the person's own git push rights to the repo's `gh-pages`; the action must fail loudly (not half-publish) when they're missing.

## Approaches considered

**Branch viewing — three ways:**
- *A. Per-branch CI auto-publish.* Every push to any branch rebuilds + deploys. Most "always up to date" but multiplies CI minutes and gh-pages size across ~30 repos. **Rejected** — the org already hit an Actions-minutes blowout; most branches never need a published page.
- *B. CI `workflow_dispatch(branch)`.* Publish a branch only when manually dispatched. On-demand, but the trigger lives in the GitHub Actions UI, away from where the person is working. **Rejected in favor of C** — the person working the branch is already in the local workbench.
- *C. Local "Publish this branch" button.* **Chosen.** The local workbench has the checkout + publish CLI; one click publishes and returns the hub URL. Matches the user's framing ("a publish option triggered from the local workbench").

**Publish logic location:**
- *Per-repo copies (status quo).* **Rejected** — drift + duplicated fragility.
- *Reusable `workflow_call` in `vivarium-workbench`.* **Chosen** — single source of truth, versioned with the publish CLI, fixes the install once; callers are ~10 lines.

**README link target** (decided earlier): `vivaworkbench.org/app/?data=…` (one shared, always-latest shell) over per-repo subdomains (more per-repo DNS/config, shell not shared). **Chosen: shared shell.**

**Rail UI:**
- *Keep the avatar `↗` Source button.* **Rejected** — user wants the chip to be switch-only.
- *Branch tab in the rail opening the existing `#page-github`; drop the `↗` button; keep the branch name as read-only info under the workspace name.* **Chosen.**

## The decisions (as made)

1. **Reusable publish workflow** (`vivarium-workbench/.github/workflows/publish-workbench.yml`, `workflow_call`):
   - Inputs cover the repo + whether this is a `main` publish (deploy to `workbench/`) or a branch publish (deploy to `workbench/branch/<name>/`).
   - Installs via the **caller repo's `uv.lock`** (`uv sync`) so the dependency set is the CI-tested one — never a loose `@main` re-resolve. Where a repo's lock predates the publish CLI, pin `vivarium-workbench` to a **released tag** (not `@main`).
   - Per-repo `publish-dashboard.yml` becomes a thin caller (`uses: vivarium-collective/vivarium-workbench/.github/workflows/publish-workbench.yml@<ref>`) that triggers on push to `main`.
2. **Local branch publish:** a backend endpoint (extends the `/api/source/*` family, e.g. `POST /api/source/publish-branch`) that runs `vivarium-workbench-publish` for the current checkout, pushes the bundle to the repo's `gh-pages` under `workbench/branch/<name>/`, and returns the `?data=` hub URL. Surfaced as a **"Publish this branch to vivaworkbench.org"** button on `#page-github`, shown only when the backend is local and git-capable. Fails loudly on missing push rights / dirty tree; never touches `workbench/` (main's page).
3. **`gen-readme`** emits the badge + "Open the read-only workbench" line pointing at `https://vivaworkbench.org/app/?data=<url-encoded repo bundle>`. README re-point for all repos then happens on their next CI `gen-readme`.
4. **Rail split:** add a **Branch** nav item to the rail (opens `#page-github`); remove `#viv-wsp-source-btn` (the `↗`) from the switcher chip; keep `.viv-wsp-trigger-branch` (the read-only branch label under the name). The chip's click/keyboard action is workspace-switch only.
5. **Rollout phases:**
   - **Phase 1 (pilot):** reusable workflow + `uv.lock` install fix + `gen-readme` re-point + Branch-tab/avatar UI + local branch-publish endpoint/button, all in `vivarium-workbench`. Convert **`viva-genesis`** to the caller; publish a branch locally; verify main + branch both render through the hub and the README link lands on `vivaworkbench.org`.
   - **Phase 2 (fan out):** thin caller + README regen across the other ~29 repos (scriptable; parallelizable).
   - **Phase 3 (deferred, optional):** hub auto-registration + a branch picker in the hub UI.

## Left to the builder

- Exact `workflow_call` input names/shape and how the caller passes the branch for a branch publish vs. the push-to-main path; the pinned `vivarium-workbench` release ref the callers use.
- The precise `/api/source/*` method name, request/response shape, and how it reuses the existing publish + gh-pages-push code paths (the per-repo workflow already does the gh-pages worktree push — factor that logic so the local endpoint and the workflow share it where practical).
- How the Branch nav item slots into the existing rail nav markup + page-routing (`#page-github` already exists; this is a new entry point, not a new page) and collapsed-rail behavior.
- `gen-readme`'s exact bundle-URL construction from the repo slug (and the hub `?data=` encoding), matching how the hub directory already builds those URLs.
- Tests: publish-bundle `snapshot.json` carries the right branch for a branch publish; `gen-readme --check` reflects the new link; the endpoint refuses a dirty tree / missing push rights; the rail renders the Branch tab and the chip no longer exposes the `↗`.
