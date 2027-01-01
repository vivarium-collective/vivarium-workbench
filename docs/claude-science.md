# Vivarium over MCP (any client)

How to run and drive Vivarium from **any MCP client** — a Claude Science or Claude Code
session, another connector-capable assistant, or a connected machine — without the
dashboard. This is the **MCP / connector** path; for driving the running dashboard over
its HTTP API instead, see [ai-onboarding.md](ai-onboarding.md).

The short version: your agent installs a local Vivarium in its workspace, connects the
**viva-local** MCP connector, and calls **`orient`** to learn the workflow. Everything
is tracked in the workspace's own files — no internet, no dashboard, no auth.

**Which path is yours — shell vs. plain chat.** The `local init` / `claude mcp add`
steps below need a **shell**: they work in Claude Code, Claude Science compute, or any
machine you connect. A plain **claude.ai chat** has no shell and no `claude mcp add`, so
you don't run these — you add the hosted **viva-mcp** connector instead (the zero-install
online path, [below](#online-vs-offline)), and the same `orient` → run → study/discovery
flow applies with little change. The rest of this guide is written for the shell path;
where a tool name differs in chat, viva-mcp's `orient` points it out.

---

## 1. From nothing to a working local run

One command builds a self-contained directory (its own uv venv + `vivarium-workbench`
+ `fastmcp` + a starter workspace) and smoke-checks it:

```bash
uvx vivarium-workbench local init --pypi      # → ~/claude-science/viva, smoke 4/4
# or, on a dev machine, editable clones of the framework trio:
vivarium-workbench local init --dev
```

`--pypi` needs no network beyond PyPI, so it works in a restricted sandbox such as
Claude's cloud workspace. The starter workspace ships a `.mcp.json` declaring the
viva-local connector, pinned to the init venv (so `install_module` persists).

**Staying on the newest workbench (`--dev` only).** With `--dev`, the framework trio
(`vivarium-workbench`, `viva-superpowers`, `discovery-engine`) is installed as editable
git clones, so you author on the latest UI **and** backend with no reinstall — just:

```bash
vivarium-workbench update            # git pull each clone to the newest @main
vivarium-workbench update --dry-run  # show what would be pulled
```

It pulls each clone (skipping any with uncommitted changes), rebuilds the loom bundle
if its sources moved, reinstalls a clone editable only if its dependencies changed, and
runs `doctor`. `vwb serve` also nudges you when a clone is behind its upstream. Restart
`vwb serve` after an update to load the new version. (This is the "author with the
latest, no reinstall" path; the hosted `vivaworkbench.org/app/?api=http://localhost:PORT`
flow — `vwb serve --hub-origin https://vivaworkbench.org` — gives the latest *frontend*
over a local backend, but is read-only.)

The command prints how to connect the machine to Claude ("Add compute"). On a machine
you already drive, register the connector directly:

```bash
claude mcp add viva-local -- vwb mcp --workspace /path/to/workspace
```

**Started outside a workspace.** A client picks the server's working directory (the Claude
desktop app uses `/`), so `vwb mcp --workspace .` may land in a folder with no `workspace.yaml`.
The server then looks, in order, at `$VIVA_WORKSPACE` and at the `local init` starter
(`~/claude-science/viva/workspaces/starter`). If neither holds a workspace it still starts, in
**setup mode**: only `whoami` and `orient`, which say where it looked and how to fix it.
`vwb mcp call` does not fall back; it needs `--workspace` to be a workspace.

### Pull a published workspace or investigation

To continue someone else's **published** workspace (a read-only bundle on
`vivaworkbench.org`, a GitHub Pages site, or any dashboard) rather than start empty,
materialize it locally with `vwb sync`. It takes a published workbench URL, a manifest
JSON, or a `<repo>@<ref>` to reproduce an exact commit:

```bash
vwb sync https://viva-lumenoid.vivaworkbench.org        # a published hub/domain workbench
vwb sync github.com/vivarium-collective/viva-genesis@main   # reproduce a repo at a ref
vwb sync https://org.github.io/<repo>/workbench/manifest.json   # a bundle manifest
```

It writes the workspace into `./<workspace>` (override with `--dest`) and registers it,
so it appears in the switcher and the MCP `catalog` — its studies and investigations
come with it, writable and runnable. (A published **branch** bundle, e.g.
`…/workbench/branch/<slug>`, syncs the same way.) `--run-post-sync` additionally runs
any manifest-declared cache-rebuild commands; it executes remote-authored commands, so
use it only on bundles you trust.

## 2. Orient

Connected, the model's first move is the **`orient`** tool (its text is also the
server's MCP `instructions`, surfaced on connect). It returns the three workflows, the
discovery honesty rules, and every tool's one-line purpose. `whoami` / `catalog` /
`list_composites` report the current state as data.

## 3. The three ways to work

### a. Run a composite — the quickest smoke of a model
```
list_composites
run_simulation(composite_id="lotka-volterra", params={"alpha": 1.5}, steps=20, wait=true)
fetch_results(run_id)
```
`run_simulation` takes a **named composite from the workspace catalog** (full dotted id
or short name) plus `params` overrides. `fetch_results` returns the observable catalog
plus a **downsampled** trajectory (`points`, default 50/100); the full series stays in
the run's `runs.db`. Results are **structured data** — compose your own charts; the
connector does not hand back rendered HTML.

