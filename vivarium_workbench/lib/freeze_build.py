"""Freeze a workspace: run the env-worker-backed builders ONCE and commit
their outputs as JSON, so ``publish --frozen`` never imports the workspace.

Builder call forms mirror ``publish.py`` exactly, so a frozen file equals what
publish would otherwise compute. Resolve-only: no simulations run (so
``composite-viz`` is never produced here).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from vivarium_workbench.lib.json_serialize import _json_default, _json_sanitize


def _build_registry(ws):
    from vivarium_workbench.lib import registry
    return registry.build_registry(ws, bypass_cache=True)


def _build_catalog(ws):
    from vivarium_workbench.lib import catalog
    return catalog.build_catalog(ws)


def _build_catalog_full(ws):
    from vivarium_workbench.lib import catalog
    return catalog.build_catalog(ws, full=True)


def _build_composites(ws):
    from vivarium_workbench.lib import composite_lookup
    return composite_lookup.composites_data(ws)


def _build_audit(ws):
    from vivarium_workbench.lib import audit_views
    body, _status = audit_views.build_audit(ws)
    return body


def _build_viz_classes(ws):
    from vivarium_workbench.lib import visualization_classes
    return visualization_classes.list_visualization_classes(ws)


def _build_data_sources(ws):
    from vivarium_workbench.lib import data_sources
    return data_sources.enumerate_data_sources(ws, True)


def _build_analysis_viewers(ws):
    from vivarium_workbench.lib.analysis_viewers import viewers_public
    return {"viewers": viewers_public(ws)}


ENUM_FILES = {
    "registry": _build_registry,
    "catalog": _build_catalog,
    "catalog-full": _build_catalog_full,
    "composites": _build_composites,
    "audit": _build_audit,
    "visualization-classes": _build_viz_classes,
    "data-sources": _build_data_sources,
    "analysis-viewers": _build_analysis_viewers,
}


def _write_json(path: Path, data) -> None:
    """Sanitize non-finite floats, then write strict (allow_nan=False) JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_json_sanitize(data), default=_json_default, allow_nan=False),
        encoding="utf-8",
    )


def _composite_spec_dirs(ws_root: Path) -> list[Path]:
    from vivarium_workbench.lib.workspace_paths import WorkspacePaths
    dirs = [Path(WorkspacePaths.load(ws_root).composites)]
    # Package-local composites (``<package_path>/composites``) are discovered by
    # composites_data too; read workspace.yaml as plain data (no import).
    wy = ws_root / "workspace.yaml"
    if wy.is_file():
        import yaml
        try:
            cfg = yaml.safe_load(wy.read_text(encoding="utf-8")) or {}
        except Exception as e:
            raise ValueError(f"malformed workspace.yaml at {wy}: {e}") from e
        pkg = cfg.get("package_path") if isinstance(cfg, dict) else None
        if pkg:
            dirs.append(ws_root / str(pkg) / "composites")
    return dirs


def drift_manifest(ws_root: Path) -> dict:
    """``{composites_hash, tool_version}`` -- never imports the workspace.

    Only the composite directories (root ``composites/`` and
    ``<package_path>/composites/``; ``*.yaml``/``*.yml``/``*.py``) are hashed,
    never the whole repo, so committing ``reports/frozen`` cannot invalidate it.
    Known limitation: a generator defined OUTSIDE those directories does not
    trigger drift; re-run ``freeze`` after such an edit.
    """
    ws_root = Path(ws_root)
    h = hashlib.sha256()
    files: dict[str, Path] = {}
    for d in _composite_spec_dirs(ws_root):
        if not d.is_dir():
            continue
        for p in d.rglob("*"):
            if (p.is_file() and p.suffix in (".yaml", ".yml", ".py")
                    and "__pycache__" not in p.parts):
                rel = p.relative_to(ws_root).as_posix() if p.is_relative_to(ws_root) else p.as_posix()
                files[rel] = p
    for rel in sorted(files):
        h.update(rel.encode())
        h.update(b"\0")
        h.update(files[rel].read_bytes())
        h.update(b"\0")
    from vivarium_workbench import __version__
    return {"composites_hash": h.hexdigest(), "tool_version": __version__}


def check_drift(ws_root: Path) -> tuple[bool, str]:
    ws_root = Path(ws_root)
    mp = ws_root / "reports" / "frozen" / "manifest.json"
    try:
        committed = json.loads(mp.read_text(encoding="utf-8"))["manifest"]
    except Exception:
        return False, f"no readable frozen manifest at {mp}"
    now = drift_manifest(ws_root)
    diff = [k for k in now if committed.get(k) != now[k]]
    if diff:
        return False, "frozen outputs are stale; changed: " + ", ".join(diff)
    return True, "ok"


def freeze_workspace(ws_root: Path) -> dict:
    ws_root = Path(ws_root)
    reports = ws_root / "reports"
    fz = reports / "frozen"
    written: list[str] = []
    composites: dict = {}

    for name, builder in ENUM_FILES.items():
        payload = builder(ws_root)
        if name == "composites":
            composites = payload or {}
        p = fz / f"{name}.json"
        _write_json(p, payload)
        written.append(str(p))

    from vivarium_workbench.lib.composite_resolve import (
        resolve_composite, resolve_composite_for_request,
    )
    from vivarium_workbench.lib.composite_inner_states import build_inner_states_for

    degraded: list[str] = []
    reasons: dict[str, list[str]] = {}
    resolved = 0
    for comp in composites.get("composites") or []:
        cid = comp.get("id")
        if not cid:
            continue
        ok = True
        state = None

        def _fail(stage, e=None, _cid=cid):
            reasons.setdefault(_cid, []).append(
                f"{stage}: {type(e).__name__}: {e}" if e else f"{stage}: returned None")
        try:
            state = resolve_composite(ws_root, cid)
            if state is not None:
                try:
                    from vivarium_workbench.lib.process_docs import (
                        attach_process_docs_via_worker,
                    )
                    state = attach_process_docs_via_worker(ws_root, state, cid)
                except Exception:
                    pass
                p = reports / "composite-state" / f"{cid}.json"
                _write_json(p, state)
                written.append(str(p))
            else:
                ok = False
                _fail("resolve_composite")
        except Exception as e:
            ok = False
            state = None
            _fail("resolve_composite", e)
        try:
            payload = resolve_composite_for_request(ws_root, cid, {})
            if payload is not None:
                p = reports / "composite-resolve" / f"{cid}.json"
                _write_json(p, payload)
                written.append(str(p))
            else:
                ok = False
                _fail("resolve_composite_for_request")
        except Exception as e:
            ok = False
            _fail("resolve_composite_for_request", e)
        if isinstance(state, dict):
            st = state.get("state")
            if isinstance(st, dict) and isinstance(st.get("state"), dict):
                st = st["state"]
            if isinstance(st, dict):
                try:
                    for key, body in (build_inner_states_for(ws_root, cid, st) or {}).items():
                        p = reports / "composite-inner-state" / f"{key}.json"
                        _write_json(p, body)
                        written.append(str(p))
                except Exception as e:
                    ok = False
                    _fail("build_inner_states_for", e)
        if ok:
            resolved += 1
        else:
            degraded.append(cid)

    mp = fz / "manifest.json"
    _write_json(mp, {"manifest": drift_manifest(ws_root)})
    written.append(str(mp))
    return {"frozen": written, "composites_resolved": resolved,
            "composites_degraded": degraded, "degraded_reasons": reasons}
