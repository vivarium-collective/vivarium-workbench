"""Load enabled plugins into a FastAPI app and serve their UI manifest.

The only runtime hook core needs: :func:`load_plugins(app, ws_root)` at startup.
Everything a plugin contributes is namespaced by its ``name`` and each plugin's load
is isolated — one plugin failing never aborts startup or the others.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Mapping, Optional

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from vivarium_workbench.plugins.base import (
    WORKBENCH_PLUGIN_API_VERSION,
    PluginContributions,
    PluginRegistry,
    WorkbenchPlugin,
)
from vivarium_workbench.plugins.discovery import (
    BUILTIN_PLUGIN_NAMES,
    discover_plugins,
    enabled_plugin_names,
    select_enabled,
)

log = logging.getLogger(__name__)

_MANIFEST_ROUTE = "/api/plugins/manifest"
#: a plugin name namespaces its routes (/api/plugins/<name>) and assets (/plugins/<name>),
#: so it must be url-safe — lowercase alnum with - or _, no slashes or dots.
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _manifest_entry(c: PluginContributions) -> dict:
    """UI manifest for one plugin: {name, css, js, panels, viewer_rows, capabilities}, asset
    paths rewritten to ``/plugins/<name>/<rel>``. A missing/invalid manifest yields empty lists.

    ``viewer_rows`` (bool): when true the client renders one flat rail row per viewer the
    plugin's ``/viewers`` route returns (content-driven), instead of this plugin's static
    panels — the Explore-tools-as-plugins surface. Off by default."""
    base = {"name": c.name, "css": [], "js": [], "panels": [], "viewer_rows": False,
            "capabilities": list(c.capabilities)}
    if not c.ui_manifest or not c.ui_manifest.exists():
        if c.ui_manifest:
            log.warning("plugin %r: UI manifest %s not found; UI skipped", c.name, c.ui_manifest)
        return base
    try:
        data = json.loads(c.ui_manifest.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        log.warning("plugin %r: UI manifest invalid (%s); UI skipped", c.name, exc)
        return base
    pfx = f"/plugins/{c.name}/"
    base["css"] = [pfx + str(x).lstrip("/") for x in data.get("css", []) or []]
    base["js"] = [pfx + str(x).lstrip("/") for x in data.get("js", []) or []]
    base["panels"] = list(data.get("panels", []) or [])
    base["viewer_rows"] = bool(data.get("viewer_rows", False))
    return base


def _record_capabilities(app: FastAPI, contribs: list) -> None:
    """Record ``{plugin_name: capabilities}`` on app.state for ``plugins.access.plugin_access``."""
    app.state.plugin_capabilities = {c.name: list(c.capabilities) for c in contribs}


def build_manifest(contribs: list[PluginContributions]) -> list[dict]:
    """The payload served at ``/api/plugins/manifest`` (enabled plugins only)."""
    return [_manifest_entry(c) for c in contribs]


def _ensure_manifest_route(app: FastAPI) -> None:
    if any(getattr(r, "path", None) == _MANIFEST_ROUTE for r in app.router.routes):
        return

    def plugins_manifest() -> list[dict]:
        return build_manifest(getattr(app.state, "plugin_contribs", []))

    app.add_api_route(_MANIFEST_ROUTE, plugins_manifest, methods=["GET"])


def _wire(app: FastAPI, c: PluginContributions) -> None:
    # Flatten each plugin route onto the app (as providers are), NOT app.include_router:
    # from FastAPI >= 0.138 include_router adds a lazy ``_IncludedRouter`` with no ``.path``
    # that hides the plugin's routes from ``app.router.routes`` — so the read-only filter
    # would keep every (even mutating) plugin route, and the AI route scan crashes on the
    # missing ``.path``. See ``api.app._add_route_like``.
    from vivarium_workbench.api.app import _add_route_like

    prefix = f"/api/plugins/{c.name}"
    for router in c.routers:
        for route in router.routes:
            _add_route_like(app, route, c.name, prefix=prefix)
    if c.static_dir:
        if c.static_dir.is_dir():
            app.mount(f"/plugins/{c.name}", StaticFiles(directory=str(c.static_dir)), name=f"plugin-{c.name}")
        else:
            log.warning("plugin %r: static dir %s missing; assets skipped", c.name, c.static_dir)


def load_plugins(
    app: FastAPI,
    ws_root: Optional[Path],
    *,
    discovered: Optional[list[WorkbenchPlugin]] = None,
    env: Optional[Mapping[str, str]] = None,
) -> list[PluginContributions]:
    """Discover, gate by the enabled set, register + wire each — fail-soft."""
    plugins = discover_plugins(env) if discovered is None else list(discovered)
    # Built-in plugins are exempt from the enabled-filter: they replace core behavior, so
    # they load for every workspace without a ``plugins:`` opt-in. (They only appear in
    # ``plugins`` when ``discover_plugins`` added them — an explicit ``discovered=`` list
    # from a test is left untouched.)
    names = enabled_plugin_names(ws_root, env) | BUILTIN_PLUGIN_NAMES
    enabled = select_enabled(plugins, names)

    contribs: list[PluginContributions] = list(getattr(app.state, "plugin_contribs", []))
    for p in enabled:
        try:
            if not _NAME_RE.match(p.name or ""):
                log.warning(
                    "plugin name %r is not url-safe ([a-z0-9][a-z0-9_-]*); skipping", p.name
                )
                continue
            if p.api_version != WORKBENCH_PLUGIN_API_VERSION:
                log.warning(
                    "plugin %r targets API v%s (core v%s); skipping",
                    p.name, p.api_version, WORKBENCH_PLUGIN_API_VERSION,
                )
                continue
            reg = PluginRegistry(p)
            p.register(reg)
            c = reg.contributions()
            _wire(app, c)
            contribs.append(c)
            log.info("loaded plugin %r", p.name)
        except Exception as exc:  # noqa: BLE001 - fail-soft: isolate one plugin's failure
            log.warning("plugin %r failed to load: %s", getattr(p, "name", p), exc)

    app.state.plugin_contribs = contribs
    # Union of plugin-declared AI exclusions, namespaced to each plugin's API base, for
    # ai_tools.excluded_paths to honor (so a plugin can hide its own sensitive routes).
    plugin_excl: set[str] = set()
    for c in contribs:
        for rel in getattr(c, "ai_excluded", None) or []:
            plugin_excl.add(f"/api/plugins/{c.name}" + rel)
    app.state.plugin_ai_excluded = frozenset(plugin_excl)
    _record_capabilities(app, contribs)
    _ensure_manifest_route(app)
    return contribs
