# Plugin registry & conventions

Where workbench plugins live, how they're named and discovered, and the curated list
of known plugins. For *authoring* one, see [plugins.md](plugins.md); for the seam's
design, see [the plugin-system spec](superpowers/specs/2026-11-23-workbench-plugin-system-design.md).

> **Plugins vs. the Marketplace.** The **Marketplace** tab federates *workspace
> content* — studies, composites, investigations from other repos. **Plugins** are
> *code extensions* — a router + panels + skills a package adds to the workbench
> itself. Different axes; this page is about the latter.

## Where a plugin lives

Each plugin is **its own repository**, not a directory in this one:

- **Name:** the plugin's `name` is a url-safe slug (`^[a-z0-9][a-z0-9_-]*$`) — it
  namespaces every route (`/api/plugins/<name>`) and asset (`/plugins/<name>`).
- **Repo:** `vivarium-collective/viva-<name>` (e.g. `viva-knowledge-layer`).
- **Package:** `viva_<name_with_underscores>` (e.g. `viva_knowledge_layer`).
- **Entry-point:** the package declares one `vivarium_workbench.plugins` entry-point
  keyed by the plugin name. That is the whole discovery contract — install the
  package and the workbench finds it.

`vwb new-plugin <name>` lays all of this out correctly; prefer it to copying by hand.

Keeping each plugin in its own repo is deliberate: a collaborator can iterate and
release on their own cadence, with their own issues and CI, without a PR to core —
the point of the seam. First-party features extracted into plugins later (e.g. Chat,
Cycle) follow the same convention.

## Discovery, enablement, compatibility

- **Discovered** = the package is installed (entry-point visible). **Enabled** =
  additionally listed in a workspace's `workspace.yaml` `plugins:` *or* the
  `VIVARIUM_WORKBENCH_PLUGINS` env allowlist. A plugin runs only when both — default
  off. Full rules in [plugins.md](plugins.md#enabling-a-plugin-opt-in-default-off).
- **See what's here:** `vwb plugins [--workspace DIR]` lists installed plugins and
  whether each is enabled for that workspace (`--json` for scripts).
- **API version:** each plugin pins `api_version` (see
  `vivarium_workbench.plugins.WORKBENCH_PLUGIN_API_VERSION`, currently **1**). The
  contract — `WorkbenchPlugin` / `PluginRegistry` / the panel `ctx` — is stable within
  a major api version. A plugin built for a newer version than the host provides may
  not load cleanly; bump the pin only when you adopt a new contract feature.

## Known plugins

This table is **generated from the plugin catalog** — the curated
`viva_superpowers/catalog/plugins.json` in [viva-superpowers](https://github.com/vivarium-collective/viva-superpowers),
read via `viva_superpowers.catalog.load_plugins()`. Do not hand-edit the rows.

<!-- BEGIN:known-plugins -->
<!-- generated from the plugin catalog (viva_superpowers.catalog.load_plugins) by `python -m vivarium_workbench.gen_plugins_registry` — edit the catalog, not this table -->

| Plugin | Repo | Adds | Requires | Status |
|---|---|---|---|---|
| `blueprint-studio` | [vivarium-collective/viva-multicell-blueprint-sim](https://github.com/vivarium-collective/viva-multicell-blueprint-sim) | Blueprint Studio authoring panel | — | active |
| `knowledge-layer` | [vivarium-collective/viva-knowledge-layer](https://github.com/vivarium-collective/viva-knowledge-layer) | MIRA knowledge store; Graph / Spec / Canvas / MIRA-store panels | — | active |
| `parsimony-3d` | [vivarium-collective/viva-parsimony](https://github.com/vivarium-collective/viva-parsimony) | Parsimony 3D gallery rail page (all workspace 3D packs) | `3d_pack` | active |
| `v2ecoli` | [vivarium-collective/v2ecoli](https://github.com/vivarium-collective/v2ecoli) | v2ecoli Explorer API routes (chat tools) | — | active |
<!-- END:known-plugins -->

Adding a plugin: add an entry to the catalog's `plugins.json` (one edit, picked up
by every surface that reads the catalog — this table, `vwb plugins`, viva-docs),
then regenerate this table with `python -m vivarium_workbench.gen_plugins_registry`.
CI (`pytest tests/test_gen_plugins_registry.py`) fails if the committed table drifts
from the catalog.
