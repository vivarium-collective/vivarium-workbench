# vivarium-workbench

Web UI for [Process-Bigraph](https://github.com/vivarium-collective/process-bigraph)
workspaces. Browse composites, run studies, inspect state-trees, and render
visualizations — without writing dashboard boilerplate.

Point it at a workspace directory (one containing `workspace.yaml`) and it
serves an interactive UI over the workspace's registry, composites, studies,
and reports.

It's one codebase you run in three configurations — local authoring, a remote
**viva-api** compute backend, or a public read-only published snapshot. They
differ by *configuration* (env vars), not code. See
[Running modes](#running-modes).

> **Status:** in active beta. APIs and UI may change before 1.0.

For a deeper look at what the dashboard does, where data lives, the run/render
data lifecycles, and how it relates to its companion repos, see
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). For how the dashboard is deployed
alongside a workspace (it's a pip dependency installed into the workspace's
venv), see [docs/USAGE.md](docs/USAGE.md).

## Getting Started

> **Setting up or driving the Workbench with an AI agent?** See **[docs/ai-onboarding.md](docs/ai-onboarding.md)** — a scaffold-to-run guide plus how the LLM layer (the `viva-superpowers` skills) talks to the HTTP API.
>
> **Running Vivarium over MCP — in any MCP client (Claude Science, Claude Code, …), without the dashboard?** See **[docs/claude-science.md](docs/claude-science.md)** — one-command local setup, the `viva-local` connector and its `orient` playbook, and the run / studies / discovery workflows over MCP.
>
> **New to studies and investigations?** See **[docs/studies-and-investigations.md](docs/studies-and-investigations.md)** — what the two objects you author actually are, how they lower to runnable process-bigraph composites, and how "run one study / continue from here" (pull-or-compute) works.

### 1. Install

```bash
pip install vivarium-workbench         # or: uv pip install vivarium-workbench
```

For the viva-api (SMS / viva-core) backend — remote runs, builds and figures against
a viva-api deployment — you also need the backend plugin `vivarium-workbench-vivaapi`.
It is its own distribution with the same version as the core, but it is **not on PyPI**
(only the core is published), so install it from git. With uv, the `vivaapi` extra
pulls the plugin from the same commit:

```bash
uv add 'vivarium-workbench[vivaapi] @ git+https://github.com/vivarium-collective/vivarium-workbench.git'
```

With pip, name the plugin's subdirectory as well:

```bash
pip install 'vivarium-workbench[vivaapi] @ git+https://github.com/vivarium-collective/vivarium-workbench.git' \
  'vivarium-workbench-vivaapi @ git+https://github.com/vivarium-collective/vivarium-workbench.git#subdirectory=packages/vivarium-workbench-vivaapi'
```

(`pip install 'vivarium-workbench[vivaapi]'` from PyPI does not resolve: the plugin is not there.)

> **Renamed:** the tool was `vivarium-dashboard`; it is now `vivarium-workbench`
> (it authors, runs, evaluates, and publishes across the whole lifecycle — a
> workbench, not a read-only dashboard). The old `vivarium-dashboard` / `vdash` /
> `vivarium-dashboard-publish` commands, the `vivarium_dashboard` import package,
> and the `VIVARIUM_DASHBOARD_*` env vars all still work as deprecated aliases
> (they emit a `DeprecationWarning`) and are removed in a future major release.
> The published static bundle is still the "read-only dashboard".

Install from PyPI into your workspace's venv:

```bash
./.venv/bin/pip install vivarium-workbench
```

Or install editable from a clone for development:

```bash
git clone https://github.com/vivarium-collective/vivarium-workbench.git ~/code/vivarium-workbench
./.venv/bin/pip install -e ~/code/vivarium-workbench   # into your workspace's venv
# and, for the viva-api backend, the plugin from the same clone:
./.venv/bin/pip install -e ~/code/vivarium-workbench/packages/vivarium-workbench-vivaapi
```

(Inside the clone itself, a plain `uv sync` installs both; `uv sync --no-group plugins`
installs the core alone.)

### 2. Get a workspace

The dashboard serves a [viva-template](https://github.com/vivarium-collective/viva-template)
workspace. Two ways to scaffold one — same files either way, pick whichever
interface you prefer:

**Standalone (no AI required).** On the viva-template GitHub page, click
**Use this template → Create a new repository**, clone your new repo, then run:

```bash
bash use-this-template-init.sh
```

**With AI authoring.** Install the
[viva-superpowers](https://github.com/vivarium-collective/viva-superpowers)
Claude Code plugin and from inside Claude Code run:

```
/viva-workspace my-project
```

See [viva-superpowers' Getting Started](https://github.com/vivarium-collective/viva-superpowers#getting-started)
for the full walkthrough.

### 3. Serve

```bash
cd my-workspace
vivarium-workbench serve --workspace .
# or, from inside a scaffolded workspace:
bash scripts/serve.sh
```

Open the printed URL.

### What to expect

You land on a UI with **seven tabs**: Workspace inputs, Registry, Composites,
Studies, Investigations, Visualizations, and GitHub Branches. Every action you
take — creating a study, registering an observable, kicking off a run — commits
to your active workstream branch, so there's a full git audit trail visible
under **GitHub Branches**. The dashboard reads the workspace's `.pbg/schemas/`
validators, so malformed YAML is caught at save time rather than at run time.
If you installed the **viva-superpowers** plugin, every dashboard action can
also be driven by natural-language `/viva-*` skills against the same files —
use whichever interface fits the moment. For the full AI-augmented authoring
experience, see the
[viva-superpowers Getting Started](https://github.com/vivarium-collective/viva-superpowers#getting-started).

## Running modes

The dashboard is a single codebase run in three configurations. The difference
is *configuration* (env vars), not code — one image, three "planes."

### Local — authoring (default)

What [Getting Started](#getting-started) sets up: serve a workspace, run studies
on the local engine, and commit authoring actions to a git branch. (Note: under
the current FastAPI server some actions — catalog install/uninstall and study
runs — defer or skip the commit; see [docs/ARCHITECTURE-DEEP-DIVE.md](docs/ARCHITECTURE-DEEP-DIVE.md).)

```bash
vivarium-workbench serve --workspace .
```

### Remote compute — compose-api backend

Run a workspace's studies on [compose-api](https://github.com/biosimulations/compose-api) (UCHC's SLURM cluster):

```bash
uv run vivarium-workbench serve --backend-base-url https://compose.cam.uchc.edu/
```

Startup prints `backend dispatch: compose-api`. A study's runs then execute in the prebuilt image compose-api has
registered for the workspace's repository, checked against that image's interface manifest before submission, or,
with no such image, in an environment compose-api infers from the classes the composite names. They land back as
study runs, and the Composites tab's remote run takes the same route. Cancelling a run, and the first run that builds
an environment, need a signed-in caller: install `vivarium-workbench[compose-api-signin]` and sign in once with
`compose-api auth login` (compose-api's CLI), or set `COMPOSE_API_TOKEN`
([Signing in](docs/backend-compose-api.md#signing-in)). A signed-in run is private to you; **🔓 Make public** in
the Runs table shares it. The contract, onboarding a new workspace, and what is not on
compose-api yet are in [docs/backend-compose-api.md](docs/backend-compose-api.md).

### Remote compute — viva-api backend

Point the dashboard at a **viva-api** endpoint to build pinned `repo@commit`
simulator versions and run large batches on a remote backend (AWS GovCloud, or
an HPC cluster) instead of the local engine:

```bash
VIVA_API_BASE=http://localhost:8080 vivarium-workbench serve --workspace .
```

(`SMS_API_BASE` also still works, as a fallback alias — same variable, either
name is fine.)

- **Reaching a GovCloud viva-api:** it sits behind an internal load balancer, so
  tunnel to it with an SSM port-forward (after `aws sso login`):
  ```bash
  AWS_PROFILE=stanford-sso AWS_DEFAULT_REGION=us-gov-west-1 \
    sms-cdk/scripts/ptools-proxy.sh -s smsvpctest      # forwards localhost:8080
  ```
  Keep it running in its own terminal. `VIVA_API_BASE` defaults to
  `http://localhost:8080`.
- **Using it:** the **Source** panel's **"sms-api builds"** scope (yes, still
  labeled `sms-api` in the UI today — cosmetic only, same backend as
  `viva-api`) lists the simulator versions viva-api has built. Register/switch
  a `repo@commit` build (viva-api builds it on demand), then submit runs — they execute remotely
  (Ray → AWS Batch → zarr/parquet on S3) and land back as study runs you can
  browse, with status polled in the UI.
- **Trace timeline:** a remote run's **⌄ Actions → ⏱ Trace** opens its trace
  (Chrome Trace Event JSON from viva-api, shown only when the deployment
  advertises `viva-v1-trace`) in [Perfetto](https://perfetto.dev). The trace is
  parsed in your browser and never uploaded. The Docker image bundles a pinned,
  hash-verified Perfetto UI served at `<base-path>/perfetto/`, so no outside
  network is needed; elsewhere run `python -m vivarium_workbench.lib.perfetto_ui`
  once to install it, or the workbench falls back to `https://ui.perfetto.dev`.
  `VIVARIUM_WORKBENCH_PERFETTO_UI=auto|bundled|off|<url>` picks the viewer
  (`off` downloads the JSON instead).

### Public read-only — published snapshot

Publish a workspace to a **self-contained static bundle** servable by any static
host (CDN / object storage) with no backend — for sharing committed results
publicly:

```bash
vivarium-workbench-publish --workspace . --out ./bundle --base-path /dashboard/<name>
```

- Read-only: all mutating/compute routes are stripped; it serves committed
  investigations, studies, runs, composites, and registry. The same stripping is
  available on a *live* server via `VIVARIUM_WORKBENCH_READONLY=1`.
- The **Source** page becomes a navigator across sibling published workspaces;
  **"Sync to local"** reproduces a published `repo@commit` on your machine via
  `vivarium-workbench sync <url>` (clone at the commit + lockfile-pinned env +
  cache rebuild) — the round-trip back to local authoring.
- `snapshot.json` at the bundle root says which commit the bundle is and, per study, which few backend runs a reader may
  re-run (from an optional `publish.yaml` beside `study.yaml`). Format: [docs/published-study.md](docs/published-study.md).
  `vivarium-workbench-publish --make-runs-public` then offers to make the study's compose-api runs public (asks first;
  it lists your own runs by that tag, and compose-api also publishes the other runs of their comparisons; needs a
  signed-in compose-api caller).

These three planes — and the round-trip between them — are specified in
[`docs/superpowers/specs/2026-06-27-vivarium-server-three-plane-architecture-design.md`](docs/superpowers/specs/2026-06-27-vivarium-server-three-plane-architecture-design.md).

## Tabs at a glance

- **Workspace inputs** — workspace.yaml summary, dependencies, scaffolding status.
- **Registry** — every Process / Step / Composite the workspace can import.
- **Composites** — composite browser with an embedded
  [bigraph-loom](https://github.com/vivarium-collective/bigraph-loom) view of
  the state-tree (the bigraph), served from the `bigraph-loom` package at
  `/loom-explore`.
- **Studies** — canonical 8-section view (Purpose · Pipeline gate · Build ·
  Simulations · Readouts · Tests · Limitations · References) with phase chip
  and rolled-up `effective_status`.
- **Investigations** — DAG canvas grouping studies into research arcs, with
  a "+ New Investigation" creator. *(Final polish shipping in PR #18.)*
- **Visualizations** — render Visualization Steps wired into composites.
- **GitHub Branches** — active branch, push, open PR for the workstream.

## Companion repos

- **[viva-superpowers](https://github.com/vivarium-collective/viva-superpowers)** (formerly pbg-superpowers) — the Claude Code plugin whose `/viva-*` skills drive this dashboard's HTTP API. Use it for AI-assisted authoring. Its Python library is also a **core dependency** of this package (the deterministic, AI-free domain layer), so it is installed with the workbench whether or not you use the skills.
- **[discovery-engine](https://github.com/vivarium-collective/discovery-engine)** — the investigation/study framework and discovery cycle (`discovery_engine.*`: audit, evaluation, verdicts, rigor, report linting). A **core git dependency**, installed with the workbench; `viva-superpowers` keeps the skills and a few helpers.
- **[viva-template](https://github.com/vivarium-collective/viva-template)** — the workspace scaffold this dashboard serves. Includes the canonical `.pbg/schemas/` validators.
- **investigation-contracts** — event-log contracts shared by both spines. Not yet on PyPI; install editable from the repo: `pip install -e /path/to/investigation-contracts`.

## Migrating an older workspace

If your workspace has `investigations/<name>/spec.yaml` directories from
before schema_version 3, run the one-time migration:

```bash
vivarium-workbench migrate-investigations --workspace /path/to/workspace
# add --dry-run to preview
```

## License

TBD — license file pending before 1.0.
