# Workbench plugins

A plugin adds namespaced extensions to the workbench — a backend router, a rail
panel/page, a workspace-data folder, and skills — **without editing core**. Plugins
are in-process Python packages, discovered via an entry-point, and run only when
**opted in**. Design: [`docs/superpowers/specs/2026-11-23-workbench-plugin-system-design.md`](superpowers/specs/2026-11-23-workbench-plugin-system-design.md).
Where plugins live, naming, and the known-plugins list: [plugins-registry.md](plugins-registry.md).

## Quick start

Scaffold a runnable plugin — router, a dockable panel, a test, and a README — in one
command, then iterate:

```bash
vwb new-plugin my-feature            # writes ./viva-my-feature/
cd viva-my-feature
pip install -e ".[dev]" && pytest    # the generated plugin already passes its own test
```

Enable it for a workspace (add `plugins: [my-feature]` to its `workspace.yaml`),
serve, and the **My Feature** panel appears in the left rail calling its `/ping`
route. Then edit `viva_my_feature/api.py` (routes) and `static/panel.js` (panel).
The sections below explain each part the scaffold generated.

## Anatomy

A plugin is its own pip-installable package that declares one entry-point:

```toml
# viva-knowledge-layer/pyproject.toml
[project.entry-points."vivarium_workbench.plugins"]
knowledge-layer = "viva_knowledge_layer.plugin:KnowledgeLayerPlugin"
```

```python
# viva_knowledge_layer/plugin.py
from fastapi import APIRouter
from vivarium_workbench.plugins import WorkbenchPlugin

router = APIRouter()

@router.get("/claims")          # served at /api/plugins/knowledge-layer/claims
def claims():
    ...

class KnowledgeLayerPlugin(WorkbenchPlugin):
    name = "knowledge-layer"    # url-safe; namespaces everything the plugin adds

    def register(self, reg):
        reg.api_router(router)              # → /api/plugins/<name>/*
        reg.static_dir("static")           # → /plugins/<name>/*
        reg.ui("static/plugin.json")       # panels + assets to load (below)
        reg.workspace_store("mira")        # a <workspace>/mira/ folder the plugin owns
        reg.skills("skills")               # a skills/ dir surfaced to the agent
```

All `register` paths are relative to the plugin package directory.

## The UI manifest (`plugin.json`)

Declares the CSS/JS to load (relative to the static dir, served under
`/plugins/<name>/`) and the dockable panels to add to the left rail:

```json
{
  "css": ["knowledge.css"],
  "js": ["knowledge.js"],
  "panels": [
    { "id": "knowledge-graph", "title": "Graph", "icon": "graph",
      "group": "Knowledge", "side": "left", "entry": "KnowledgeGraphPanel" }
  ]
}
```

