# Rail Branch tab + avatar switch-only split — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a **Branch** tab to the left rail that opens the existing Source/Branch page (`#page-github`), and strip the branch/source entry points off the workspace-switcher chip so the chip is workspace-switching only (keeping the branch name as read-only info).

**Architecture:** Pure frontend change in the one shared shell (`templates/index.html.j2` + `static/workspace-picker.js`). The Branch page (`#page-github`, `data-page="github"`) already exists and is driven by `branch-source.js`; this only changes *how it is reached* — a rail nav link instead of the chip's `↗` button. Nav links route through the existing `data-page` handler (`window._switchPage`), so a new `<a data-page="github">` needs no new routing.

**Tech Stack:** Jinja2 template, vanilla JS, Python render test (pytest), Node JS test.

**Spec:** docs/superpowers/specs/2026-12-08-branch-tab-and-hub-publish-design.md

## Global Constraints

- No AI attribution in commits/PRs (overrides tool defaults).
- The chip keeps `.viv-wsp-trigger-branch` (the read-only branch label under the workspace name) — it is info, not an entry point.
- The chip's click/keyboard activation stays **switch-workspace only** (its existing behavior); do not break it.
- `#page-github` and the `#github` hash route stay working (back-compat); only the `↗` button and the in-menu "Branch settings ↗" link are removed as entry points.
- The Branch tab must behave in both expanded and collapsed rail states like the other `viv-rail-link` items (icon shows when collapsed).

## Review Focus

- **Collapsed rail:** the new Branch tab must show its icon and not overflow/clip when the rail is collapsed (same as other nav links). → Task 1 asserts the collapsed-state markup class is present.
- **Snapshot (published bundle) mode:** the rail renders in a published snapshot too; the Branch tab must appear there and route to `#page-github` (which, in snapshot mode, `branch-source.js` turns into the sibling-workspace navigator). → Task 1 test renders in the publish path.
- **Back-compat hash route:** a bookmarked `#github` must still open the page after the `↗` is gone. → Task 2 asserts the hash route is untouched.
- **No dead reference:** removing `#viv-wsp-source-btn` must also remove its JS lookup/handler so no console error fires when the chip renders. → Task 2 asserts the id is absent from both template and picker JS.

---

### Task 1: Add the Branch tab to the rail nav

**Files:**
- Modify: `vivarium_workbench/templates/index.html.j2` (nav list in the `viv-rail-group[workspace]` nav, immediately after the `#simulations` "Runs DB" link, ~line 1024 where the removed-Branch-item comment is)
- Test: `tests/test_publish.py` (reuse the existing shell/dashboard render fixture that other markup tests use)

**Interfaces:**
- Consumes: the existing nav-link markup pattern `<a href="#X" class="viv-rail-link menu-link" data-page="X"><span class="viv-rail-link-icon">…svg…</span><span class="viv-rail-link-label">…</span></a>` and the existing `#page-github` page.
- Produces: a rail link with `data-page="github"` labeled "Branch" that the existing nav handler routes to `#page-github`.

- [ ] **Step 1: Write the failing test**

In `tests/test_publish.py`, add `test_rail_has_branch_tab` using the same build-bundle-then-read-`index.html` pattern as `test_bundle_home_shell_carries_provenance` (build the bundle from `tmp_workspace` into `tmp_path`, read `(out / "index.html").read_text()`). Assert the rendered HTML has a rail nav link to the Branch page.

```python
def test_rail_has_branch_tab(tmp_workspace, tmp_path):
    out = tmp_path / "bundle"
    <build the bundle into out, as test_bundle_home_shell_carries_provenance does>
    html = (out / "index.html").read_text(encoding="utf-8")
    # a rail-link anchor pointing at the Branch page, labeled "Branch"
    assert 'data-page="github"' in html
    assert 'viv-rail-link' in html
    import re
    assert re.search(r'data-page="github"[^>]*>.*?Branch', html, re.S) \
        or re.search(r'href="#github"[^>]*class="[^"]*viv-rail-link', html)
```

- [ ] **Step 2: Run it to verify it fails**

Run: `pytest tests/test_publish.py::test_rail_has_branch_tab -x`
Expected: FAIL (no `data-page="github"` rail link yet — the page exists but has no nav item).

- [ ] **Step 3: Add the Branch nav link**

