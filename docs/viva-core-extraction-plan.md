# Plan: extract `viva-core` — the reusable domain + connector core

Status: proposed · 2026-12-13

## Why

Today the MCP connector machinery (`lib/mcp_server.py` + `lib/mcp_study.py`) and the
domain logic it projects live **inside** `vivarium-workbench`, whose base dependencies
are heavy (FastAPI/uvicorn/jinja2 for serving, **playwright**+Chromium + pypdf +
latex2mathml for PDF/PNG export). So **Claude Science — and any other front-end — must
install the whole dashboard, including Chromium, just to use the connector.**

Measured (importing + exercising the connector): it genuinely loads only the **domain
core** — `bigraph-schema`, `process-bigraph`, `discovery-engine`, `numpy`/`pandas`/
`polars`/`xarray`/`zarr`, `viva-emitters` — and loads **none** of `fastapi`, `uvicorn`,
`jinja2`, `starlette`, `playwright`, `pypdf`, `latex2mathml`, `matplotlib`. An
extras-hack can't fix this cleanly: the biggest removable weight (`playwright`) is *also*
a core workbench feature (export/publish), so making it optional is partial and risky.

**The real separation is a package: `viva-core`** (name freed by renaming the Rust
engine repo → `viva-rust-core`). `viva-core` is the lean, reusable domain + connector
core; `vivarium-workbench` becomes a front-end over it; `viva-mcp` can later reuse it
too (converging the two connectors). One core, many front-ends.

```
  viva-core  (domain lib + MCP connector — lean, no FastAPI / Chromium)
     ▲                     ▲                        ▲
  vivarium-workbench   viva-mcp (hosted)      other front-ends
  (FastAPI+SPA+export)  — reuses viva-core      (notebook, CLI, …)
```

## The dependency cut-line