Install a curated simulator mid-session with `install_module(name)` (PyPI-only; e.g.
`viva-tellurium`, `viva-cpm`). A package appears in `list_simulators` once a workspace
composite imports it.

### b. Studies and investigations — a tracked campaign
A **study** pairs a research question with a baseline composite, variants, and graded
tests; an **investigation** groups studies under a shared question. See
[studies-and-investigations.md](studies-and-investigations.md) for the data model.

```
list_studies / study_detail(slug)
study_results(slug)        # derived verdict + key_metrics + graded tests + numeric series
run_study(study, variant=, params=, steps=, wait=true)
list_investigations / investigation_detail(slug) / run_investigation(name)
```
Verdicts, key metrics and findings are **derived** from the runs and graded report
cards — you author the question, the tests and the model; the rest is computed.

### c. The discovery loop — engine-guided and honest
The discovery engine proposes the next move; the one non-deterministic step (generation)
runs **through you, turn by turn**:

```
discovery_status(investigation)      # closure, next action, open frontier
discovery_next(investigation, goal=) # emits typed GenerationRequests
#   → fill exactly ONE honestly: produce its `produces` artifact, with NO fabricated
#     numbers, using only provided mechanisms; interpretation is not evidence
discovery_apply(investigation, request, result)   # applied through the honesty gates
```
`discovery_apply` validates the result and refuses fabricated or measured-field edits,
so the engine's audit trail stays trustworthy. State is plain workspace files, tracked
across calls with no server.

## 4. The live loop (publishing results back)

A Claude Science page (a published artifact) can't reach the connector directly — a
local stdio connector is not a claude.ai connector, and the artifact viewer blocks
cross-host requests. So the pattern is: the page writes **requests** into its own
artifact database; Claude reads them with its artifact tools, runs them through
viva-local, and writes **results** back, which the page shows live. Claude is the only
bridge between the page and the simulator.

Publish a read-only snapshot of the dashboard with page-relative paths (so it works
under any URL prefix — an artifact, a GitHub Pages project site, an S3 prefix):

```bash
vivarium-workbench-publish --workspace . --out site --relative
```

## 5. One-shot CLI (no connection needed)

To inspect a tool or run a composite from a shell — same tool surface, in-process, no
server and no `mcp` extra required:

```bash
vwb mcp call                                           # list the tools
vwb mcp call orient --workspace .
vwb mcp call run_simulation composite_id=lotka-volterra steps=20 params='{"alpha":1.5}' --workspace .
```

From Python (drives a workspace's connector over the real MCP protocol — a cell,
notebook, or connector test harness):

```python
from vivarium_workbench.lib import mcp_client
info = mcp_client.describe_sync("~/claude-science/viva/workspaces/starter")
out = mcp_client.run_sync(ws, "lotka-volterra", steps=20, params={"alpha": 1.5})
```

## Limits to design around

| Limit | Consequence | What to do |
|---|---|---|
| A page can't wake Claude on a database write | Each queued batch needs a chat turn | A "run the queue" prompt; or the hosted viva-mcp for direct runs |
| A local stdio connector is not a claude.ai connector | Pages can't call viva-local themselves | Claude relays through the page database |
| Artifact documents are size-capped | Full trajectories don't fit | `fetch_results` downsamples; keep ~100 points/series |
| Results are data, not an image | — | Compose the chart from the returned series |

## Online vs offline

**viva-local** (this page) is the offline/local path. The hosted **viva-mcp** connector
fronts compose-api (hosted compute, Auth0) and is the zero-install online path; its tool
names overlap viva-local where the semantics match, so a workflow moves between them with
little change. Use viva-local for offline, private, or dev work, and as the backup when
the hosted service is unreachable.

## Recorded native investigations

The engine-neutral recorded-investigation importer lands externally executed results in the ordinary workspace layout, preserving run IDs, sampled times, evidence authority, and execution receipts. It writes one study-owned `runs.db` per study, the original archived discovery evidence, and a conventional report figure for each study.

```bash
python -m vivarium_workbench.lib.recorded_investigation bundle.json.gz native-workspace
vwb serve --workspace native-workspace
vwb mcp --workspace native-workspace
vivarium-workbench-publish --workspace native-workspace --out site --relative
```

Call `orient` to detect `recorded_snapshot`. Then `list_investigations` → `investigation_detail` → `study_results` → `fetch_results(run_id)` / `fetch_frames(run_id, field)`. `discovery_status` exposes **recorded** evidence, not a fresh engine closure. Imported runs are not runnable or resumable through the native adapter yet; do not use a synthetic rerun as evidence. A one-frame field result is a snapshot, not a trajectory. The original binary snapshots may be retained externally; previews are explicitly labeled.

For a remote MCP App, viva-mcp can opt into an operator-approved public recorded workspace. See its README; no private/live workspace should be exposed by that public provider.

### Native experiment-plan extension

The archived read paths now delegate to `viva_core.recorded_investigation` (also used by viva-mcp); the Workbench remains the importer/publisher. The normal live MCP connector still uses the local executor. An explicitly trusted host may bind an executor with the optional `execute_experiment_plan(workspace, planned)` method (via `viva_core.executor` or `build_mcp(..., experiment_executor=...)`). Only that live connector advertises and registers the plan tool; archived snapshots never run. The canonical Discovery Engine planner version is required. The model-specific provider owns native compilation, readout, and artifact durability, and is not loaded from MCP request data.
