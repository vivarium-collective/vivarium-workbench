# Process-as-MCP-tool layer — design

**Status:** approved (Eran, 2026-12-14) · increment 1 in build
**Goal:** expose a single process-bigraph **Process/Step** through the `viva-local`
MCP connector as a typed, contract-bearing unit an agent can *discover*, *wire*,
*call*, and *validate* — not only run as part of a whole composite.

## Why

Today MCP addresses **composites** (`run_simulation`) and **studies/investigations**,
but a Process is only *discoverable* (`list_simulators`), not callable or verifiable on
its own. A Process already carries a typed interface — its `.inputs()`/`.outputs()`
ports and (for adopters) a `ProcessContract` (`bigraph_schema.contract`). That typed
interface *is* a contract; this layer surfaces it so an agent can read it, check a
proposed wiring against it, call it, and run contract tests.

## What already exists (reuse, do not rebuild)

- **Typed-interface discovery is ~90% shipped.** `lib/component_card.build_component_card`
  returns a process's `ports` + **`ports_schema`** (inputs/outputs projected to JSON
  Schema via `core.to_json_schema`) + `config_json_schema` + `kind` + version. The
  `component_card` MCP tool already serves it.
- **Contract declaration + static audit are kept** (post Nov-15 consolidation):
  `bigraph_schema.contract.ProcessContract` (`.face` typed ports, `.conditions()`,
  `.predicates()`, `resolve_contract`), `bigraph_schema.contract_audit`
  (`completeness`, `audit_face`, `audit_contract`), and `assembly.face_conforms`
  (does a filler fit a port). `lib/process_docs._contract_for_class` resolves a
  class's `ProcessContract.to_dict()`.
- **Retired, deliberately:** runtime predicate conformance (`contract_strict`:
  pre/post/invariant at each tick). Reviving it is explicitly out of scope (option B).

## Scope decision

Validation depth = **(A) type-conformance** — inputs/outputs match the typed face,
reusing `face_conforms` / `to_json_schema` / `completeness` / `audit_face`. **Not**
(B) predicate conformance (the retired layer; deferred, revisit only if A proves thin).

## Increments

**1 (this PR) — discover + static contract test.** Two tools in a new
`lib/mcp_process.py`:
- `describe_process(process)` — `build_component_card` enriched with a `contract`
  block: `completeness` grade (0–1), declared condition kinds/count, and prose
  (summary/per-port semantics/assumptions). The full typed interface + contract in
  one `describe_process/v1` shape.
- `test_process(process)` — the **callable contract test**: static type-conformance of
  the *declared* contract — every port typed (`ports_schema` projects with no gaps),
  `audit_face` findings, `completeness` vs a floor — returning `{ok, checks[], issues[],
  completeness}`. Also exposed as a pytest generator so the contract tests are
  *available*, not ad-hoc. No execution → no initial-state seeding problem.

**2 (shipped) — call + runtime conformance.** `run_process(process, config, inputs,
interval)`: call one Process/Step once and validate its I/O against the typed face.
Reuses the existing isolated **env-worker** `_run_process` (via `cli_runs.run_process`,
extended to forward `inputs`/`interval`) — it builds the process's own package core,
resolves the class, dispatches Step `update(state)` vs Process `update(state, interval)`,
fills the ports, and degrades to `{ok: False, stage, error}` on any failure. The tool
adds the **type-conformance** check of the seeded inputs and produced outputs against the
face. Single `update()` (the atomic "call"); N-step runs stay at the composite level
(`run_simulation`). No in-process import of workspace code — execution stays isolated.

**3 — predicate conformance (B).** Deferred; only if type-conformance proves insufficient.

## Wiring

Each tool: a `tool_*(ws_root, …)` body in `lib/mcp_process.py`, an entry in
`mcp_server.TOOLS`, a `@mcp.tool()` in `build_mcp`, and a `vwb mcp call` dispatch case —
identical to the `mcp_study` tools. Pure bodies, unit-tested against the scaffolded
`pbg_smoke` workspace fixture.