In `index.html.j2`, after the `#simulations` "Runs DB" link and before `</nav>` (the comment block at ~1024), add a `viv-rail-link menu-link` anchor with `href="#github"`, `data-page="github"`, an inline SVG icon in the `viv-rail-link-icon` span (a git-branch glyph — two nodes joined by a curved line, matching the stroke style of the neighboring icons), and label span text `Branch`. Leave the explanatory comment (update its wording to note the Branch item is back as a rail tab).

- [ ] **Step 4: Run it to verify it passes**

Run: `pytest tests/test_publish.py::test_rail_has_branch_tab -x`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add vivarium_workbench/templates/index.html.j2 tests/test_publish.py
git commit -m "Rail: add a Branch tab that opens the Source/Branch page"
```

---

### Task 2: Make the switcher chip switch-only (remove the branch entry points)

**Files:**
- Modify: `vivarium_workbench/templates/index.html.j2` (remove the `#viv-wsp-source-btn` button in the chip, ~line 884)
- Modify: `vivarium_workbench/static/workspace-picker.js` (remove the source-btn lookup + click handler ~lines 607 and 230-231; remove the in-menu "Branch settings ↗" link ~line 507)
- Test: `tests/test_publish.py` (template assertion) and `tests/js/test_workspace_picker.js` (JS assertion)

**Interfaces:**
- Consumes: the chip trigger `#viv-workspace-picker-trigger` (keeps its switch-workspace click), `.viv-wsp-trigger-branch` (kept), and the `#page-github` hash route (kept).
- Produces: a chip with no `#viv-wsp-source-btn` and no "Branch settings ↗" menu link; `workspace-picker.js` free of any `viv-wsp-source-btn` reference.

- [ ] **Step 1: Write the failing tests**

In `tests/test_publish.py`, add `test_chip_has_no_source_button`:

```python
def test_chip_has_no_source_button(tmp_workspace, tmp_path):
    out = tmp_path / "bundle"
    <build the bundle into out, as test_bundle_home_shell_carries_provenance does>
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'viv-wsp-source-btn' not in html      # the ↗ entry point is gone
    assert 'viv-wsp-trigger-branch' in html       # the read-only branch label stays
    assert 'id="page-github"' in html             # the Branch page itself still exists
```

In `tests/js/test_workspace_picker.js`, add a block that reads the picker source directly and guards against a dangling reference (the module is `require`d for the pure-helper tests; here read the file text):

```js
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(path.join(__dirname, '../../vivarium_workbench/static/workspace-picker.js'), 'utf8');
assert.ok(!src.includes('viv-wsp-source-btn'), 'source ↗ button reference removed');
```

(Back-compat for the `#github` route is covered by Task 1's Branch tab `href="#github"` and the still-present `id="page-github"` — asserted in `test_chip_has_no_source_button`. Do **not** assert `#github` inside `workspace-picker.js`; this task removes its references there.)

- [ ] **Step 2: Run them to verify they fail**

Run: `pytest tests/test_publish.py::test_chip_has_no_source_button -x` → FAIL (button still present).
Run: `node tests/js/test_workspace_picker.js` → FAIL (source-btn reference still present).

- [ ] **Step 3: Remove the entry points**

- In `index.html.j2`: delete the `<button class="viv-wsp-source-btn" id="viv-wsp-source-btn" …>↗</button>` from the chip. Keep the `.viv-wsp-trigger-branch` span and the chip trigger's switch-workspace behavior.
- In `workspace-picker.js`: remove the `viv-wsp-source-btn` `getElementById` and its click handler (the block that sets `window.location.hash = "#github"` / calls `window._switchPage("github")` *for the source button* — leave any unrelated `#github` usage intact), and remove the `'<a href="#github" class="viv-wsp-settings" …>Branch settings ↗</a>'` line from the menu markup.

- [ ] **Step 4: Run them to verify they pass + run the suites**

Run: `pytest tests/test_publish.py::test_chip_has_no_source_button -x` → PASS
Run: `node tests/js/test_workspace_picker.js` → PASS (all assertions)
Run: `pytest tests/test_publish.py` → PASS (no regression in the other shell/snapshot markup tests)

- [ ] **Step 5: Commit**

```bash
git add vivarium_workbench/templates/index.html.j2 vivarium_workbench/static/workspace-picker.js tests/test_publish.py tests/js/test_workspace_picker.js
git commit -m "Rail: chip is switch-only — drop the Source ↗ button and in-menu Branch link"
```