`entry` is the name of a global function the plugin's JS defines; the loader calls
it with a **panel context** (looked up lazily, so script-load order doesn't matter):

```js
window.KnowledgeGraphPanel = function (ctx) {
  // ctx.el      the panel body element to render into
  // ctx.name    the plugin name ("knowledge-layer")
  // ctx.base    static asset base  ("/plugins/knowledge-layer/")
  // ctx.apiBase API base           ("/api/plugins/knowledge-layer")
  // ctx.api(path, opts) -> Promise<json>   fetch under apiBase
  // ctx.host    stable host hooks (never reach for window globals):
  //   ctx.host.dock               the shared VivPanelDock engine
  //   ctx.host.refreshViews(slug) ask the workbench to refresh its views after
  //                               your plugin changed workspace data
  ctx.api('/knowledge/graph').then(function (d) { ctx.el.innerHTML = render(d); });
};
```

So a plugin never hardcodes its own namespace — `ctx.api('/knowledge/graph')` resolves
to `/api/plugins/knowledge-layer/knowledge/graph`. Panels dock/drag/resize via the
shared `VivPanelDock`, exactly like core panels. A missing or invalid manifest disables
the plugin's **UI only** — its API still loads.

### Panel `icon`

Set a panel's `icon` to whichever form is easiest — the rail resolves all of them and
sizes the result to match the core rail icons:

| Form | Example | Notes |
|------|---------|-------|
| Built-in name | `"icon": "chart"` | `graph`, `doc`, `board`, `database`, `chart`, `flask`, `box`, `window`, `page`, `play`, `link`, plus the viewer glyphs `body`, `network`, `molecule`, `pathway`, `cell`, `library`, `notebook` |
| Emoji / short glyph | `"icon": "🧩"` | any 1–3 character string, rendered as text |
| Asset in your static dir | `"icon": "icons/parsimony.svg"` | resolved against `/plugins/<name>/`; `.svg`/`.png`/`.webp`/`.jpg`/`.gif`/`.ico`, rendered as `<img>` |
| Absolute / remote URL | `"icon": "https://…/logo.png"` | used verbatim |
| Inline SVG | `"icon": "<svg viewBox='0 0 24 24'>…</svg>"` | used verbatim (your plugin is already trusted code) |

An unknown name or a missing `icon` falls back to a neutral dot — it never breaks the rail.

### Panel `mode`

A panel's `mode` picks the surface it occupies. Default is `dock`.

| mode | Surface | Panel fields |
|------|---------|--------------|
| `dock` (default) | A dockable/drag/resize inset panel via the shared `VivPanelDock`, like the core panels. | `entry` |
| `page` | Owns the **main content area**, like the core Search / Investigate pages. The rail item is a nav link; your `entry` renders into the page body and re-renders on context change. The page is hash-routed at `#plugin-<id>`. | `entry` |
| `window` | Opens a URL in a **new browser tab** — no in-app panel. Use for an external/standalone viewer. | `route` (preferred) or `url` |

For `window` mode the URL is **context-aware**: declare `route` and the loader
calls that plugin API path with the current study/run (via `ctx.api`, so it is
appended automatically) and opens the `url` (or `href`) field of the JSON it
returns. A static `url` is the fallback when no per-context lookup is needed.

```json
{ "id": "parsimony", "title": "Parsimony viewer", "icon": "chart",
  "group": "Extensions", "mode": "window", "route": "/viewer-url" }
```

```python
@router.get("/viewer-url")
def viewer_url(request: Request) -> dict:
    run = request.query_params.get("run")
    return {"url": f"https://viewer.example.org/parsimony?run={run}"}
```

## Enabling a plugin (opt-in, default off)

A plugin runs only when **installed AND enabled**. Enable it per workspace:

```yaml
# <workspace>/workspace.yaml
plugins: [knowledge-layer]
```

or for a whole deployment:

```bash
export VIVARIUM_WORKBENCH_PLUGINS=knowledge-layer,other-plugin
```

**Dev shortcut** — load an un-installed plugin straight from a checkout (no
entry-point, no reinstall) while iterating:

```bash
export VIVARIUM_WORKBENCH_PLUGIN_MODULES=viva_knowledge_layer.plugin:KnowledgeLayerPlugin
export VIVARIUM_WORKBENCH_PLUGINS=knowledge-layer
```

## Author obligations

- **Namespacing is automatic and enforced** — routes under `/api/plugins/<name>`,
  assets under `/plugins/<name>`. A plugin can't shadow a core route or panel.
- **Mutating routes** (`POST`/`DELETE`) must honor the CSRF/origin guard — use
  `vivarium_workbench.lib.csrf` the same way core routes do.
- **Any request value used as a path** must go through
  `vivarium_workbench.lib.path_safety` (`plain_name` / `resolve_inside`);
  `tests/test_traversal_sweep.py` walks the OpenAPI schema and will fail a plugin
  route that lets a path escape the workspace.
- **Workspace folders** resolve through the plugin's declared `workspace_store`
  name; create the folder lazily on first write (never require a template change).
- **Fail-soft:** a plugin that raises during load is logged and skipped — it never
  breaks startup or other plugins. Keep your `register` and import side effects
  cheap and defensive.

## Trust model

v1 plugins run **in-process** and are trusted (collaborator-authored). There is no
sandbox; a plugin has the same access as core. Install only plugins you trust.
