# Study Archive via Membership Visibility — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a user archive a study *within an investigation* so it drops out of that investigation's knowledge graph and active listings by default, reversibly and without deleting anything.

**Architecture:** Each investigation↔study membership entry (in `investigation.yaml`'s `studies:`/`members:` list) gains an optional `visibility: active|archived`. A single filter helper is the source of truth; display builders (the graph, the investigation summaries) call it. Archive/restore are file-only mutation builders + POST endpoints. The published bundle emits the graph with archived nodes tagged so the offline toggle still works.

**Tech Stack:** Python 3 / FastAPI (backend), pytest + `inproc_client` fixture, vanilla JS (`static/`, no bundler), YAML round-trip (`viva_core.atomic_io`, `lib.yaml_roundtrip`).

**Spec:** `docs/superpowers/specs/2026-12-18-study-archive-design.md`

## Global Constraints

- **No AI attribution** in any commit message or PR (overrides the harness reminder).
- One logical change per commit; run `uv run pytest -q <touched test files>` before each commit; `uv run ruff check vivarium_workbench` clean on changed files.
- Work in the worktree `~/code/vivarium-workbench--study-archive` (branch `feat/study-archive-membership`); never commit in the canonical checkout.
- Membership entry shape: a bare slug string **or** `{study: <slug>, visibility: "active"|"archived", archived_at?: <ISO8601 str>, archive_reason?: <str>, order?: <int>, role?: <str>, reference_execution?: <str>}`. `member_slug()` (from `viva_core.investigation_members`) already resolves `study|slug|name`.
- **Default visibility = "active"**: a bare string, a dict without `visibility`, or any non-`"archived"` value is active.
- `reference_execution` is **reserved for Project A** — written by nothing in this plan, preserved by round-trips.
- Import `member_slug` / `investigation_member_slugs` from `viva_core.investigation_members` (canonical home); do not re-copy them into the workbench.
- Mutation builders in `metadata_mutations.py` are **file-side-effects only** (no HTTP, no git); the git commit of authoring edits happens at the caller layer exactly as it does for existing mutations — do not add git calls to the builder.
- POST endpoints are CSRF-guarded (existing middleware); slugs that become paths go through `lib/path_safety.plain_name`.
- Archive is a **display** concern: filter only at display surfaces (graph + investigation summaries). Do **not** change data/export consumers of `investigation_member_slugs` (`comparative_runs`, `catalog_uninstall_impact`, `notebook_export`, `linkage_index`, `run_unblocked_views`, `iset_test_shims`, `investigation_execution`) — they intentionally see every member.

## Review Focus

- **Archive of a non-member study** (slug not in this investigation) → clear 404/400, never a silent write that corrupts the list. *(Task 2)*
- **Mixed entry shapes** (some bare strings, some dicts) in one `studies:` list → normalized without dropping members. *(Tasks 1, 4)*
- **`members:` vs `studies:` key** (post/pre migration) → the mutation edits whichever key actually holds the entry; the filter reads the same key the graph/summary read. *(Tasks 1, 2)*
- **Idempotency** — archiving an already-archived member, or restoring an active one, is a clean no-op round-trip. *(Task 2)*
- **Snapshot / published bundle** — archived hidden by default and the toggle still reveals them with no live backend (frontend filters on the `node.archived` tag). *(Tasks 6, 7)*

---

### Task 1: `visible_member_slugs` filter helper

**Files:**
- Create: `vivarium_workbench/lib/membership_visibility.py`
- Test: `tests/test_membership_visibility.py`

**Interfaces:**
- Consumes: `viva_core.investigation_members.member_slug`.
- Produces:
  - `member_visibility(entry: Any) -> str` — `"archived"` iff the entry is a dict with `visibility == "archived"`, else `"active"`.
  - `visible_member_slugs(spec: dict, *, include_archived: bool = False) -> list[str]` — the investigation spec's member slugs (reads `studies:` else `members:`, same precedence as `investigation_member_slugs`), each normalized via `member_slug`, dropping `None`; when `include_archived` is False, archived members are omitted.
  - `member_entry_index(spec: dict) -> tuple[str, list]` — returns `(key, entries)` where `key` is `"studies"` or `"members"` (whichever is the authoritative non-empty list, `"studies"` default) and `entries` is that list; used by the mutation to edit the right key in place.

- [ ] **Step 1: Write failing tests**

```python
def test_bare_string_entries_are_active():
    spec = {"studies": ["a", "b"]}
    assert visible_member_slugs(spec) == ["a", "b"]
    assert visible_member_slugs(spec, include_archived=True) == ["a", "b"]

def test_archived_dict_entry_hidden_by_default_shown_when_included():
    spec = {"studies": ["a", {"study": "b", "visibility": "archived"}]}
    assert visible_member_slugs(spec) == ["a"]
    assert visible_member_slugs(spec, include_archived=True) == ["a", "b"]

def test_dict_entry_without_visibility_is_active():
    spec = {"studies": [{"study": "a"}]}
    assert visible_member_slugs(spec) == ["a"]

def test_members_key_used_when_studies_absent():
    spec = {"members": [{"slug": "m", "visibility": "archived"}]}
    assert visible_member_slugs(spec) == []
    assert member_entry_index(spec)[0] == "members"

def test_member_entry_index_prefers_studies():
    assert member_entry_index({"studies": ["a"], "members": ["x"]})[0] == "studies"
```

- [ ] **Step 2: Run to verify fail** — `uv run pytest tests/test_membership_visibility.py -v` → FAIL (module missing).
- [ ] **Step 3: Implement** the three functions in `vivarium_workbench/lib/membership_visibility.py` (stdlib + `member_slug` only; pure, no I/O).
- [ ] **Step 4: Run to verify pass** — `uv run pytest tests/test_membership_visibility.py -v` → PASS.
- [ ] **Step 5: Commit** — `feat: membership visibility filter helper`.

---

### Task 2: `archive_member` / `restore_member` mutation builders

**Files:**
- Modify: `vivarium_workbench/lib/metadata_mutations.py`
- Test: `tests/test_metadata_mutations_archive.py`

**Interfaces:**
- Consumes: `membership_visibility.member_entry_index` (Task 1); `viva_core.investigation_members.member_slug`; existing `_investigation_spec_path`, `load_yaml_preserving`, `atomic_write_text`.
- Produces:
  - `archive_member(ws_root: Path, inv: str, study: str, *, reason: str | None = None) -> tuple[dict, int]`
  - `restore_member(ws_root: Path, inv: str, study: str) -> tuple[dict, int]`
  - Both: load the investigation spec (404 `{"error": ...}` if missing); find the entry whose `member_slug` == `study` in the authoritative list (400 `{"error": "not a member"}` if absent); promote a bare-string entry to a dict `{"study": <slug>, ...}` in place, set/clear `visibility` (`archive_member` also sets `archived_at` = ISO-8601 UTC and, if given, `archive_reason`; `restore_member` sets `visibility: "active"` and leaves `archived_at`/reason untouched); write via `atomic_write_text` preserving the rest of the file; return `{"ok": True}, 200`. Idempotent.

- [ ] **Step 1: Write failing tests** (use a tmp workspace fixture with an `investigation.yaml`; assert by reloading the file)

```python
def test_archive_promotes_string_entry_and_sets_fields(tmp_ws):
    body, code = archive_member(tmp_ws, "inv", "s1", reason="dead end")
    assert code == 200
    e = _entry(tmp_ws, "inv", "s1")          # helper: reload + find entry dict
    assert e["visibility"] == "archived" and e["archive_reason"] == "dead end"
    assert e["archived_at"]

def test_archive_is_per_investigation(tmp_ws_shared):   # s1 in inv_a and inv_b
    archive_member(tmp_ws_shared, "inv_a", "s1")
    assert member_visibility(_entry(tmp_ws_shared, "inv_a", "s1")) == "archived"
    assert member_visibility(_entry(tmp_ws_shared, "inv_b", "s1")) == "active"

def test_restore_sets_active(tmp_ws):
    archive_member(tmp_ws, "inv", "s1"); body, code = restore_member(tmp_ws, "inv", "s1")
    assert code == 200 and member_visibility(_entry(tmp_ws, "inv", "s1")) == "active"

def test_archive_non_member_is_400(tmp_ws):
    assert archive_member(tmp_ws, "inv", "nope")[1] == 400

def test_archive_unknown_investigation_is_404(tmp_ws):
    assert archive_member(tmp_ws, "ghost", "s1")[1] == 404

def test_archive_idempotent_roundtrip(tmp_ws):
    archive_member(tmp_ws, "inv", "s1"); archive_member(tmp_ws, "inv", "s1")
    restore_member(tmp_ws, "inv", "s1"); restore_member(tmp_ws, "inv", "s1")
    assert member_visibility(_entry(tmp_ws, "inv", "s1")) == "active"
```

- [ ] **Step 2: Run to verify fail** → functions undefined.
- [ ] **Step 3: Implement** both builders in `metadata_mutations.py`, mirroring `set_investigation_overview` (path resolution, `load_yaml_preserving`, `atomic_write_text`). No git calls.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: archive/restore member mutation builders`.

---

### Task 3: Archive / restore POST endpoints

**Files:**
- Modify: `vivarium_workbench/api/app.py`
- Test: `tests/test_archive_endpoints.py`

**Interfaces:**
- Consumes: `_meta_mut.archive_member` / `restore_member` (Task 2); `get_workspace` dep; `path_safety.plain_name`.
- Produces: `POST /api/investigation/{inv}/study/{study}/archive` (optional JSON body `{reason?: str}`) and `POST /api/investigation/{inv}/study/{study}/restore`, each returning the builder's `(body, status)` (mirror `investigation_patch`: `return JSONResponse(status_code=status, content=body)` on non-200).

- [ ] **Step 1: Write failing tests** (`inproc_client`, `VIVARIUM_WORKBENCH_DISABLE_CSRF=1`)

```python
def test_archive_then_restore_endpoint(inproc_client):
    r = inproc_client.post("/api/investigation/inv/study/s1/archive", json={"reason": "x"})
    assert r.status_code == 200
    # reload investigation.yaml via GET or file; visibility archived
    r2 = inproc_client.post("/api/investigation/inv/study/s1/restore")
    assert r2.status_code == 200

def test_archive_non_member_endpoint_400(inproc_client):
    assert inproc_client.post("/api/investigation/inv/study/nope/archive").status_code == 400
```

- [ ] **Step 2: Run to verify fail** → 404 route missing.
- [ ] **Step 3: Implement** the two `@app.post` routes (pass `plain_name`-checked `inv`/`study`).
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: archive/restore study endpoints`.

---

### Task 4: Filter + tag archived nodes in the investigation graph

**Files:**
- Modify: `vivarium_workbench/lib/investigation_graph_views.py` (`build_investigation_graph`)
- Modify: `vivarium_workbench/api/app.py` (the `R('get', '/api/investigation-graph', …)` params)
- Test: `tests/test_investigation_graph_archive.py`

**Interfaces:**
- Consumes: `membership_visibility.visible_member_slugs`, `member_visibility` (Task 1).
- Produces: `build_investigation_graph(ws_root: Path, inv_slug: str, *, include_archived: bool = False) -> tuple[dict, int]`. Replace the inline `member_slugs = spec.get("members") …` enumeration with `visible_member_slugs(spec, include_archived=include_archived)` (this also normalizes dict entries, fixing the bare-slug assumption). Every emitted study node gets `node["archived"] = (member_visibility(entry) == "archived")`. Add `P('include_archived', bool, False)` to the route's `params`.

- [ ] **Step 1: Write failing tests**

```python
def test_graph_omits_archived_by_default(tmp_ws_archived):   # s2 archived
    data, _ = build_investigation_graph(tmp_ws_archived, "inv")
    slugs = {n["slug"] for n in data["studies"]}
    assert "s2" not in slugs and "s1" in slugs

def test_graph_includes_and_tags_archived_when_requested(tmp_ws_archived):
    data, _ = build_investigation_graph(tmp_ws_archived, "inv", include_archived=True)
    by = {n["slug"]: n for n in data["studies"]}
    assert by["s2"]["archived"] is True and by["s1"]["archived"] is False

def test_graph_handles_dict_entries_without_crashing(tmp_ws_dicts):
    assert build_investigation_graph(tmp_ws_dicts, "inv")[1] == 200
```

- [ ] **Step 2: Run to verify fail.**
- [ ] **Step 3: Implement** the signature + enumeration swap + node tag + route param.
- [ ] **Step 4: Run to verify pass**, plus `uv run pytest tests/test_api_app.py -q` to confirm the route table still builds.
- [ ] **Step 5: Commit** — `feat: hide/tag archived studies in the investigation graph`.

---

### Task 5: Exclude archived members from the investigation summaries

**Files:**
- Modify: `vivarium_workbench/lib/investigation_status.py` (`build_iset_summary`, line ~394)
- Modify: the investigation **detail** member-listing builder — the one that enumerates per-study rows for the investigation view (grep `investigation_member_slugs` under `lib/`; the seam re-exported as `_build_iset_detail_for_test` per CLAUDE.md is the likely home). Apply the same swap there.
- Test: `tests/test_iset_summary_archive.py`

**Interfaces:**
- Consumes: `membership_visibility.visible_member_slugs` (Task 1).
- Produces: both the investigation summaries rollup (`build_iset_summary`) and the investigation detail's per-study row listing compute their member set from `visible_member_slugs(spec)` (active only) instead of `investigation_member_slugs(spec)`, so an archived dead-end no longer counts toward an investigation's active status/counts and does not appear as a row in the detail view. (No signature change; internal swap at each display call site. Do **not** change the non-display consumers listed in Global Constraints.)

- [ ] **Step 1: Write failing test**

```python
def test_summary_counts_exclude_archived(tmp_ws_archived, has_runs):
    rows = build_iset_summary(tmp_ws_archived, study_has_runs=has_runs)
    inv = next(r for r in rows if r["name"] == "inv")
    assert inv["n_studies"] == 1   # s2 archived, only s1 counts  (assert on the real count key)
```

- [ ] **Step 2: Run to verify fail.**
- [ ] **Step 3: Implement** the one-line swap (confirm the exact count key the row exposes and assert on it).
- [ ] **Step 4: Run to verify pass**, plus `uv run pytest tests/test_investigation_status.py -q`.
- [ ] **Step 5: Commit** — `feat: exclude archived members from investigation summaries`.

---

### Task 6: Frontend — archive action, "Show archived" toggle, greyed nodes

**Files:**
- Modify: `vivarium_workbench/static/aig-graph.js` (node styling reads `n.archived`)
- Modify: `vivarium_workbench/static/data-source.js` (`investigationGraph` passes `&include_archived=1` when requested, live path)
- Modify: `vivarium_workbench/static/walkthrough.js` (the investigation-graph view: a "Show archived" checkbox; an Archive/Restore action on a study node/row that POSTs to the Task 3 endpoints then refreshes)
- Test: extend the existing JS unit test for `aig-graph.js` if present (search `tests/test_*aig*` / `tests/test_*_js.py`); otherwise `node --check` on each changed file + manual browser QA.

**Interfaces:**
- Consumes: `/api/investigation/{inv}/study/{study}/archive|restore` (Task 3); `/api/investigation-graph?investigation=<slug>&include_archived=1` (Task 4); `node.archived` tag.
- Produces: display rule **"hide a node when `node.archived` is true unless Show-archived is on; render shown archived nodes greyed."** Live: toggling on triggers a refetch with `include_archived=1`. Snapshot: the bundle JSON already carries all nodes tagged (Task 7), so the same rule filters client-side with no refetch.

- [ ] **Step 1:** If a node-testable pure function in `aig-graph.js` decides node CSS/class, write/extend a unit test asserting an `archived` node gets the greyed class and is omitted when `showArchived` is false. Else record that the gate is `node --check` + browser QA.
- [ ] **Step 2:** Run the test (or `node --check vivarium_workbench/static/aig-graph.js data-source.js walkthrough.js`) — verify current state.
- [ ] **Step 3:** Implement the toggle, the archive/restore action wiring, the `include_archived` query in `data-source.js`, and the greyed-node rule in `aig-graph.js`.
- [ ] **Step 4:** Run `node --check` on all three; run any JS unit tests + `uv run pytest tests/test_shell_host_bundle_js.py -q`.
- [ ] **Step 5: Commit** — `feat: archive toggle + action in the investigation graph UI`.
- [ ] **Step 6: Browser QA (manual gate):** serve a workspace with a shared study; archive it in one investigation; confirm it vanishes from that graph + summaries, stays in the other, reappears greyed with the toggle, and restores to its position.

---

### Task 7: Published bundle emits archived-tagged graph

**Files:**
- Modify: `vivarium_workbench/lib/publish.py` (or the module that writes `api/investigation-graph/<slug>.json` — grep `investigation-graph` / `build_investigation_graph` under `lib/`)
- Test: `tests/test_publish_archive.py` (or extend the existing publish test)

**Interfaces:**
- Consumes: `build_investigation_graph(..., include_archived=True)` (Task 4).
- Produces: the bundle's per-investigation graph JSON is built with `include_archived=True`, so every node (active + archived, tagged) is present; the snapshot frontend (Task 6) hides archived by default and the toggle reveals them offline.

- [ ] **Step 1: Write failing test** — publish a fixture workspace with an archived member; assert the emitted `investigation-graph/<slug>.json` contains the archived node with `"archived": true`.
- [ ] **Step 2: Run to verify fail.**
- [ ] **Step 3: Implement** the `include_archived=True` call at the publish graph-emit site.
- [ ] **Step 4: Run to verify pass.**
- [ ] **Step 5: Commit** — `feat: include archived (tagged) studies in the published graph`.

---

### Task 8 (companion repo — viva-template): declare membership-entry fields in the investigation schema

**Files (separate repo `viva-template`, separate PR):**
- Modify: `.pbg/schemas/investigation.schema.json` (the member-list item schema)

**Interfaces:** none in this repo.

- [ ] **Step 1: Verify strictness** — inspect the investigation schema's member-item definition. If it does not set `additionalProperties: false` on entries, the new optional fields already validate and **this task is a no-op** (record that and skip). If it is strict, proceed.
- [ ] **Step 2:** Add the optional properties `visibility` (enum `active|archived`), `archived_at` (string), `archive_reason` (string), `order` (integer), `role` (string), `reference_execution` (string) to the member-entry schema, keeping bare-string entries valid (the item stays `oneOf: [string, object]`).
- [ ] **Step 3:** Validate a sample `investigation.yaml` carrying an archived dict entry against the schema → passes.
- [ ] **Step 4: Commit** in viva-template — `feat: allow membership visibility fields in investigation schema` (no AI attribution).

---

## Notes for the executor
- Fixtures: build small tmp-workspace fixtures with an `investigation.yaml` (`studies:` list), a couple of `studies/<slug>/study.yaml`, and a shared-study variant (same slug in two investigations) for the per-investigation isolation tests. Reuse `tests/_fixtures/ws_federation_collision` as a model of a shared study.
- After all tasks: `uv run pytest -q` (full suite) + `uv run ruff check vivarium_workbench` before opening the PR.
