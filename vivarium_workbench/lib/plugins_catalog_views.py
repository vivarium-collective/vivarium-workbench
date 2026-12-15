"""Pure builder for ``GET /api/plugins-catalog``.

The published plugin ledger (``viva_superpowers.catalog.load_plugins``) overlaid
with this workspace's per-plugin ``installed`` / ``enabled`` state
(``plugins.discovery.plugin_status``).  Returns ``(body, status)``; an unreachable
or broken ledger degrades to an empty list, never a 500.  ``load_plugins`` and
``plugin_status`` are bound at module level so tests can monkeypatch them.
"""

from __future__ import annotations

from pathlib import Path

try:
    from viva_superpowers.catalog import load_plugins
except ImportError:  # renamed to load_registry in newer viva-superpowers
    try:
        from viva_superpowers.catalog import load_registry as load_plugins
    except ImportError:  # older viva-superpowers / ledger genuinely unavailable -> empty
        def load_plugins(workspace_root=None):  # empty ledger, never a crash at import/startup
            return []

from vivarium_workbench.plugins.discovery import plugin_status


def plugins_catalog(ws_root: Path) -> tuple[dict, int]:
    try:
        ledger = list(load_plugins())
    except Exception:
        ledger = []
    try:
        state = {r["name"]: r for r in plugin_status(ws_root)}
    except Exception:
        state = {}
    plugins = []
    for entry in ledger:
        row = state.get(entry.get("name"), {})
        plugins.append({
            **entry,
            "installed": bool(row.get("installed", False)),
            "enabled": bool(row.get("enabled", False)),
        })
    return {"plugins": plugins}, 200
