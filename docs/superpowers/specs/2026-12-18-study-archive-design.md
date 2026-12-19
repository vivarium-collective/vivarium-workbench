# Study archive via membership visibility — design

**Date:** 2026-12-18
**Scope:** vivarium-workbench · Project B of two (A = execution history / reference-selector, next)
**Context:** Realizes the **03 Curate** (visibility slice) of *Vivarium / Workbench Design Proposal 0.1* ("Studies that survive model changes", 18 Dec 2026).

## Intent & why

Dead-end studies that did not lead anywhere clutter the displayed per-investigation
knowledge graph and active views. Let a user **archive a study within an
investigation** so it drops out of that investigation's main list and graph, while
staying fully retrievable. Archiving is reversible and never deletes. A study shared
by two investigations can be archived in one and stay active in the other.

This is the smaller, self-contained half of a two-project effort. The companion
project (A) adds append-only execution history and a per-investigation *reference*
execution selector; B deliberately lays the membership record that A will ride on.

## Goals

- Per-**membership** (investigation↔study pair) **`visibility: active | archived`**.
- Archived members **hidden by default** from that investigation's graph + active-study listings.
- A **"Show archived"** toggle reveals them in place (greyed), keeping graph context.
- **Archive / Restore** actions; Restore returns the member to its prior position.
- Hides, never deletes: `study.yaml`, `runs.db`, the membership entry, and all history stay.
- State is git-versioned (lives in `investigation.yaml`) and travels to the published read-only bundle.

## Non-goals / anti-goals

- Not a study-global flag — a shared study must archive per-investigation.
- Not moving or deleting any study or run data (anti-goal: data loss or path churn).
- Not execution history / reference-selection — that is Project A (we only *reserve* the field; see Decided).
- Not investigation-level lifecycle (active / closed / archived already exists at the investigation level).

## Constraints

- Membership lives in `investigation.yaml` (`studies:` / `members:` list), normalized by
  `lib/investigation_members.py` (`investigation_member_slugs`, `member_slug`) — which
  **already** accepts both bare-slug strings and `{study|slug|name: ...}` dict entries.
- The displayed graph is built by `lib/investigation_graph_views.build_investigation_graph(inv_slug)`
  → `static/aig-graph.js`; active-study listings come via `lib/simulations_index` /
  `lib/investigation_status`.
- Dashboard writes to the workspace and commits authoring edits to its git branch.
- Must degrade gracefully in the published static bundle (no live backend).
- The canonical investigation schema ships from **viva-template** — new optional
  entry fields may need declaring; verify validation strictness in the plan.

## Approaches

- **Picked — membership visibility.** Enrich each membership entry from a bare slug to
  `{study: <slug>, visibility: active|archived, archived_at?, archive_reason?, order?, role?}`.
  Bare strings keep meaning `visibility: active` (backward-compatible; `member_slug()`
  already resolves both shapes). Add one filter helper,
  `visible_member_slugs(spec, *, include_archived=False)`, as the single source of truth;
  display builders call it and a frontend toggle flips `include_archived`.
  Correct for shared studies, reversible, no path/run-DB churn, and the same record
  becomes the home for Project A's reference-execution selection.
- *Rejected — study.yaml global flag.* Wrong for shared studies (hides everywhere);
  does not scope per-investigation, which the proposal makes an acceptance check.
- *Rejected — physical directory move.* Breaks run-DB paths (`studies/<slug>/runs.db`),
  reports and publish; hard to restore. Overkill for a display concern.
- *Dropped — frontend-only hide.* Not durable, would not persist or reach the published bundle.

## Decided (the hows)

- New mutation builders `archive_member` / `restore_member(inv_slug, study_slug)` in
  `lib/metadata_mutations.py`, plus two POST endpoints; commit to the workspace git
  branch like other authoring edits.
- Default-hide enforced at the **backend** (graph builder + active listings, via
  `visible_member_slugs`); `include_archived` plumbed through to the frontend toggle.
- Archived nodes are shown **greyed** in `aig-graph.js` when the toggle is on.
- Same default-hide + toggle behavior in the published read-only bundle.
- **Reserve** a `reference_execution` key on the membership entry for Project A
  (not implemented here) so A rides this same record.
- `archived_at` (ISO timestamp) and an optional short `archive_reason` recorded on the
  entry for the "look back" view.

## Acceptance checks (from the proposal's 03 Curate)

- Archiving a shared study in one investigation leaves the other investigation unchanged.
- Restore preserves the member's prior position.
- Archived members are hidden from the graph + listings by default; the toggle reveals them (greyed).
- Archiving never deletes; archive → restore round-trips `investigation.yaml` cleanly.

## What's left to the builder

- Exact filter call sites (graph builder + each active listing) and `include_archived` plumbing to the frontend.
- `visible_member_slugs` helper + the two mutation builders / endpoints; tolerant parse of string & dict entries.
- UI: Archive / Restore affordance on the study row / detail; the "Show archived" toggle; greyed-node styling.
- viva-template: declare the optional membership-entry fields in the investigation schema; confirm validation strictness.
- Tests: membership round-trip, per-investigation isolation (shared study), default-hidden in graph + listings,
  toggle reveals, restore-position, and published-bundle behavior.