**`viva-core` deps (the domain core the connector actually loads):**
`bigraph-schema`, `process-bigraph`, `viva-discovery-engine`, `viva-superpowers`
(domain library — not the LLM `[chat]` parts), `viva-emitters[sqlite,xarray,parquet]`,
`numpy`, `pandas`, `polars`, `xarray`, `zarr`, `pyyaml`, `jsonschema`, `viva-workspace`,
`viva-basic-processes`, `investigation-contracts`, `viva-catalog`, `fastmcp` (the
connector's MCP server). *All lean (no browser, no web server).*

**Stays in `vivarium-workbench` (the front-end layer):**
`fastapi`, `uvicorn`, `jinja2`, `starlette` (serving), `playwright`, `pypdf`,
`latex2mathml`, `matplotlib` (export/render). Per-module checks needed for `psutil`,
`compose-api-client` (remote-run), `latex2mathml` usage.

## What moves vs what stays

**Moves to `viva-core`:**
- The connector: `lib/mcp_server.py`, `lib/mcp_study.py`, `lib/study_sections.py`, the
  CLI `vwb mcp` entry.
- The domain-lib nucleus the connector uses (~15, verified): `study_derivations`,
  `study_spec`, `study_charts`, `rigor_views`, `audit_views`, `audit_panel_views`,
  `composite_runs`, `run_index`, `explorer_data`, `cli_runs`, `scaffold_mutations`,
  `component_card`, `curated_modules`, `spatial_frames`, `env_fingerprint`,
  `study_grade`, `workspace_paths` + their transitive lean deps.

**Stays in `vivarium-workbench`:**
- `api/app.py` (the ~257 FastAPI routes), `static/` + `templates/` (the SPA),
  `publish.py` + the export/render paths (playwright/pypdf), `cli.py`'s `serve`.
  These *import* `viva-core` for the domain logic.

**The tangle to resolve:** several domain-lib modules back **both** the connector and
the HTTP routes (e.g. `study_charts`, `rigor_views` also serve `/api/study-*`). Those are
the shared domain core → they move to `viva-core`, and `api/app.py` imports them from
there. The cut-line rule: *a module goes to `viva-core` iff it has no FastAPI/jinja/
playwright dependency and the connector or a shared domain path needs it.*

## Migration mechanics (reuse the rebrand pattern)

This repo already did `pbg-* → viva-*` renames with back-compat shims; reuse that:
1. Create the `viva-core` repo (reclaim the name); `viva_core` import package; lean
   pyproject (the cut-line deps).
2. Move the connector + domain nucleus into `viva_core`; keep import paths stable where
   possible.
3. In `vivarium-workbench`, the moved `lib/<m>.py` becomes a **thin shim** re-exporting
   `from viva_core.<m> import *` (so external importers — v2ecoli/sms-ecoli/viva-superpowers,
   per the allowlist — keep working), and `vivarium-workbench` **depends on `viva-core`**.
4. `vwb mcp` moves to `viva-core` (or stays as a thin shim calling it).

## Measured closure (what actually has to move, and when)

Two import closures of the connector (`mcp_server` + `mcp_study`), measured against the
live `lib/`:

- **Mandatory (import-time) closure = 2 modules** — just the two connector files. *Every*
  `from vivarium_workbench.lib import …` in them is **lazy** (inside a function body), so
  importing the connector pulls in no other `lib/` module. **There is no dense import-time
  ball forcing a big-bang** — the migration is genuinely incremental.
- **Runtime closure = the domain layer** (dozens of modules — study_charts, rigor_views,
  audit_views, composite_runs, explorer_data, scaffold_mutations, … and their own runtime
  deps). These resolve at *call* time, so they need only be *installed*, not co-located —
  but for `viva-core` to **stand alone** (not depend back on the workbench) they must
  eventually live in `viva-core` too.

**The bootstrapping order this dictates:** a workbench `lib/<m>.py` can only become a
*shim* (re-export `from viva_core.<m>`) once the workbench **depends on** `viva-core`. So
until that one dep-add + relock, modules placed in `viva-core` are **duplicates** of the
workbench's (brief, expected migration state). Move the leaves in first, flip the
dependency once, then the root (the connector) last.

## Phasing (incremental — lazy imports make it safe; never a big-bang)

| Phase | What | Risk |
|---|---|---|
| **E1a** | Create `viva-core` + build it up with the connector's *leaf* domain modules (minimal deps, no FastAPI/jinja/playwright), **duplicated** from the workbench — deps added to `viva-core`'s pyproject per module. **DONE: repo + `study_sections`.** | low — pure leaves, no workbench dep yet |
| **E1b** | **The gate:** flip `vivarium-workbench` to depend on `viva-core` (one `[tool.uv.sources]` git pin + one relock), and convert the duplicated `lib/<m>.py` to shims re-exporting `viva_core.<m>`. | low-medium — one relock; external importers keep working via the shims |
| **E1c** | Move the connector files (`mcp_server`/`mcp_study`) + the rest of their runtime closure into `viva-core`, repointing their lazy imports from `vivarium_workbench.lib.*` to `viva_core.*`. | medium — the runtime-closure set + the shared-with-`api/app.py` modules (71 of them) |
| **E2** | `api/app.py` imports the shared domain modules from `viva-core` (via the E1b shims); tighten the import-linter boundary. | medium — watch circulars |
| **E3** | `viva-mcp` reuses `viva-core`'s connector contract (the RFC convergence) — one connector machinery, two backends. | later; depends on the convergence RFC |

## Guardrails

- **Import-linter + the plugin allowlist** (`tests/test_plugin_import_allowlist.py`)
  govern cross-package imports — extend them, don't fight them.
- **`tests/test_no_ai_deps.py`** — `viva-core` must stay AI-dep-free (no LLM SDK), same
  as the domain layer today.
- **A lean-install CI gate:** `pip install viva-core` in a **FastAPI-free, Chromium-free**
  env must import the connector and run `vwb mcp call list_studies` — the proof the
  separation holds.
- Keep the back-compat shims until external importers (v2ecoli/sms-ecoli) migrate.

## Payoff

- **Claude Science installs `viva-core`** — domain + connector, no FastAPI, no Chromium.
- **Other front-ends reuse `viva-core`** — a notebook, a CLI, a different UI.
- **The two connectors converge** — `viva-mcp` reuses the same connector machinery
  (RFC P-work), so there is one tool surface, not two.
- **`vivarium-workbench` gets smaller** — it becomes the FastAPI/SPA/export front-end
  over `viva-core`, which is the consolidation end-state.
