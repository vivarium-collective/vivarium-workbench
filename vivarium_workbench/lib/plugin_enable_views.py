"""Pure builders for ``POST /api/plugin-enable`` and ``/api/plugin-disable``.

Enabling a plugin = pip-install its package into the workspace venv + add its
slug to ``workspace.yaml`` ``plugins:``; the caller must then restart (plugin
entry points load at app startup).  Disabling only removes the slug (no
pip-uninstall).  Both return ``(body, status)``.  ``load_plugins`` and
``pip_install`` are bound at module level so tests can monkeypatch them.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

try:
    from viva_superpowers.catalog import load_plugins
except ImportError:  # older viva-superpowers without the plugin ledger: degrade to an
    def load_plugins(workspace_root=None):  # empty ledger, never a crash at import/startup
        return []

from viva_core.workspace_yaml import load_workspace, save_workspace
from vivarium_workbench.plugins.discovery import BUILTIN_PLUGIN_NAMES


def pip_install(ws_root: Path, spec: str, fallback: str | None = None) -> tuple[dict, int]:
    """Non-editable ``pip install <spec>`` into the workspace venv (uv fallback).

    The plugin catalog ships bare PyPI names for packages that currently live only
    on GitHub, so the published-name install fails to resolve.  When ``fallback`` is
    given (a ``<name>[extras] @ git+<repo>`` direct requirement built from the
    catalog's ``repo``), a failed first attempt is retried with it, so enabling such
    a plugin succeeds from git.  A double failure returns the git attempt's error
    plus a ``tried`` list of both specs.
    """
    venv_pip = ws_root / ".venv" / "bin" / "pip"
    venv_py = ws_root / ".venv" / "bin" / "python3"
    uv = shutil.which("uv")
    if venv_pip.exists():
        base = [str(venv_pip), "install"]
    elif uv and venv_py.exists():
        base = [uv, "pip", "install", "--python", str(venv_py)]
    else:
        return {"error": "neither .venv/bin/pip nor `uv` found"}, 500

    def _run(s: str) -> tuple[dict, int]:
        try:
            r = subprocess.run(base + [s], cwd=ws_root, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            return {"error": "install timed out after 300s"}, 500
        except Exception as e:  # noqa: BLE001
            return {"error": f"install error: {e}"}, 500
        log = (r.stdout + "\n" + r.stderr).strip()[-1000:]
        if r.returncode != 0:
            return {"error": "install failed", "log": log}, 500
        return {"ok": True, "log": log}, 200

    resp, status = _run(spec)
    if 200 <= status < 300 or not fallback or fallback == spec:
        return resp, status
    # The published name did not resolve; retry from the catalog's git repo.
    fresp, fstatus = _run(fallback)
    if 200 <= fstatus < 300:
        return fresp, fstatus
    fresp["tried"] = [spec, fallback]
    return fresp, fstatus


def _git_fallback_spec(pip_spec: str, repo: object, ref: object = None) -> str | None:
    """A PEP 508 ``<name>[extras] @ git+<repo>[@ref]`` requirement, or ``None``.

    Built from the catalog entry's ``repo`` URL so a plugin whose PyPI name is not
    published can still install from source.  Only ``http(s)`` repos qualify.
    """
    if not isinstance(repo, str) or not repo.startswith(("http://", "https://")):
        return None
    url = "git+" + repo + (f"@{ref}" if isinstance(ref, str) and ref else "")
    return f"{pip_spec} @ {url}"


def _slug(body: dict) -> str:
    return (body.get("name") or "").strip()


def plugin_enable(ws_root: Path, body: dict) -> tuple[dict, int]:
    name = _slug(body)
    if not name:
        return {"error": "missing name"}, 400
    if name in BUILTIN_PLUGIN_NAMES:
        return {"error": f"'{name}' is a built-in plugin"}, 400
    try:
        ledger = list(load_plugins())
    except Exception:  # noqa: BLE001
        ledger = []
    entry = next((e for e in ledger if e.get("name") == name), None)
    if entry is None:
        return {"error": f"plugin '{name}' not in the plugin catalog"}, 404
    pip_spec = entry.get("pip") or name
    fallback = _git_fallback_spec(pip_spec, entry.get("repo"), entry.get("ref"))
    resp, status = pip_install(ws_root, pip_spec, fallback)
    if not 200 <= status < 300:
        out = {"error": resp.get("error", "install failed")}
        if "log" in resp:
            out["log"] = resp["log"]
        if "tried" in resp:
            out["tried"] = resp["tried"]
        return out, status
    ws_file = ws_root / "workspace.yaml"
    try:
        ws = load_workspace(ws_file)
        plugins = ws.get("plugins")
        if not isinstance(plugins, list):
            plugins = ws["plugins"] = []
        if name not in plugins:
            plugins.append(name)
            save_workspace(ws_file, ws)
    except Exception as e:  # noqa: BLE001
        return {"error": f"installed but not enabled: {e}", "installed": True}, 500
    return {"ok": True, "name": name, "installed": True,
            "restart_required": True, "log": resp.get("log", "")}, 200


def plugin_disable(ws_root: Path, body: dict) -> tuple[dict, int]:
    name = _slug(body)
    if not name:
        return {"error": "missing name"}, 400
    if name in BUILTIN_PLUGIN_NAMES:
        return {"error": f"'{name}' is a built-in plugin"}, 400
    ws_file = ws_root / "workspace.yaml"
    ws = load_workspace(ws_file)
    plugins = ws.get("plugins")
    if isinstance(plugins, list) and name in plugins:
        ws["plugins"] = [p for p in plugins if p != name]
        save_workspace(ws_file, ws)
    return {"ok": True, "name": name, "restart_required": True}, 200
