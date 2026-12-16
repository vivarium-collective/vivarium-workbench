# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

For the full data-architecture picture — what the dashboard does, where data
lives, the run/render lifecycles, and which companion repo owns which
transformation — see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). For how the
dashboard is deployed with a workspace (it's a pip dependency of the workspace,
run from the workspace venv) see [docs/USAGE.md](docs/USAGE.md).
The optional built-in AI chat (`[chat]` extra: `lib/ai_{auth,views,tools,chat}.py`, `static/chat*.js`) is documented in [docs/ai-chat.md](docs/ai-chat.md).

## What this is

`vivarium-workbench` is a local web UI for [process-bigraph](https://github.com/vivarium-collective/process-bigraph)
workspaces. You point it at a workspace directory (one containing `workspace.yaml`,
scaffolded from [viva-template](https://github.com/vivarium-collective/viva-template))
and it serves an interactive dashboard over that workspace's registry, composites,
studies, investigations, and reports. The dashboard reads and **writes** the
workspace's files, committing authoring actions to a git branch in the workspace
for a git audit trail. (Commit semantics are not yet uniform: catalog
install/uninstall and study runs currently defer or skip the commit under the
FastAPI seam — see [docs/ARCHITECTURE-DEEP-DIVE.md](docs/ARCHITECTURE-DEEP-DIVE.md).)

Crucial distinction: this repo is the *server/tooling*; the *data* it operates on
lives in a separate workspace directory passed via `--workspace`. The workspace is
where `studies/`, `composites/`, `.pbg/`, `runs.db` files, etc. live — never in
this repo (except under `tests/_fixtures/`).

**Rename (in progress).** The tool was `vivarium-dashboard`; the package/dist/CLI
is now `vivarium-workbench` (`vivarium_workbench` import package; `vivarium-workbench`
/ `vwb` / `vivarium-workbench-publish` CLIs; `VIVARIUM_WORKBENCH_*` env vars). The
old `vivarium-dashboard` / `vdash` / `vivarium-dashboard-publish` commands, the
`vivarium_dashboard` import package (a shim with a meta-path finder), and the
`VIVARIUM_DASHBOARD_*` env vars all still work as deprecated aliases (emit a
`DeprecationWarning`; removed in a future major release). The published static
bundle is still the "read-only dashboard". Back-compat identifiers not covered by
an alias — the `vivarium-dashboard` keyring service and `~/.config/vivarium-dashboard/`
hint dir in `lib/github_auth.py` — are intentionally left unchanged so stored
credentials keep resolving.

## Commands

```bash
# One-command local bootstrap (Claude Science "run Vivarium locally"): a
# self-contained dir with its own uv venv + vivarium-workbench + a starter
# workspace + a smoke check, then prints how to connect the machine to Claude.
vivarium-workbench local init                       # → ~/claude-science/viva (pinned @main)
vivarium-workbench local init --dev                 # editable clones of the framework trio
vivarium-workbench local init --dir ./viva --ref v0.6.14 --dry-run

# Serve a LOCAL MCP (stdio) over a workspace — the offline backup to the hosted
# viva-mcp connector (which fronts compose-api). Needs the 'mcp' extra. Exposes
# the workspace catalog + composite-run loop as MCP tools; no compose-api/internet.
vivarium-workbench mcp --workspace .                # register: claude mcp add viva-local -- vwb mcp --workspace .

# Invoke ONE tool in-process (no 'mcp' extra, no server) — for cells / scripts / a
# connector test harness. Values parse as JSON when they parse, else stay strings.
vivarium-workbench mcp call                                  # list the tools
vivarium-workbench mcp call list_composites --workspace .
vivarium-workbench mcp call run_simulation composite_id=lotka-volterra steps=20 params='{"alpha":1.5}' --workspace .
# From Python (drives a workspace's viva-local connector over the real protocol):
#   from vivarium_workbench.lib import mcp_client; mcp_client.describe_sync(ws)
# IN-KERNEL (the Claude Science path): the viva-local tools as an in-process library — the
# workspace is loaded ONCE, the run happens in the cell (in the notebook's record), nothing
# shells out. Typed helpers for the run loop + `.call(tool, **kw)` for the whole surface:
#   from vivarium_workbench.client import Workbench
#   wb = Workbench(".")
#   run = wb.run_simulation("grazed-chemostat", t_end=500, params={"glucose_feed": 3.0})
#   df = wb.fetch_results(run.id, points=1001).to_pandas()   # tidy: time, observable, value

# Run the dashboard against a workspace (renders HTML once, then serves)
vivarium-workbench serve --workspace /path/to/workspace          # picks a free port
vivarium-workbench serve --workspace . --port 8000 --host 0.0.0.0

# Tests (pytest; requires editable install of this package + its deps)
pytest                                    # full suite
pytest tests/test_composite_runs.py       # one file
pytest tests/test_composite_runs.py::test_name -x   # one test, stop on first fail
pytest -k "csrf or origin"                # by keyword

# Export a workspace as a static read-only bundle (the "read-only dashboard")
vivarium-workbench-publish --workspace /path/to/workspace --out /tmp/bundle

# One-shot legacy migration (investigations/<name>/spec.yaml → studies/, v2→v3)
vivarium-workbench migrate-investigations --workspace /path/to/ws [--dry-run]

# Rename deprecated study fields to their canonical names, driven by the
# workspace's own .pbg/schemas/study.schema.json (deprecated + x-replaced-by).
# Only provably-safe 1:1 renames are applied (format-preserving, conflict-guarded,
# idempotent); the status collapse and other value-aware changes are reported, not
# applied. Run --dry-run first to see the plan.
vivarium-workbench migrate-fields --workspace /path/to/ws [--dry-run]

# Diagnose stale framework deps (opaque ImportError on boot / blank Audit+Build tabs)
vivarium-workbench doctor          # exits non-zero if process-bigraph/viva-superpowers are stale

# Pull the editable framework clones (from `local init --dev`) to the newest @main,
# with NO reinstall — the "author with the latest" path. git-pulls each editable
# clone (skips dirty ones), rebuilds the loom bundle if it moved, reinstalls a clone
# editable only if its deps changed, runs doctor. `serve` nudges when a clone is behind.
vivarium-workbench update [--dry-run]   # no-op with guidance on a pinned/registry install

# Regenerate a workspace README's composite + investigation tables from the
# workspace itself (between <!-- BEGIN:composites/investigations --> markers).
# --check exits 1 if stale (wire into the workspace's CI).
vivarium-workbench gen-readme --workspace /path/to/ws [--check]

# Reproducibility spine: rerun each study's canonical command, regrade it, and
# check the fresh verdict matches the one recorded in study.yaml — stamping the
# library versions + date. Emits a JSON report + a shields "reproduces today" badge;
# exits 1 on a regression (a previously-passing study that no longer passes) or a
# rerun error. Backs the reusable .github/workflows/reproduce.yml. See docs/reproduce.md.
vivarium-workbench reproduce --workspace /path/to/ws [--out report.json --badge badge.json]
vivarium-workbench reproduce monod_kinetics --workspace .            # a subset
vivarium-workbench reproduce --investigation <slug> --strict --workspace .

# Freeze: run the workspace's builders ONCE (where RAM/caches exist) and commit their JSON
# under reports/frozen/ (+ the per-composite reports/composite-*/ families), so the read-only
# publish reads them instead of importing the workspace. --check exits 1 if the committed
# freeze is stale vs the composite specs/generators (wire into CI before the frozen publish).
vivarium-workbench freeze --workspace /path/to/ws [--check]
# Import-free publish: reads the committed freeze, never imports the workspace or spawns the
# env-worker, and ABORTS if a required freeze file is missing/stale. Frozen mode is also
# auto-detected once reports/frozen/manifest.json exists, so --frozen is then optional.
vivarium-workbench-publish --workspace /path/to/ws --out /tmp/bundle --frozen

# The compose-api registry entry for a workspace (paste under `entries:` in compose-api's
# manifest.yaml), derived from the workspace's own files and from the commit it pins: module
# roots are the packages that commit's build ships. Refuses a dirty or unpushed HEAD, a workspace
# that is not a repository root, and a level above `listed` without --evidence; warns about what
# only a person can decide (dev tooling in the runtime dependencies, a pixi.toml, non-Python
# parts). --check compares the registry's existing entry with the workspace instead (exit 1 on
# module roots that share nothing with what it ships; the checkout's state is only a warning).
vivarium-workbench compose-entry --workspace /path/to/ws [--registry URL|FILE] [--level tested --evidence TEXT] [--check]
```

There is no separate build step (pure Python + static assets). Linting/typing is
enforced in CI (`.github/workflows/types.yml`): `ruff check vivarium_workbench
packages/vivarium-workbench-vivaapi/vivarium_workbench_sms vivarium_dashboard`, `mypy` on the typed modules, and
`lint-imports` (import-linter) for the package-boundary allowlist — run them the same way locally, e.g.
`uv run ruff check vivarium_workbench packages/vivarium-workbench-vivaapi/vivarium_workbench_sms vivarium_dashboard`
and `uv run mypy`.
Dependencies are managed with `uv` (`uv.lock`). The repo is a **uv workspace**: the root is the core
(`vivarium-workbench`) and `packages/vivarium-workbench-vivaapi/` is the viva-api (SMS) backend plugin, its own
distribution (import package `vivarium_workbench_sms`; docs/backend-adapters.md step P4b) with an identical version
and `==` pins both ways (`scripts/set_version.sh`). Both are built and checked on every tag; only the core is published
to PyPI (Jim, 2026-11-24). A plain `uv sync` / `uv run` installs both (the `plugins` default group);
`--no-group plugins` installs the core alone (`scripts/pytest_core_only.sh` runs the suite that way). With pip,
install both editable into the venv that will run it: `pip install -e . -e packages/vivarium-workbench-vivaapi`
(`pip install -e .` alone gets no SMS features). The plugin is not on PyPI, so
`pip install 'vivarium-workbench[vivaapi]'` from PyPI does not resolve; from git, `uv add 'vivarium-workbench[vivaapi] @
git+https://github.com/vivarium-collective/vivarium-workbench.git'` installs both (README "Install").
Note `bigraph-loom`, `viva-superpowers` (formerly pbg-superpowers) and
`discovery-engine` are direct git/path deps.

## Architecture

### HTTP server (`vivarium_workbench/api/app.py`, FastAPI)
The dashboard is served by a **FastAPI app** under uvicorn: `vivarium-workbench
serve` → `cli.py` → `lib/startup.serve_fastapi` → `uvicorn.run(app, ...)`. All
~257 `/api/*` routes (read and write), static/SPA serving, and the SSE stream are
defined in `api/app.py` via `@app.get`/`@app.post` decorators; each backs onto a
`lib/` function. Non-GET routes are guarded by the CSRF/origin middleware (see
below). When adding an endpoint: add the route in `api/app.py`, put the real logic
in a `lib/` module, and return a pydantic model where possible. The route
dependencies (`get_workspace`, `get_workspace_context`, `session_key_of`) live in
`api/deps.py` (re-exported by `api/app.py` as the same objects), so a separate
router module can declare routes without importing `api/app.py`.

The old stdlib `BaseHTTPRequestHandler` (`server.py`, ~9.6k lines) has been
**deleted**. All of its real logic was relocated to `lib/`, and the dashboard's
own code + tests import from there. `server.py` is now a ~40-line **deprecation
shim** that re-exports only six symbols still consumed by external repos
(v2ecoli / sms-ecoli import `_json_default`/`_json_sanitize`/`_json_body`;
viva-superpowers imports `_build_iset_summary_for_test`/`_build_iset_detail_for_test`/
`_observables_for_ref`) from their new `lib` homes (`lib/json_serialize.py`,
`lib/iset_test_shims.py`, `lib/observables_views.py`). The `dashboard_client`
test fixture now spawns the live FastAPI app. Do **not** add new dependencies on
`server.py` — import the `lib` homes directly.

**Plugin split.** `discovery_engine` (the `discovery-engine` package) holds the investigation/study
framework and the discovery cycle: study audit/evaluation/verdict/status, rigor,
the report linter, the argument/knowledge/narrative projections, post-sim steps,
and `viz_freshness`. `viva_superpowers` is the skills-first agent plugin plus the
non-engine helpers that stayed behind (`catalog`, `feedback_import`,
`feedback_tracking`, `chart_store`, `run_params`, `loop_state`, `test_audit`, plus the
benchmarking / model-build-loop / publishing / packaging helpers). **The facade is
gone — import moved modules from `discovery_engine.<m>` directly.** The back-compat
shims that used to re-export the engine under the `viva_superpowers.<m>` name have
been **deleted** (clean split; there is no longer a `test_discovery_engine_facade.py`
object-identity assertion). So `from discovery_engine.card_grade import ...` — never
`viva_superpowers.<engine-module>`. `tests/test_plugin_import_allowlist.py`
(the allowlist) plus the import-linter config govern which modules the workbench may
import from each package.

Supporting the typed contract: `lib/models.py` holds pydantic models for the JSON
payloads (many still `extra="allow"` passthroughs — tightening them is tracked in
the hardening plan); `mypy` gates the typed modules and the client TypeScript types
are generated from the models (`lib/generate_ts.py`).

### `lib/` — the domain logic
Each module owns one concern and is independently testable. Key ones:
- `workspace_paths.py` — **canonical** resolution of a workspace's directory
  layout. Always resolve `studies/`, `composites/`, `.pbg/`, etc. through here,
  never hardcode the names — a workspace may relocate them via a `layout:` map in
  `workspace.yaml`.
- `_root.py` — holds the global workspace root (`set_workspace_root`/`get`),
  set once at server/CLI startup. Many lib functions read it.
- `composite_runs.py`, `run_runner.py`, `run_jobs.py`, `run_registry.py` — the
  simulation run subsystem (see below).
- `single_study_report.py` (~2.4k lines), `study_charts.py`, `report.py`,
  `comparative_viz.py` — rendering studies/investigations to HTML and charts.
- `investigations.py` (~2.1k lines), `simulations_index.py`, `study_seed.py`,
  `scaffold_yaml.py` — investigation/study data model, scaffolding, and gating.
- `github_auth.py` — GitHub device-flow auth for the Branches tab.
- `spec_migration.py` / `investigation_migrate.py` — schema version migrations.

### Running simulations (detached process model)
Composite runs can take tens of minutes, far longer than an HTTP request. The
flow: an endpoint writes a **run-request JSON file**, then spawns
`vivarium-workbench run-composite --request <file>` as a *detached* subprocess.
`run_runner.execute()` is pure — it reads everything from the request file, never
from argv or globals (this structurally avoids "Argument list too long" and lets
runs outlive the server). Each run writes results to
`studies/<slug>/runs.db` (SQLite) — that DB is the durable artifact. In-process
constructs like `run_jobs.py`'s background-thread job manager only track *progress*
for polling endpoints and are lost on restart.

**Warm fast-path (opt-in, `VIVARIUM_WORKBENCH_WARM_RUN=1`).** A SHORT LOCAL run
(≤ `VIVARIUM_WORKBENCH_WARM_RUN_MAX_STEPS`, default 200; not a deployment run) can
run *synchronously in the warm env-worker* (`env_worker._run_composite` →
`run_runner.execute`, reusing the worker's already-loaded stack + core) instead of
spawning a cold `run-composite` subprocess — the plan-2027 §1.2 latency win
(measured: ~0.3 s warm steady-state vs a ~29 s cold-subprocess run). It is OFF by
default (default behavior / the dashboard's detached-async UX unchanged) and
**fails safe**: any pool/worker error, a long run, or a deployment run falls back
to the detached subprocess. `composite_test_run_views._try_warm_run` is the gate.

### Static frontend (`static/` + `templates/`)
Vanilla JS (no bundler/build). `index.html.j2` is rendered once at serve time
(`lib/report.render_dashboard`). `client.js` is the SPA driver; `data-source.js`
abstracts whether data comes from the live server or a published static bundle.

### Plugins (`vivarium_workbench/plugins/`)
External features opt in via in-process plugins instead of editing core. A plugin is
a pip-installable package declaring a `vivarium_workbench.plugins` entry-point; at
startup `plugins.load_plugins(app, ws_root)` (called from the app lifespan) wires each
*enabled* plugin's `APIRouter` under `/api/plugins/<name>`, mounts its static dir under
`/plugins/<name>`, and records a UI manifest served at `/api/plugins/manifest` that
`static/plugin-loader.js` reads to register panels via `VivPanelDock`. Enabled =
installed AND listed in the workspace's `workspace.yaml` `plugins:` or env
`VIVARIUM_WORKBENCH_PLUGINS`. Each plugin's load is fail-soft. Authoring guide:
[docs/plugins.md](docs/plugins.md).

### Publish / read-only bundle (`publish.py`)
Exports a workspace to a self-contained static bundle (`api/*.json` + per-study
HTML shells + assets). The same frontend JS runs against `api/*.json` files
instead of the live server. Recent fixes (commits "read-only dashboard /
snapshot") concern features that must degrade gracefully when there's no live
backend (no Launch buttons, no GitHub mark, etc.). When touching frontend
behavior, consider both the live and snapshot data sources.

The bundle root also carries `snapshot.json`, built by `lib/published_study.py` from
an optional `publish.yaml` beside each `study.yaml` (the study format is untouched):
the commit the bundle is, and the few runs a reader may re-run, each with its
document staged under `studies/<slug>/rerun/`. An invalid `publish.yaml`, or re-run
files not committed as they are, refuse the publish before the bundle is built.
`publish --make-runs-public` (`lib/published_runs.py`, after a successful build, asks first) makes the caller's own
private runs under each study's `runs.collection_tag` public, and with them the other runs of any comparison they are in
(compose-api's rule); publishing never changes a run otherwise.
Format, refusals and status: `docs/published-study.md`.

## Conventions & gotchas

- **CSRF/origin guard**: every mutating (`POST`/`DELETE`) endpoint calls
  `_csrf_ok()`. Requests with no `Origin` (curl, local CLI) are allowed; a present
  `Origin` must match `Host`. Bypass for tests/tools with
  `VIVARIUM_WORKBENCH_DISABLE_CSRF=1`. A loopback-bound, un-proxied server also
  refuses any `Host` other than `localhost`/`127.0.0.1`/`[::1]` (DNS-rebinding guard,
  `lib/csrf.is_host_allowed`; extend with `--allowed-host` / `VIVARIUM_WORKBENCH_ALLOWED_HOSTS`).
- **Request values that become paths**: route them through `lib/path_safety.py`
  (`plain_name` for study/run/upload names, `resolve_inside` for file references);
  `tests/test_traversal_sweep.py` walks the OpenAPI schema and fails when a
  path-like parameter can escape the workspace.
- **Atomic writes**: use `lib/atomic_io.py` for file writes that must not be seen
  half-written.
- **JSON serialization**: the server's `_json_default` handles numpy/dataclasses;
  `publish.py` writes with `allow_nan=False` on purpose (browser `JSON.parse`
  rejects `NaN`/`Infinity`) — sanitize non-finite floats before publishing.
- **Tests** have two client fixtures in `tests/conftest.py`. Prefer
  **`inproc_client`** (in-process): it drives the app via Starlette's
  `TestClient` with `get_workspace` overridden to the test's workspace — the app
  imports once per worker (~1.4s) and each request is sub-100ms, ~65x cheaper per
  call than booting a server. Use **`dashboard_client`** (spawns a real `uvicorn`
  subprocess, ~6.75s boot) only when the test needs a real bound socket: SSE
  streaming, concurrent-request timing, or asserting the real Host/Origin CSRF
  guard with a forged `Origin` (the in-process client has no reachable
  `base_url`). Both take a `workspace` and hit the same routes/middleware; env-
  worker-backed endpoints (registry/composite walks) work under either, just not
  faster in-process. Fixture workspaces live under `tests/_fixtures/` and their
  own Python packages are auto-added to `sys.path`.
- **Workspace package import**: at serve time the workspace root is prepended to
  `sys.path` so the workspace's own package (e.g. `pbg_<project>.core.build_core`)
  is importable for rendering composites.
- **Git workflow**: this repo merges via PRs to `main` (see recent history); the
  *workspace* the dashboard serves has its own git history that dashboard actions
  commit to — keep the two mental models separate.

## Companion projects
- **viva-superpowers** (formerly pbg-superpowers) — Claude Code plugin whose
  `/viva-*` skills drive this dashboard's HTTP API (AI-assisted authoring). A
  runtime dependency.
- **discovery-engine** — the investigation/study framework + discovery cycle
  (`discovery_engine.*`), extracted from viva-superpowers. A runtime git dependency.
- **viva-template** — the workspace scaffold this dashboard serves; ships the
  canonical `.pbg/schemas/` validators the dashboard reads at save time.
- **bigraph-loom** — embedded state-tree (bigraph) explorer, served at
  `/loom-explore`.
