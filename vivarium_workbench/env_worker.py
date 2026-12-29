"""Env worker — the per-session subprocess that holds a workspace's compute
environment out of the HTTP process.

Full contract: ``docs/env-worker-protocol.md``. This is the **worker program**
(spec §4): a single self-contained file, shipped by the workbench but run on the
workspace's interpreter by path, importing **only the standard library** (plus,
in later slices, what the workspace venv already has). It never imports
``vivarium_workbench``.

**Scope so far:** the transport + lifecycle (``initialize`` / ``ping`` /
``shutdown``) and the environment queries ``list_generators``,
``registry_catalog``, and ``viz_classes`` — each imports the workspace's own
package (and, for the latter two, calls ``build_core``) **in this process**, so
the imports the HTTP process must not do live here instead. The remaining
``build_core``-backed methods (``resolve_composite_state``, ``observables`` …)
land in later slices. These import viva_superpowers + the workspace package (both
workspace-venv deps, spec §4); everything else is stdlib.

Invocation (spec §4/§5)::

    <python> <path>/env_worker.py --socket-fd <n> --workspace <dir>

``--socket-fd`` is the inherited end of a ``socket.socketpair()`` (passed via
``subprocess(pass_fds=...)``). ``--connect-to HOST:PORT`` is the alternative
dial-back transport for a worker running in its own pod, where there is no
parent process to inherit a socket from (REFACTOR-PLAN §2A.8). Either way the
served protocol is identical. ``stdout``/``stderr`` are for logs, never the
protocol (spec §5).
"""
from __future__ import annotations

import argparse
import importlib
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import tempfile
import contextlib
import struct
import subprocess
import sys
import time
import traceback

PROTOCOL_VERSION = "1.0"
_MAX_FRAME = 64 * 1024 * 1024  # 64 MiB cap (spec §5) — over-cap is an error, not an OOM
_started = time.monotonic()
_workspace = ""


class _MethodError(Exception):
    """A structured JSON-RPC error (spec §9)."""

    def __init__(self, code: int, message: str, data=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _recv_exact(sock: socket.socket, n: int) -> "bytes | None":
    """Read exactly ``n`` bytes, or ``None`` on EOF (the parent went away)."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _read_frame(sock: socket.socket) -> "dict | None":
    """One length-prefixed JSON frame (uint32 BE length + UTF-8 JSON), or None on EOF."""
    hdr = _recv_exact(sock, 4)
    if hdr is None:
        return None
    (n,) = struct.unpack(">I", hdr)
    if n > _MAX_FRAME:
        raise _MethodError(-32600, f"frame too large: {n} bytes")
    body = _recv_exact(sock, n)
    if body is None:
        return None
    return json.loads(body.decode("utf-8"))


def _write_frame(sock: socket.socket, obj: dict) -> None:
    # default=str coerces the odd non-JSON leaf (numpy scalar, Path, …) that
    # survives a state doc, matching the old composite subprocess's
    # json.dumps(default=str). Cheap for the string-only methods (never fires).
    body = json.dumps(obj, default=str).encode("utf-8")
    sock.sendall(struct.pack(">I", len(body)) + body)


_CAPABILITIES = ["initialize", "ping", "list_generators", "registry_catalog",
                 "run_process", "run_composite",
                 "process_template", "process_source", "process_source_write",
                 "composite_source", "composite_source_write",
                 "scaffold_template", "authoring_validate", "authoring_create",
                 "viz_classes", "resolve_composite_state", "composite_addresses", "composite_export", "config_to_composite", "observables",
                 "study_readout_check", "attach_process_docs", "discover_composites", "composites_full",
                 "validate_generated_visualization", "study_precheck", "run_study_analyses", "run_study", "run_investigation_analysis", "viz_class_inputs", "render_viz_doc", "viz_preview", "report_core_snapshot", "reexport_map", "data_sources_provider", "analysis_viewers", "shutdown"]

_FRAMEWORK_PKGS = {
    "process_bigraph", "bigraph_schema", "bigraph_viz",
    "viva_superpowers", "vivarium_workbench",
}


def _describe_class(cls) -> str:
    """Human description for a registered class: an explicit ``description``
    attribute (the pbg convention) if present, else the first paragraph of the
    docstring. Best-effort — never raises."""
    import inspect as _inspect
    try:
        d = getattr(cls, "description", None)
        if isinstance(d, str) and d.strip():
            return d.strip()
    except Exception:
        pass
    try:
        doc = _inspect.getdoc(cls)
        return doc.strip() if doc else ""
    except Exception:
        return ""


def _port_schema(cls, which: str):
    """Best-effort ports (``inputs``/``outputs``) schema for a Process/Step
    class, WITHOUT instantiating it.

    ``inputs()``/``outputs()`` are normally instance methods returning a schema
    dict; most implementations return a static schema and tolerate being called
    with the class in place of ``self``. We try that and degrade to ``None`` when
    the method genuinely needs a configured instance. Returns a JSON-safe dict
    (port name -> type schema) or ``None``."""
    import inspect as _inspect
    import json as _json
    fn = getattr(cls, which, None)
    if fn is None:
        return None
    try:
        sig = _inspect.signature(fn)
        got = fn(cls) if len(sig.parameters) >= 1 else fn()
    except Exception:
        return None
    if not isinstance(got, dict):
        return None
    try:
        return _json.loads(_json.dumps(got, default=str))
    except Exception:
        return None


def _workspace_meta(workspace: str):
    """``(package_name, workspace_pkgs_set, ws_data)`` from ``workspace.yaml`` —
    faithful to ``registry.build_registry``'s pre-script computation (both
    ``imports:`` shapes: dict keyed by catalog name, or list of dicts/strings)."""
    from pathlib import Path

    import yaml
    ws_data = yaml.safe_load((Path(workspace) / "workspace.yaml").read_text(encoding="utf-8")) or {}
    slug = ws_data.get("name", "")
    package_name = ws_data.get("package_path") or ("pbg_" + str(slug).replace("-", "_"))
    imports_raw = ws_data.get("imports") or []
    pkgs: list = []
    if isinstance(imports_raw, dict):
        for cat_name, imp_val in imports_raw.items():
            pkg = (imp_val.get("package") if isinstance(imp_val, dict) else None) \
                or cat_name.replace("-", "_")
            pkgs.append(pkg.split(".")[0])
    elif isinstance(imports_raw, list):
        for entry in imports_raw:
            if isinstance(entry, dict):
                pkg = entry.get("package") or (entry.get("name") or "").replace("-", "_")
            elif isinstance(entry, str):
                pkg = entry.replace("-", "_")
            else:
                continue
            if pkg:
                pkgs.append(pkg.split(".")[0])
    # Additional FIRST-PARTY packages the workspace repo ships beyond its single
    # `package_path` (e.g. sms-ecoli ships both `pbg_v2ecoli` and `sms_modules`).
    # Declared via `workspace_packages:` so their processes classify as
    # `in_workspace` (Workspace, not Imported) like the package_path's do.
    extra = ws_data.get("workspace_packages") or []
    if isinstance(extra, list):
        for e in extra:
            if isinstance(e, str) and e.strip():
                pkgs.append(e.strip().replace("-", "_").split(".")[0])
    pkgs.append(package_name.split(".")[0])
    return package_name, set(dict.fromkeys(pkgs)), ws_data


def _registry_catalog() -> dict:
    """Build the workspace's core and introspect its registered processes/types
    (spec §11). A faithful in-worker port of ``registry.build_registry``'s
    embedded subprocess script — the ``core`` object can't cross the socket, so
    the introspection must run where the core lives. Returns the RAW
    ``{processes, types, workspace_pkgs}`` (the workbench applies its emitter
    ``is_workspace_default`` post-processing on top)."""
    import inspect as _inspect
    import json as _json

    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    try:
        package_name, workspace_pkgs, _ws_data = _workspace_meta(_workspace)
    except Exception as e:  # noqa: BLE001
        return {"error": f"workspace.yaml unreadable: {e}", "processes": [], "types": []}

    try:
        mod = __import__(f"{package_name}.core", fromlist=["build_core"])
        core = mod.build_core()
    except ImportError as e:
        return {"error": f"could not import {package_name}.core: {e} — the workspace venv may be "
                         f"stale (the pinned sim/composite package is not installed); re-sync it with "
                         f"`uv pip install -e .` in the workspace root, or run "
                         f"`vivarium-workbench doctor --workspace .` to diagnose",
                "processes": [], "types": []}
    except Exception as e:  # noqa: BLE001
        return {"error": f"build_core() failed: {e}", "processes": [], "types": []}

    import process_bigraph as _pb
    EMITTER_CLS = getattr(_pb, "Emitter", None)
    try:
        from process_bigraph.visualization import Visualization as VISUALIZATION_CLS
    except ImportError:
        VISUALIZATION_CLS = None

    def _classify_source(cls):
        try:
            top_pkg = cls.__module__.split(".")[0]
        except Exception:
            return "environment_only"
        if top_pkg in workspace_pkgs:
            return "in_workspace"
        if top_pkg in _FRAMEWORK_PKGS:
            return "framework"
        return "environment_only"

    processes: list = []
    seen_classes: dict = {}
    link_reg = getattr(core, "link_registry", {}) or {}
    for name, cls in link_reg.items():
        cls_id = id(cls)
        is_qualified = "." in name
        if cls_id in seen_classes:
            existing = seen_classes[cls_id]
            if not is_qualified and "." in processes[existing]["name"]:
                processes[existing]["aliases"].append(processes[existing]["name"])
                processes[existing]["name"] = name
            else:
                processes[existing]["aliases"].append(name)
            continue
        try:
            addr = f"{cls.__module__}.{cls.__qualname__}"
        except Exception:
            addr = str(cls)
        kind = "other"
        if isinstance(cls, type):
            if EMITTER_CLS is not None and issubclass(cls, EMITTER_CLS) and cls is not EMITTER_CLS:
                kind = "emitter"
            elif VISUALIZATION_CLS is not None and issubclass(cls, VISUALIZATION_CLS) and cls is not VISUALIZATION_CLS:
                kind = "visualization"
            elif hasattr(cls, "__mro__"):
                for ancestor in cls.__mro__:
                    if ancestor.__name__ in ("Process", "ProcessEnsemble"):
                        kind = "process"
                        break
                    # ReportCardStep is a Step subclass — classify it FIRST as its
                    # own kind so the Registry's "Report Cards" tab can list them.
                    if ancestor.__name__ == "ReportCardStep":
                        kind = "report_card"
                        break
                    if ancestor.__name__ == "Step":
                        kind = "step"
                        break
        schema_preview = ""
        config_schema = None
        if hasattr(cls, "config_schema"):
            try:
                config_schema = _json.loads(_json.dumps(cls.config_schema, default=str))
                schema_preview = _json.dumps(cls.config_schema, default=str)[:400]
            except Exception:
                schema_preview = "<unserializable>"
        description = _describe_class(cls)
        inputs_schema = _port_schema(cls, "inputs")
        outputs_schema = _port_schema(cls, "outputs")
        source = _classify_source(cls)
        # Framework hygiene: hide process_bigraph's OWN built-in process/step/other
        # classes from every workspace's registry (emitters + visualizations kept).
        _topmod = (getattr(cls, "__module__", "") or "").split(".")[0]
        if _topmod == "process_bigraph" and kind in ("process", "step", "other"):
            continue
        try:
            if isinstance(cls, type) and _inspect.isabstract(cls):
                continue
        except Exception:
            pass
        seen_classes[cls_id] = len(processes)
        _rec = {
            "name": name, "address": addr, "kind": kind,
            "schema_preview": schema_preview, "aliases": [], "source": source,
            "description": description,
            "config_schema": config_schema,
            "inputs": inputs_schema,
            "outputs": outputs_schema,
        }
        processes.append(_rec)
    # Also surface WORKSPACE-owned vivarium-bridge processes — vivarium-core
    # Steps injected into the WCM engine via the ecoli topology bridge
    # (registered in ecoli.processes.process_registry), NOT the pbg core. e.g.
    # sms_modules' pg-maturation / pg-shape, which run inside EcoliWCM and so were
    # invisible in the Registry. Only the workspace's OWN bridge ports, and only
    # those not already shown as pbg-native above, are surfaced — tagged
    # bridge=True so the UI can mark them (and distinguish them from the
    # first-class pbg-native processes). Guarded: a no-op when there's no
    # ecoli-style process_registry, so this stays generic for other workspaces.
    try:
        from ecoli.processes import process_registry as _bridge_reg  # type: ignore
        _seen_addr = {p.get("address") for p in processes}
        for _bname, _bcls in (getattr(_bridge_reg, "registry", {}) or {}).items():
            if not isinstance(_bcls, type):
                continue
            try:
                _btop = _bcls.__module__.split(".")[0]
            except Exception:
                continue
            if _btop not in workspace_pkgs:
                continue  # only the workspace's OWN bridge ports (not all of vEcoli's)
            try:
                _baddr = f"{_bcls.__module__}.{_bcls.__qualname__}"
            except Exception:
                _baddr = str(_bcls)
            if _baddr in _seen_addr:
                continue  # already surfaced as a pbg-native process above
            processes.append({
                "name": _bname, "address": _baddr,
                "kind": "step", "bridge": True,
                "schema_preview": "", "aliases": [],
                "source": _classify_source(_bcls),
                "description": _describe_class(_bcls),
                "config_schema": None, "inputs": [], "outputs": [],
            })
            _seen_addr.add(_baddr)
    except Exception:  # noqa: BLE001 — bridge surfacing is best-effort, never fatal
        pass

    _source_order = {"in_workspace": 0, "framework": 1, "environment_only": 2}
    processes.sort(key=lambda p: (
        _source_order.get(p.get("source", "environment_only"), 2),
        "." in p["name"], p["name"]))

    types: list = []
    type_reg = getattr(core, "registry", {}) or {}
    for name in sorted(type_reg.keys()):
        try:
            td = core.access(name)
            preview = str(td)[:200] if td is not None else ""
        except Exception as e:  # noqa: BLE001
            preview = f"<error: {e}>"
        types.append({"name": name, "schema_preview": preview})

    return {"processes": processes, "types": types, "workspace_pkgs": list(workspace_pkgs)}


def _list_visualizations() -> dict:
    """Registered Visualization / Analysis classes for this environment (spec §11).

    A faithful in-worker port of ``visualization_classes.list_visualization_classes``
    — build the workspace core, snapshot its ``link_registry``, inject the default
    ``viva_superpowers`` viz classes + any workspace-local ``<pkg>.visualizations``
    submodules, filter to ``Visualization`` subclasses, and append the v2ecoli
    ``Analysis`` steps. Returns the JSON ``{"classes": [...]}`` (the live classes
    can't cross the socket, so this introspection runs where they live). Tolerant:
    a build_core / import failure degrades to the classes still discoverable."""
    from pathlib import Path

    import yaml

    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)

    # Build the class registry from the workspace's core module (tolerant).
    try:
        ws_data = (
            yaml.safe_load((Path(_workspace) / "workspace.yaml").read_text(encoding="utf-8")) or {}
        )
        pkg = ws_data.get("package_path") or ("pbg_" + str(ws_data.get("name", "")).replace("-", "_"))
        core_module = __import__(f"{pkg}.core", fromlist=["build_core"])
        core = core_module.build_core()
        registry: dict = dict(core.link_registry)
    except Exception:  # noqa: BLE001 — a broken core still yields the defaults below
        registry = {}
        ws_data = {}

    # Inject the standard pbg-superpowers visualization classes.
    try:
        from process_bigraph.visualizations import (
            Distribution, Heatmap, ParamVsObservable, PhaseSpace, TimeSeriesPlot,
        )
        for cls in [TimeSeriesPlot, ParamVsObservable, Distribution, PhaseSpace, Heatmap]:
            registry[cls.__name__] = cls
    except ImportError:
        pass

    # Inject workspace-local viz classes (non-pip-installed) from <pkg>.visualizations.
    try:
        import importlib as _importlib
        import pkgutil as _pkgutil

        from process_bigraph.visualization import Visualization as _VizBase
        _pkg_name = ws_data.get("package_path") or (
            "pbg_" + str(ws_data.get("name", "")).replace("-", "_"))
        viz_pkg = _importlib.import_module(f"{_pkg_name}.visualizations")
        for _, modname, _ in _pkgutil.iter_modules(viz_pkg.__path__):
            try:
                mod = _importlib.import_module(f"{_pkg_name}.visualizations.{modname}")
                for attr_val in vars(mod).values():
                    if not isinstance(attr_val, type):
                        continue
                    if attr_val is _VizBase:
                        continue
                    if issubclass(attr_val, _VizBase):
                        registry[attr_val.__name__] = attr_val
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass

    try:
        from process_bigraph.visualization import Visualization as _VB
    except ImportError:
        _VB = None

    def _is_viz(cls):
        if _VB is not None and cls is _VB:
            return False
        marker = getattr(cls, "is_visualization", None)
        if callable(marker):
            try:
                if marker() is True:
                    return True
            except Exception:  # noqa: BLE001
                pass
        if _VB is not None:
            try:
                if isinstance(cls, type) and issubclass(cls, _VB):
                    return True
            except TypeError:
                pass
        return False

    per_cls: dict = {}
    for name, cls in registry.items():
        if not _is_viz(cls) or name == "Visualization":
            continue
        existing = per_cls.get(id(cls))
        if existing is None or len(name) < len(existing[0]):
            per_cls[id(cls)] = (name, cls)

    out = []
    for name, cls in sorted(per_cls.values(), key=lambda kv: kv[0]):
        try:
            doc = (cls.__doc__ or "").strip().split("\n", 1)[0] if cls.__doc__ else ""
        except Exception:  # noqa: BLE001
            doc = ""
        out.append({"address": f"local:{name}", "name": name, "doc": doc, "kind": "visualization"})

    # Append Analysis classes (process-bigraph Steps) from v2ecoli, if installed.
    try:
        import v2ecoli.workflow.analyses  # noqa: F401  (import-time registration)
        from v2ecoli.workflow.analysis import ANALYSIS_REGISTRY, Analysis
        for _name, _cls in sorted(ANALYSIS_REGISTRY.items()):
            if isinstance(_cls, type) and issubclass(_cls, Analysis):
                try:
                    _doc = (_cls.__doc__ or "").strip().split("\n")[0]
                except Exception:  # noqa: BLE001
                    _doc = ""
                out.append({
                    "address": f"local:{_cls.__module__}.{_cls.__qualname__}",
                    "name": _name, "doc": _doc, "kind": "analysis",
                })
    except Exception:  # noqa: BLE001
        pass

    # Append report-card / test classes. They auto-register into
    # discovery_engine.integration.post_sim.TEST_REGISTRY (REPORT_CARD_REGISTRY is the same
    # dict) when the modules that define them are imported — the same
    # import-time-registration contract as the Analysis classes above, so import
    # the card modules first. Surfaces them in the Registry's "Tests" tab.
    try:
        import v2ecoli.workflow.report_cards  # noqa: F401  (registers v2ecoli cards)
    except Exception:  # noqa: BLE001
        pass
    _seen_rc: set = set()
    for _modname, _regattr in (("discovery_engine.integration.post_sim", "TEST_REGISTRY"),
                               ("v2ecoli.workflow.post_sim", "REPORT_CARD_REGISTRY")):
        try:
            _mod = __import__(_modname, fromlist=[_regattr])
            _reg = getattr(_mod, _regattr, {}) or {}
        except Exception:  # noqa: BLE001
            continue
        for _name, _cls in sorted(_reg.items()):
            if not isinstance(_cls, type) or _name in _seen_rc:
                continue
            _seen_rc.add(_name)
            try:
                _doc = (_cls.__doc__ or "").strip().split("\n")[0]
            except Exception:  # noqa: BLE001
                _doc = ""
            out.append({
                "address": f"local:{_cls.__module__}.{_cls.__qualname__}",
                "name": _name, "doc": _doc, "kind": "report_card",
            })

    return {"classes": out}


# --- process-doc decoration (ported from lib/process_docs.py; the worker can't
#     import vivarium_workbench, and these must run where the workspace classes +
#     the built doc's numpy values live, i.e. in this process) ------------------
def _pd_describe_class(cls) -> str:
    """Formal description for a process/step class via ``Edge.describe()`` on an
    uninitialized instance, falling back to ``description`` / ``__doc__``."""
    try:
        inst = cls.__new__(cls)  # uninitialized — skips __init__/core requirement
        describe = getattr(inst, "describe", None)
        if callable(describe):
            text = describe()
            if isinstance(text, str) and text.strip():
                return text.strip()
    except Exception:  # noqa: BLE001
        pass
    desc = getattr(cls, "description", "")
    if isinstance(desc, str) and desc.strip():
        return desc.strip()
    doc = getattr(cls, "__doc__", None)
    return doc.strip() if isinstance(doc, str) else ""


def _pd_class_for_address(address: str):
    """Import the class a ``local:<dotted.path>`` address names, or ``None``.

    The single address→class resolver reused for both docstrings and contracts.
    All failures (bad address, unimportable module, missing attribute) swallowed
    → ``None``.
    """
    import importlib
    if not isinstance(address, str) or not address:
        return None
    addr = address.split(":", 1)[1] if ":" in address else address
    # A leading "!" is a bigraph serialization marker (e.g. a param-serialized
    # process address like "!v2ecoli.cell_shape.ShapeStep") — strip it so the
    # dotted path imports (otherwise the class, its docstring, and its contract
    # never resolve and the node renders as a bare placeholder).
    addr = addr.lstrip("!")
    if "." not in addr:
        return None  # bare registry name — can't import a dotted path
    module_path, _, cls_name = addr.rpartition(".")
    try:
        mod = importlib.import_module(module_path)
        return getattr(mod, cls_name, None)
    except Exception:  # noqa: BLE001
        return None


def _pd_doc_for_address(address: str) -> str:
    """Formal description for a ``local:<dotted.path>`` address, or ''."""
    cls = _pd_class_for_address(address)
    return _pd_describe_class(cls) if cls is not None else ""


def _class_for_address(address: str, core=None):
    """Resolve a process address to its class — dotted OR bare registry name.

    ``_pd_class_for_address`` only handles a dotted ``local:pkg.mod.Cls`` address
    (it imports the module). A bare registry-name address (``local:EcoliWCM``,
    the ``register_link`` convention) has no importable path, so it must be
    resolved through the composite's own ``core.link_registry``. ``core`` is the
    one built from the generator's ``core_extensions`` (see
    ``_resolve_composite_state``); ``None`` when unavailable. All failures → None.
    """
    cls = _pd_class_for_address(address)
    if cls is not None:
        return cls
    if core is None or not isinstance(address, str):
        return None
    name = address.split(":", 1)[1] if ":" in address else address
    if not name or "." in name:
        return None  # dotted already handled above; bare name only here
    reg = getattr(core, "link_registry", None)
    try:
        if isinstance(reg, dict):
            return reg.get(name)
        if reg is not None and hasattr(reg, "get"):
            return reg.get(name)
    except Exception:  # noqa: BLE001
        pass
    return None


def _is_composite_process_class(cls) -> bool:
    """True when ``cls`` is a "Composite Process" — a process whose inner model
    is itself a bigraph ``Composite`` the loom can drill into. Two signals:
    the class IS a ``Composite`` subclass, or it declares the ``inner_composite``
    convention method (a wrapper ``Process`` holding an inner composite, e.g.
    ``EcoliWCM``). Cheap: class introspection only, no instantiation."""
    if cls is None or not isinstance(cls, type):
        return False
    try:
        from process_bigraph import Composite
        if issubclass(cls, Composite):
            return True
    except Exception:  # noqa: BLE001
        pass
    return hasattr(cls, "inner_composite")


def _inner_composite_of_verbose(inst):
    """``(inner_composite_or_None, build_error_or_None)`` for a live process.

    Mirror of ``_is_composite_process_class`` on the instance side: the instance
    IS a ``Composite``, or exposes ``inner_composite()`` (builds it lazily —
    e.g. ``EcoliWCM``, or v2ecoli's ``BatchBaselineRunner`` which rebuilds a
    representative cell from the ParCa cache), or holds one as an attribute.

    Returns a second value, ``build_error``, that is set ONLY when the node IS a
    composite process (it declares ``inner_composite()``) but *building* the
    inner composite raised — e.g. a ``StaleCacheError`` when the ParCa cache is
    missing/stale. The drill uses it to report the real, actionable reason
    (\"rebuild the cache\") instead of the misleading \"not a composite process\",
    which is what a swallowed exception used to produce."""
    if inst is None:
        return None, None
    try:
        from process_bigraph import Composite
    except Exception:  # noqa: BLE001
        return None, None
    if isinstance(inst, Composite):
        return inst, None
    fn = getattr(inst, "inner_composite", None)
    if callable(fn):
        try:
            got = fn()
        except Exception as e:  # noqa: BLE001
            # IS a composite process (declares inner_composite) — the build, not
            # the drill, failed. Surface the reason rather than hiding it as None.
            return None, str(e)
        return (got if isinstance(got, Composite) else None), None
    try:
        for v in vars(inst).values():
            if isinstance(v, Composite):
                return v, None
    except Exception:  # noqa: BLE001
        pass
    return None, None


def _inner_composite_of(inst):
    """The inner ``Composite`` a live process instance wraps, or ``None``.

    Back-compat wrapper over :func:`_inner_composite_of_verbose` for callers that
    only need the composite (a raised inner build reads as ``None``)."""
    return _inner_composite_of_verbose(inst)[0]


def _nav_state(state_tree, segs):
    """Navigate a composite ``state`` tree by a list of key segments (the loom
    node ``path``). Tolerates one leading ``{'state': ...}`` wrapper per level
    (build_generator emits it; a live ``Composite.state`` does not), matching
    ``convert.ts``'s ``state?.state ?? state`` unwrap. Returns the node or None."""
    cur = state_tree
    for s in segs:
        if not isinstance(cur, dict):
            return None
        if s not in cur and isinstance(cur.get("state"), dict):
            cur = cur["state"]
        if not isinstance(cur, dict) or s not in cur:
            return None
        cur = cur[s]
    return cur


def _pd_json_sanitize(obj):
    """Stdlib-only JSON-safety pass for the small structures we attach here
    (``config_schema``): drop non-finite floats, stringify anything not
    JSON-native. The env worker must not import ``vivarium_workbench.lib``, so
    this mirrors ``lib.json_serialize._json_sanitize`` in miniature."""
    import math as _math
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return obj if _math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _pd_json_sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_pd_json_sanitize(v) for v in obj]
    return str(obj)


def _pd_instance_config(inst):
    """The live process instance's actual config dict (ParCa-hydrated, the values
    it will SIMULATE with). Native pbg processes keep it on ``_config``;
    vivarium-wrapped V1 processes keep it on ``parameters``. First non-empty dict
    wins; ``None`` if the instance is absent or exposes no config dict."""
    if inst is None or isinstance(inst, str):
        return None
    for attr in ("parameters", "_config", "config"):
        v = getattr(inst, attr, None)
        if isinstance(v, dict) and v:
            return v
    return None


def _pd_config_sanitize(obj, depth=0):
    """JSON-safe, SIZE-BOUNDED view of a loaded config value: keep scalars and
    small collections verbatim, but summarize the ParCa-scale arrays / matrices /
    lookup dicts (which would otherwise bloat the doc by megabytes) to a shape
    string. Conveys "this is loaded and ready to simulate" without dumping every
    element. Callables render as ``<fn name>``, quantities as their str form."""
    import math as _math
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, int):
        return obj
    if isinstance(obj, float):
        return obj if _math.isfinite(obj) else None
    if isinstance(obj, str):
        return obj if len(obj) <= 200 else obj[:197] + "…"
    if callable(obj):
        return f"<fn {getattr(obj, '__name__', type(obj).__name__)}>"
    # pint Quantity → split magnitude (the VALUE) from unit (the TYPE). Must run
    # BEFORE the numpy-shape branch: a scalar Quantity is numpy-backed, so it has
    # a `.shape` and would otherwise summarize as "Quantity() float64" — losing
    # both the number AND the unit. Emit `{_type: <unit>, _value: <magnitude>}`
    # so the card shows e.g. value 1100, type "gram / liter" (units never sit in
    # the value string). config_schema's own type is unreliable for wrapped V1
    # processes (reports bare `float`), so the unit from the live value wins.
    mag = getattr(obj, "magnitude", None)
    units = getattr(obj, "units", None)
    if mag is not None and units is not None:
        unit = str(units)
        mshape = getattr(mag, "shape", None)
        if mshape:  # array quantity
            return {"_type": f"array[{unit}]", "_value": f"array{tuple(mshape)}"}
        try:
            v = float(mag)
            v = v if _math.isfinite(v) else None
        except Exception:  # noqa: BLE001
            v = str(mag)[:60]
        return {"_type": unit, "_value": v}
    # numpy / array-likes carrying a shape → summarize as Type(shape) dtype.
    shape = getattr(obj, "shape", None)
    if shape is not None and not isinstance(obj, dict):
        dt = getattr(getattr(obj, "dtype", None), "name", "")
        return f"{type(obj).__name__}{tuple(shape)}" + (f" {dt}" if dt else "")
    if isinstance(obj, dict):
        # The top-level config dict is the parameter list — keep every key. A
        # NESTED large dict is a lookup table (e.g. a matrix as dict) — summarize.
        if depth > 0 and len(obj) > 16:
            return f"dict[{len(obj)} keys]"
        return {str(k): _pd_config_sanitize(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        seq = list(obj)
        n = len(seq)
        if n > 8:
            et = type(seq[0]).__name__ if n else ""
            return f"[{n} {et}s]" if et else f"[{n} items]"
        return [_pd_config_sanitize(v, depth + 1) for v in seq]
    return str(obj)[:120]


import re as _re

# ``repr`` of a live process instance once the state has been JSON-serialized:
# ``<v2ecoli.processes.rna_degradation.RnaDegradation object at 0x…>`` — the
# dotted class path is recoverable from it.
_OBJ_REPR_RE = _re.compile(r"^<([A-Za-z_][\w.]*)\s+object at 0x[0-9A-Fa-f]+>$")


def _pd_resolve_contract_from_value(value):
    """Resolve a contract from a wrapped-process VALUE, which may be a live
    instance, an ``address`` string, a serialized ``repr`` string, or a 1-tuple
    quoting any of those. Returns a ``ProcessContract`` or ``None``."""
    try:
        from bigraph_schema.contract import resolve_contract
    except Exception:  # noqa: BLE001
        return None
    if isinstance(value, (list, tuple)):  # quoted process port → (instance,)
        value = value[0] if value else None
    if value is None:
        return None
    try:
        if isinstance(value, str):
            m = _OBJ_REPR_RE.match(value.strip())
            dotted = m.group(1) if m else value  # repr → path; else an address
            cls = _pd_class_for_address(dotted)
            return resolve_contract(cls) if cls is not None else None
        return resolve_contract(value)  # a live instance
    except Exception:  # noqa: BLE001
        return None


def _pd_contract_for_node(node, parent=None, key=None, get_core=None) -> "dict | None":
    """Resolve the JSON-safe ``_contract`` dict for a process/step ``node``, or
    ``None``. Handles the ``Requester``/``Evolver`` partition wrappers: their
    contract belongs to the WRAPPED ``PartitionedProcess``, which is carried
    either in ``config['process']`` (the live-build shape) or — once the state
    has been serialized — in the sibling ``process`` store keyed by the wrapper
    node's ``<base_name>`` (its own key minus ``_requester``/``_evolver``). The
    result is tagged with ``role: "request"|"execute"``. Never raises — any
    failure (old bigraph-schema, unresolvable wrapped class, …) → ``None``
    rather than a partial document.
    """
    try:
        from bigraph_schema.contract import resolve_contract  # noqa: F401
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(node, dict):
        return None
    addr = node.get("address", "")
    cls = _pd_class_for_address(addr)
    # Bare registry-name address (local:EcoliWCM / local:PymunkProcess) — not
    # importable by path; resolve it through the composite's core link_registry
    # so registry-linked processes still get their declared contract.
    if cls is None and get_core is not None:
        cls = _class_for_address(addr, get_core())
    cfg = node.get("config")
    cfg = cfg if isinstance(cfg, dict) else {}
    cls_name = getattr(cls, "__name__", "")

    is_wrapper = cls_name in ("Requester", "Evolver") or ("process" in cfg)
    if is_wrapper:
        role = {"Requester": "request", "Evolver": "execute"}.get(cls_name)
        # Source order: declared config['process'], then the sibling `process`
        # store (the serialized shape) looked up by the node's base name.
        contract = None
        if cfg.get("process") is not None:
            contract = _pd_resolve_contract_from_value(cfg.get("process"))
        if contract is None and isinstance(parent, dict) and isinstance(key, str):
            base = key
            for suf in ("_requester", "_evolver"):
                if base.endswith(suf):
                    base = base[: -len(suf)]
                    break
            store = parent.get("process")
            if isinstance(store, dict) and base in store:
                contract = _pd_resolve_contract_from_value(store.get(base))
        if contract is None:
            return None  # wrapper but wrapped process unresolvable → no contract
    else:
        role = None
        if cls is None:
            return None
        try:
            contract = resolve_contract(cls)
        except Exception:  # noqa: BLE001
            return None
        if contract is None:
            return None

    try:
        d = contract.to_dict()
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(d, dict):
        return None
    return {**d, "role": role} if role else d


def _summarize_large_values(node, max_list: int = 40, max_str: int = 2000):
    """Copy of a composite-state doc with large leaf VALUES summarized — the
    multi-MB numpy ``bulk`` store becomes ``⟨N items⟩`` so the response stays
    small. Pure; must run here (numpy can't cross the socket)."""
    if isinstance(node, dict):
        return {k: _summarize_large_values(v, max_list, max_str) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        if len(node) > max_list:
            return f"⟨{len(node)} items⟩"
        return [_summarize_large_values(v, max_list, max_str) for v in node]
    if isinstance(node, str):
        return node[:max_str] + "…" if len(node) > max_str else node
    if isinstance(node, (bytes, bytearray)):
        return f"⟨{len(node)} bytes⟩"
    try:
        n = len(node)
    except TypeError:
        return node
    return f"⟨{n} items⟩" if n > max_list else node


def _tag_inner_process_nodes(node):
    """Re-tag process/step nodes in a LIVE composite state so the loom + the
    downstream doc-attach recognise them.

    ``Composite.serialize_state()`` (and ``.state``) render a built process node
    WITHOUT the spec-form ``_type`` and with the address as ``{protocol, data}``
    rather than a ``protocol:data`` string — so ``convert.ts`` and
    ``_attach_process_docs`` (both keyed on ``_type in (process, step)``) treat
    every process as a plain store. That is why a drilled inner composite renders
    as "0 processes · N stores": true structure lost. Walk the doc in place and,
    for any dict node that carries an ``address`` plus process-shaped keys
    (``inputs``/``outputs``/``interval``/``instance``), restore ``_type`` (a
    ``step`` has no ``interval``) and flatten the address to a string. Guarded so
    a plain config/wire dict is never mistaken for a process."""
    if isinstance(node, dict):
        addr = node.get("address")
        looks_proc = addr is not None and any(
            k in node for k in ("inputs", "outputs", "interval", "instance"))
        if looks_proc and node.get("_type") not in ("process", "step"):
            node["_type"] = "process" if "interval" in node else "step"
        if isinstance(addr, dict) and "protocol" in addr and "data" in addr:
            node["address"] = f"{addr['protocol']}:{addr['data']}"
        for v in node.values():
            _tag_inner_process_nodes(v)
    elif isinstance(node, list):
        for v in node:
            _tag_inner_process_nodes(v)


def _attach_process_docs(doc, get_core=None):
    """Walk a composite-state doc in place, setting ``node['doc']`` for each
    process/step from its address's class description. All failures swallowed.

    ``get_core`` is an optional zero-arg callable returning the composite's core
    (built lazily from its ``core_extensions``) — used only to resolve bare
    registry-name addresses (``local:EcoliWCM``) when flagging Composite
    Processes, so a composite with no such addresses never pays to build one."""
    _cache: dict = {}

    def walk(node, parent=None, key=None):
        if isinstance(node, dict):
            if node.get("_type") in ("process", "step"):
                addr = node.get("address", "")
                if "doc" not in node:
                    if addr not in _cache:
                        d = _pd_doc_for_address(addr)
                        # Bare registry-name address (local:TumorCellProcess) —
                        # not importable by path; resolve it via the composite's
                        # core so registry-linked processes still get their
                        # description, matching the _contract path below.
                        if not d and get_core is not None:
                            try:
                                cls = _class_for_address(addr, get_core())
                                d = _pd_describe_class(cls) if cls is not None else ""
                            except Exception:  # noqa: BLE001
                                d = ""
                        _cache[addr] = d
                    d = _cache[addr]
                    if d:
                        node["doc"] = d
                # Additive: config_schema (from the address class) + _contract
                # (contract-aware, wrapper-aware). Each guarded independently so
                # an older bigraph-schema, or an unresolvable address, still
                # yields a valid document (no crash, no partial keys).
                if "config_schema" not in node:
                    try:
                        cls = _pd_class_for_address(addr)
                        schema = getattr(cls, "config_schema", None) if cls is not None else None
                        if schema:
                            node["config_schema"] = _pd_json_sanitize(schema)
                    except Exception:  # noqa: BLE001
                        pass
                # Flag Composite Processes (a process whose inner model is itself
                # a bigraph Composite) so the loom shows a drill-in affordance.
                # Resolve the class dotted-first, then via the composite's core
                # for bare registry-name addresses (local:EcoliWCM). get_core is
                # only invoked when the cheap dotted resolve fails, so a flat
                # composite of dotted-address leaf processes never builds a core.
                if "is_composite_process" not in node:
                    try:
                        cls = _pd_class_for_address(addr)
                        if cls is None and get_core is not None:
                            cls = _class_for_address(addr, get_core())
                        if _is_composite_process_class(cls):
                            node["is_composite_process"] = True
                    except Exception:  # noqa: BLE001
                        pass
                # Fully-loaded config: the spec's `config` is usually {} (the
                # process runs on defaults), but the LIVE instance carries its
                # actual ParCa-hydrated config — the values it will simulate with.
                # Serialize that (size-bounded) so cards show a ready-to-simulate
                # config, not empty/defaults. Only when the spec didn't set one.
                if not node.get("config"):
                    try:
                        loaded = _pd_instance_config(node.get("instance"))
                        if loaded:
                            node["config"] = _pd_config_sanitize(loaded)
                    except Exception:  # noqa: BLE001
                        pass
                # Human-facing timestep label: the author's declared form
                # ("1 min") with canonical seconds available for a tooltip.
                # Guarded so a step (no interval) or an older core is never a crash.
                if "interval" in node and "interval_label" not in node:
                    try:
                        from bigraph_schema.units import format_time_interval
                        node["interval_label"] = format_time_interval(
                            float(node["interval"]), node.get("interval_units"))
                    except Exception:  # noqa: BLE001
                        pass
                if "_contract" not in node:
                    try:
                        contract = _pd_contract_for_node(node, parent, key, get_core)
                        if contract:
                            node["_contract"] = contract
                    except Exception:  # noqa: BLE001
                        pass
                # Port TYPE schemas: a hand-authored composite node (e.g. the
                # colony's `ecoli`/`multibody`) carries only wiring, not port
                # types, so the card/inspector show port names with no type. When
                # `_inputs`/`_outputs` are absent, read them off a lightweight
                # instance of the process class (inputs()/outputs() return the
                # declared type map). Guarded + only-when-absent, so instantiated
                # docs and processes that already ship `_inputs` are untouched.
                if not node.get("_inputs") or not node.get("_outputs"):
                    try:
                        pcls = _pd_class_for_address(addr)
                        if pcls is None and get_core is not None:
                            pcls = _class_for_address(addr, get_core())
                        if pcls is not None:
                            pcore = get_core() if get_core is not None else None
                            inst = pcls(node.get("config") or {}, pcore)
                            if not node.get("_inputs"):
                                pi = inst.inputs() if hasattr(inst, "inputs") else None
                                if isinstance(pi, dict):
                                    node["_inputs"] = pi
                            if not node.get("_outputs"):
                                po = inst.outputs() if hasattr(inst, "outputs") else None
                                if isinstance(po, dict):
                                    node["_outputs"] = po
                    except Exception:  # noqa: BLE001
                        pass
            for k, v in node.items():
                walk(v, node, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, parent, key)

    try:
        walk(doc)
    except Exception:  # noqa: BLE001
        pass
    return doc


def _lazy_core_for_ref(ref):
    """Zero-arg callable building generator ``ref``'s core from its
    ``core_extensions`` (which register the composite's local process classes,
    e.g. ``EcoliWCM``), or ``None`` when ``ref`` is falsy/unregistered.

    Lazily built + cached, so a doc with no bare registry-name address never
    pays for a core. Mirrors the ``_get_core`` closure the live-build method
    already uses — it exists so the *attach* path can resolve bare addresses
    (``local:EcoliWCM``) on a committed-artifact doc that was NOT live-built."""
    if not ref:
        return None
    try:
        from process_bigraph.composite_generator import (
            _REGISTRY, apply_core_extensions,
        )
    except Exception:  # noqa: BLE001
        return None
    _import_workspace_package(_workspace)
    _ensure_generators_discovered()
    entry = _REGISTRY.get(ref)
    if entry is None:
        return None
    _core_cache: dict = {}

    def _get_core():
        if "c" not in _core_cache:
            try:
                from bigraph_schema import allocate_core
                _core_cache["c"] = apply_core_extensions(entry, allocate_core())
            except Exception:  # noqa: BLE001
                _core_cache["c"] = None
        return _core_cache["c"]

    return _get_core


def _attach_process_docs_method(params: dict) -> dict:
    """Attach per-process docstrings to an already-resolved state ``document``
    passed inline (spec §11 ``{document}``). Read-shaped: the workbench owns the
    science file, hands us the doc, and we import the process classes to read
    their descriptions — so the HTTP process imports no workspace Python for the
    composite-state static-fallback / spec branches.

    When a generator ``ref`` is supplied, a lazy core is built from its
    ``core_extensions`` so bare registry-name addresses (``local:EcoliWCM``)
    resolve for Composite-Process flagging + port-type reads. Without it the
    committed-artifact resolve path (``GET /api/composite-resolve`` serving
    ``reports/composite-state/<id>.json``) never sets ``is_composite_process``,
    so the Explorer's inner-composite drill-in mini-map silently disappears —
    even though the live-built study path shows it."""
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    p = params or {}
    get_core = _lazy_core_for_ref(p.get("ref"))
    return {"document": _attach_process_docs(p.get("document"), get_core=get_core)}


def _render_port_schemas(doc):
    """Serialize each process/step port TYPE to its bigraph type-name form.

    A process may declare a port type as a bigraph type OBJECT (e.g. division's
    ``inputs()`` returns ``InPlaceDict()``); left as-is it JSON-serializes to a
    Python class repr (``InPlaceDict(_default=None, _value=Node(_default=None))``).
    Running each ``_inputs``/``_outputs`` value through ``render`` turns a type
    object into its registered NAME (``inplace_dict``, ``float``, ``overwrite[…]``)
    — the same clean form processes that authored string types already emit.
    Best-effort: an older bigraph-schema or an unrenderable value is left alone.
    """
    try:
        from bigraph_schema.methods.serialize import render
        from bigraph_schema.schema import Node
    except Exception:  # noqa: BLE001
        return

    def conv(v):
        if isinstance(v, Node):
            try:
                return render(v)
            except Exception:  # noqa: BLE001
                return str(v)
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        return v

    def walk(node):
        if isinstance(node, dict):
            if node.get("_type") in ("process", "step"):
                for key in ("_inputs", "_outputs"):
                    if isinstance(node.get(key), dict):
                        node[key] = {p: conv(t) for p, t in node[key].items()}
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    try:
        walk(doc)
    except Exception:  # noqa: BLE001
        pass


def _config_to_composite(params: dict) -> dict:
    """Translate a vEcoli-style config into a loom-renderable {state, schema}
    document, in the workspace interpreter (the fork + translator live here).

    Guarded import: a workspace without the v2ecoli-family translator returns
    ``{"__unavailable__": True}`` so the route can answer cleanly rather than 500.
    """
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)
    try:
        from v2ecoli.library.config_to_composite import (
            config_to_composite, register_declared_processes)
    except Exception:  # noqa: BLE001 — no translator in this workspace
        return {"__unavailable__": True}
    try:
        from v2ecoli.core import build_core
        cfg = (params or {}).get("config") or {}
        core = build_core()
        register_declared_processes(core, cfg)
        doc = config_to_composite(cfg)
        # numpy-free already (declared-layer shapes are plain JSON); summarize
        # defensively in case a process_config carried an array.
        doc = _summarize_large_values(doc)
        return {"state": doc.get("state", {}), "schema": doc.get("schema", {})}
    except Exception as e:  # noqa: BLE001
        return {"__error__": str(e)}


def _resolve_composite_state(params: dict) -> dict:
    """Build a ``@composite_generator``'s state (spec §11), summarized +
    doc-decorated. A faithful in-worker port of
    ``composite_state_views.composite_state_via_subprocess``'s embedded script —
    which ran under ``sys.executable``; now it runs on the workspace's own
    interpreter. Returns ``{state, module, emitters}`` on success,
    ``{__build_error__, emitters}`` if the build raised, ``{__not_registered__}``
    if ``ref`` is not a registered generator."""
    ref = (params or {}).get("ref")
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    # Import the workspace's own package so its @composite_generators register
    # (discover_generators alone won't import a non-installed workspace package —
    # same priming _list_generators does).
    _import_workspace_package(_workspace)
    out: dict = {"__not_registered__": True}
    try:
        from process_bigraph.composite_generator import (
            _REGISTRY, apply_core_extensions, build_generator,
            emitter_defaults,
        )
        _ensure_generators_discovered()
        entry = _REGISTRY.get(ref)
        if entry is not None:
            # Parameter overrides (from the Explore Config panel's Apply) — build
            # the generator WITH them so the wiring reflects the edited config
            # (e.g. n_cells=1 → one cell). Filter to declared params so a stray
            # key can't make build_generator raise.
            _raw_ov = (params or {}).get("overrides") or {}
            overrides = ({k: v for k, v in _raw_ov.items() if k in (entry.parameters or {})}
                         if isinstance(_raw_ov, dict) else {})
            try:
                declared_emitters = emitter_defaults(entry)
            except Exception:  # noqa: BLE001
                declared_emitters = []
            # Lazy: only built if a bare registry-name address needs class
            # resolution for Composite-Process flagging (see _attach_process_docs).
            _core_cache: dict = {}

            def _get_core():
                if "c" not in _core_cache:
                    try:
                        from bigraph_schema import allocate_core
                        _core_cache["c"] = apply_core_extensions(entry, allocate_core())
                    except Exception:  # noqa: BLE001
                        _core_cache["c"] = None
                return _core_cache["c"]

            try:
                doc = build_generator(entry, overrides or None)
                doc = _summarize_large_values(doc)
                _attach_process_docs(doc, get_core=_get_core)
                _render_port_schemas(doc)
                out = {"state": doc, "module": getattr(entry, "module", None),
                       "emitters": declared_emitters}
            except Exception as e:  # noqa: BLE001
                out = {"__build_error__": str(e), "emitters": declared_emitters}
    except Exception as e:  # noqa: BLE001
        out = {"__build_error__": str(e)}
    return out


def _export_for_compose(ref: str, overrides: "dict | None" = None) -> dict:
    """Composite ``ref`` as compose-api runs it (``local:<module>.<Class>`` addresses), built on the workspace's own
    interpreter. Raises when the composite does not build or export."""
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)
    from pathlib import Path

    from vivarium_workbench.lib.pbg_export import export_composite_pbg

    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "composite.pbg"
        export_composite_pbg(Path(_workspace), ref, out, overrides=overrides, address_form="registry")
        return json.loads(out.read_text(encoding="utf-8"))


def _composite_addresses(params: dict) -> dict:
    """The process addresses a run on compose-api would send for composite ``ref``, as ``local:<module>.<Class>`` text
    (the run itself exports the same way, ``remote_run_compose.export_document``).
    Returns ``{addresses: [...]}``, or ``{__error__: str}`` when the composite does not build or export."""
    try:
        from vivarium_workbench.lib.remote_run_compose import document_addresses

        return {"addresses": document_addresses(_export_for_compose((params or {}).get("ref")))}
    except Exception as e:  # noqa: BLE001 - the caller reads the reason; a composite that cannot export is the run's to report
        return {"__error__": str(e)}


def _composite_export(params: dict) -> dict:
    """The compose-api document of composite ``ref`` with parameter ``overrides``, without running it.
    Returns ``{document, addresses, emitters}``, or ``{__error__: str}``."""
    params = params or {}
    try:
        from vivarium_workbench.lib.remote_run_compose import document_addresses, top_level_emitters

        document = _export_for_compose(params.get("ref"), params.get("overrides") or None)
        return {"document": document, "addresses": document_addresses(document),
                "emitters": top_level_emitters(document)}
    except ModuleNotFoundError as e:
        if (e.name or "").split(".")[0] != "vivarium_workbench":
            return {"__error__": str(e)}
        return {"__error__": f"the workspace's own Python environment ({sys.executable}) does not have vivarium-workbench, "
                             "which the export runs with: install it there, or export from a copy of the workspace that "
                             "has no .venv"}
    except Exception as e:  # noqa: BLE001 - the caller reads the reason
        return {"__error__": str(e)}


def _composite_contract_audit(params: dict) -> dict:
    """Real composite-level contract audit (Phase 1 per-process roll-up + Phase 2
    wiring/interface audit) for the composite ``ref``/``id``.

    Builds the composite's core + a live ``Composite`` (so ``process_paths``
    carries resolved port-type schemas and wiring), then delegates to
    :func:`viva_core.composite_audit.audit_composite`. Runs here in
    the warm worker because it needs ``build_core`` / ``apply_core_extensions``.

    Returns the audit dict (``{status, grade, processes, wiring, ...}``) with the
    ``id`` echoed; degrades to ``{"status": "unavailable", "notice": ...}`` for
    an unresolvable id or a build failure — never raises."""
    ref = (params or {}).get("ref") or (params or {}).get("id")
    raw_ov = (params or {}).get("overrides") or {}
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)

    def _done(audit: dict) -> dict:
        audit = dict(audit or {})
        audit["id"] = ref
        return audit

    try:
        from bigraph_schema import allocate_core
        from process_bigraph import Composite
        from viva_core.composite_audit import audit_composite
    except Exception as e:  # noqa: BLE001 — bigraph-schema too old / import error
        return _done({"status": "unavailable",
                      "notice": f"contract-audit machinery unavailable: {e}"})

    core = None
    comp = None
    # --- Generator composite (preferred: carries core_extensions) ---
    try:
        from process_bigraph.composite_generator import (
            _REGISTRY, apply_core_extensions, build_generator,
        )
        _ensure_generators_discovered()
        entry = _REGISTRY.get(ref)
        if entry is not None:
            overrides = ({k: v for k, v in raw_ov.items() if k in (entry.parameters or {})}
                         if isinstance(raw_ov, dict) else {})
            core = apply_core_extensions(entry, allocate_core())
            comp = Composite({"state": build_generator(entry, overrides or None)}, core=core)
    except Exception as e:  # noqa: BLE001
        return _done({"status": "unavailable", "notice": f"composite build failed: {e}"})

    # --- Static composite spec (<pkg>.composites.<stem>) ---
    if comp is None:
        try:
            package_name, _pkgs, _ws = _workspace_meta(_workspace)
            core = __import__(f"{package_name}.core", fromlist=["build_core"]).build_core()
            from vivarium_workbench.lib.composite_resolve import resolve_composite
            from pathlib import Path as _Path
            resolved = resolve_composite(_Path(_workspace), ref, raw_ov or None)
            state = (resolved or {}).get("state")
            if not state:
                return _done({"status": "unavailable",
                              "notice": "composite id not resolvable to a built state"})
            comp = Composite({"state": state}, core=core)
        except Exception as e:  # noqa: BLE001
            return _done({"status": "unavailable", "notice": f"composite build failed: {e}"})

    audit = dict(audit_composite(core, comp) or {})
    # Additive coupling surface: per-store resolved guarantees + shift obligations
    # from process-bigraph's wire-check kernel (release-gated; degrades to
    # {"status": "unavailable"} on an old pb or a non-built composite).
    from vivarium_workbench.lib.composite_coupling import coupling_report
    audit["coupling"] = coupling_report(comp)
    return _done(audit)


def _resolve_inner_composite_state(params: dict) -> dict:
    """Drill into a Composite Process: return the loom state of the inner
    ``Composite`` embedded at ``hops`` under generator ``ref``.

    ``params`` = ``{ref, hops}`` where ``hops`` is a list of node paths (each a
    list of key segments, as ``convert.ts`` emits), one per drill level. The
    root generator is instantiated (``apply_core_extensions`` → ``build_generator``
    → ``Composite``); for each hop we navigate to that node's live instance, take
    its inner composite (``_inner_composite_of`` — ``inner_composite()`` /
    ``Composite`` self / wrapped attr), and recurse. The final inner composite's
    ``state`` is summarized + doc-decorated (its own Composite Processes flagged,
    so drilling continues all the way down) and returned as ``{state, crumbs}``.

    Returns ``{__not_registered__}`` (bad ref), ``{__error__}`` (bad hop / not a
    composite process), or ``{__build_error__}`` (instantiation raised)."""
    ref = (params or {}).get("ref")
    hops = (params or {}).get("hops") or []
    _raw_ov = (params or {}).get("overrides") or {}
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)
    try:
        from process_bigraph.composite_generator import (
            _REGISTRY, apply_core_extensions, build_generator,
        )
        from bigraph_schema import allocate_core
        from process_bigraph import Composite
    except Exception as e:  # noqa: BLE001
        return {"__build_error__": str(e)}
    _ensure_generators_discovered()
    entry = _REGISTRY.get(ref)
    if entry is None:
        return {"__not_registered__": True}
    # Filter overrides to the generator's DECLARED params (a stray key like the
    # config's `_note` makes build_generator raise) and drop ""-valued fields
    # (an empty Configure field = unset) — same normalization as the
    # composite-state build path.
    overrides = ({k: v for k, v in _raw_ov.items()
                  if k in (entry.parameters or {}) and v != ""} or None
                 if isinstance(_raw_ov, dict) else None)
    try:
        core = apply_core_extensions(entry, allocate_core())
        # Build the ROOT with overrides so its config-applied wiring (e.g. the
        # batch's `batch_runner`) is present for `hops` to navigate into.
        doc = build_generator(entry, overrides, core=core)
        state = doc["state"] if isinstance(doc, dict) and "state" in doc else doc
        cur = Composite({"state": state}, core=core)
        crumbs: list = []
        for hop in hops:
            node = _nav_state(cur.state, hop)
            if not isinstance(node, dict):
                return {"__error__": f"path not found: {hop}"}
            inner, build_err = _inner_composite_of_verbose(node.get("instance"))
            if inner is None:
                # A composite process whose inner build RAISED (e.g. a stale
                # ParCa cache) is reported with its real reason so the loom can
                # show something actionable ("rebuild the cache") instead of a
                # misleading "not a composite process" + a futile retry.
                if build_err is not None:
                    return {"__build_error__": build_err}
                return {"__error__": f"not a composite process: {hop}"}
            crumbs.append(hop[-1] if hop else "?")
            cur = inner
        inner_doc = _summarize_large_values(cur.state)
        # Restore spec-form _type + string address on the live process nodes so
        # the inner composite renders as a true process/store graph (not all
        # stores), and so _attach_process_docs / composite-process flagging work.
        _tag_inner_process_nodes(inner_doc)
        icore = getattr(cur, "core", None) or core
        _attach_process_docs(inner_doc, get_core=lambda: icore)
        _render_port_schemas(inner_doc)
        return {"state": inner_doc, "crumbs": crumbs}
    except Exception as e:  # noqa: BLE001
        return {"__build_error__": str(e)}


# --- observables (spec §11): build + available_observables + validate, all
#     in-worker (available_observables/validate_readouts need the live core +
#     polars, which live here). The workbench owns spec-file resolution and hands
#     us either a generator `ref` or an inline resolved `{state, schema}`. --------
_OBS_LINEAGE_AGENT_RE = None  # compiled lazily (re import kept local to workers)


def _obs_resolve_registry_ref(ref: str, keys):
    """Resolve a short composite ``ref`` to a canonical registry key by matching
    the trailing ``.composites.<slug>`` segment (else the last dotted segment),
    preferring the shortest match. Port of
    observables_views._resolve_registry_ref."""
    keys = list(keys)
    if ref in keys:
        return ref
    def tail(k):
        return k.rsplit(".composites.", 1)[-1] if ".composites." in k else k.rsplit(".", 1)[-1]
    rt = tail(ref)
    matches = [k for k in keys if tail(k) == rt]
    return min(matches, key=len) if matches else None


def _obs_augment_lineage_aliases(available: dict) -> dict:
    """Strip a leading ``agents.<n>.`` from every leaf/catalog key and add the
    remainder as an alias (whole-cell composites nest the cell under
    ``agents.<n>.`` but studies author bare single-cell paths). Only a leading
    ``agents.<n>.`` is stripped, never an arbitrary suffix, so a genuinely-absent
    observable still fails to match. Port of
    observables_views.augment_lineage_aliases (the agent-structure convention
    lives in the dashboard worker, not the general validator)."""
    import re
    global _OBS_LINEAGE_AGENT_RE
    if _OBS_LINEAGE_AGENT_RE is None:
        _OBS_LINEAGE_AGENT_RE = re.compile(r"^agents\.\d+\.(.+)$")
    leaves = list(available.get("leaves", []) or [])
    catalogs = dict(available.get("catalogs", {}) or {})
    seen = set(leaves)
    extra = []
    for leaf in leaves:
        m = _OBS_LINEAGE_AGENT_RE.match(leaf)
        if m and m.group(1) not in seen:
            extra.append(m.group(1))
            seen.add(m.group(1))
    for key, val in list(catalogs.items()):
        m = _OBS_LINEAGE_AGENT_RE.match(key)
        if m:
            catalogs.setdefault(m.group(1), val)
    return {"leaves": leaves + extra, "catalogs": catalogs}


def _obs_build_core():
    """Best-effort workspace ``build_core()`` for LabeledArray catalog resolution
    — tolerated if it fails (None; only static catalogs degrade)."""
    try:
        package_name, _pkgs, _ws = _workspace_meta(_workspace)
        mod = __import__(f"{package_name}.core", fromlist=["build_core"])
        return mod.build_core()
    except Exception:  # noqa: BLE001
        return None


def _obs_available(params: dict) -> dict:
    """Compute ``available_observables`` for a composite named by ``ref`` (a
    registered generator) OR given inline as ``{state, schema}`` (a resolved spec
    doc the workbench parsed). Returns ``{leaves, catalogs}`` on success, else a
    sentinel: ``{__no_validator__}`` / ``{__not_registered__}`` / ``{__build_error__}``
    / ``{__introspect_error__}``. Faithful to
    observables_views.build_composite_state_for_observables + available_observables."""
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)
    try:
        from viva_core.readout_validation import available_observables
    except Exception as e:  # noqa: BLE001
        return {"__no_validator__": str(e)}

    core = _obs_build_core()
    ref = (params or {}).get("ref")
    if ref is not None:
        # Generator branch: resolve via the live registry (+ short-ref alias).
        entry = None
        apply_core_extensions = None
        build_generator = None
        try:
            from process_bigraph.composite_generator import (
                _REGISTRY,
                apply_core_extensions as _ace,
                build_generator as _bg,
            )
            apply_core_extensions, build_generator = _ace, _bg
            _ensure_generators_discovered()
            entry = _REGISTRY.get(ref)
            if entry is None:
                canon = _obs_resolve_registry_ref(ref, _REGISTRY.keys())
                if canon is not None:
                    entry = _REGISTRY.get(canon)
        except ImportError:
            entry = None
        if entry is None:
            return {"__not_registered__": True}
        if core is not None and apply_core_extensions is not None:
            try:
                core = apply_core_extensions(entry, core)
            except Exception:  # noqa: BLE001
                pass
        try:
            doc = build_generator(entry, core=core)
        except Exception as e:  # noqa: BLE001
            return {"__build_error__": f"generator build failed: {e}"}
        if isinstance(doc, dict) and isinstance(doc.get("state"), dict):
            state, schema = doc["state"], doc.get("schema")
        else:
            state, schema = doc, None
    else:
        # Static branch: the workbench already resolved the spec file.
        state = (params or {}).get("state")
        schema = (params or {}).get("schema")

    # #1471: realize the composite before collecting leaves. Both branches above
    # hand us a raw generator *document* (build_generator output, or a parsed spec
    # file), not a built composite. A store the document declares empty but that a
    # process fills through its OUTPUT wires (e.g. ``vitals: {}`` written as
    # ``vitals/<name>``) has no leaves in the document — so every such readout is
    # flagged ``not_in_structure`` (never-fabricate), which permanently blocks the
    # check-observables hard gate. Walking the raw document also surfaces the
    # process node's own ``outputs``/``address``/``interval`` dict keys as if they
    # were stores. ``Composite(...)`` runs ``initial_state()`` + the link_state
    # pass, materialising the output-wired stores and dropping the process-node
    # internals, so ``available_observables`` sees the REALIZED state tree its
    # docstring asks for. Pre-filling the document is NOT an option (document
    # values override ``initial_state()``). Realize only when a core is available;
    # with no core we cannot build, so fall back to the raw document (the same
    # degraded path static catalogs already take when ``_obs_build_core`` is None).
    if core is not None:
        try:
            from process_bigraph import Composite
            state = Composite({"state": state}, core=core).state
        except Exception as e:  # noqa: BLE001
            return {"__build_error__": f"composite realization failed: {e}"}

    try:
        available = available_observables(core, state, schema)
    except Exception as e:  # noqa: BLE001
        return {"__introspect_error__": f"observable introspection failed: {e}"}
    # Realizing the composite (above) introduces the framework's always-emitted
    # ``global_time`` clock store. It is not a scientific observable a study
    # readout targets — it is universally special-cased as the trajectory time
    # axis (pinned in the composite card, SKIP-listed by the explorer) — and the
    # raw-document path this replaces never surfaced it, so drop it to keep the
    # observables list unchanged except for the now-visible output-wired stores.
    leaves = [leaf for leaf in (available.get("leaves", []) or []) if leaf != "global_time"]
    return {"leaves": leaves,
            "catalogs": available.get("catalogs", {}) or {}}


def _observables(params: dict) -> dict:
    """``{ref}`` or ``{state, schema}`` → ``{leaves, catalogs}`` (or a sentinel)."""
    return _obs_available(params)


def _study_readout_check(params: dict) -> dict:
    """Validate a study's readouts against its composite's real structure
    (never-fabricate guard). Params carry the study ``spec`` inline plus the
    composite as ``ref`` or ``{state, schema}``. Returns ``{readouts}`` on
    success, else a sentinel (``__not_registered__`` / ``__build_error__`` /
    ``__no_validator__`` / ``__validate_error__``)."""
    spec = (params or {}).get("spec") or {}
    avail = _obs_available(params)
    if any(k.startswith("__") for k in avail):
        return avail  # not_registered / build_error / no_validator / introspect_error
    try:
        from viva_core.readout_validation import validate_readouts
    except Exception as e:  # noqa: BLE001
        return {"__no_validator__": str(e)}
    try:
        augmented = _obs_augment_lineage_aliases(avail)
        results = validate_readouts(spec, available=augmented)
    except Exception as e:  # noqa: BLE001
        return {"__validate_error__": f"readout validation failed: {e}"}
    return {"readouts": results}


def _composites_full() -> dict:
    """The full ``GET /api/composites`` payload (``{"composites": [...]}``) built
    in the WARM pooled worker, so the workspace package + build_core imports are
    paid ONCE and reused — instead of a fresh per-request subprocess that
    re-imports everything (~8s cold, and the source of the recurring CI timeout).
    Best-effort; a build failure returns ``{"composites": [], "error": ...}``."""
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)
    try:
        from pathlib import Path as _Path
        from viva_core.composite_lookup import composites_data
        return composites_data(_Path(_workspace))
    except Exception as e:  # noqa: BLE001
        return {"composites": [], "error": f"composites_data failed: {e}"}


def _discover_composites() -> dict:
    """Generator composite entries for this environment (spec §11).

    Imports the workspace package + runs viva_superpowers generator discovery in
    THIS process, returning the raw ``{gid: entry}`` **generator** half as JSON
    (the workbench keeps its pure FS/YAML spec scan + dedup and merges these in).
    So the HTTP process no longer imports/executes ``@composite_generator``
    modules to build `discover_all_composites` / `known_composite_ids`."""
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)

    reg_keys: list = []
    try:
        from process_bigraph.composite_generator import _REGISTRY
        _ensure_generators_discovered()
        reg_keys = list(_REGISTRY.keys())
    except Exception:  # noqa: BLE001
        pass

    out: dict = {}
    try:
        from process_bigraph.composite_discovery import discover_all
        merged = discover_all() or {}
    except Exception:  # noqa: BLE001 — no generator discovery available → spec-only
        merged = {}
    for gid, entry in merged.items():
        if isinstance(entry, dict) and entry.get("kind") == "generator":
            # #1574: do NOT build the composite document here just to count its
            # process/step nodes. Building runs the generator's BODY, and a
            # generator body may do arbitrary, expensive work with on-disk side
            # effects (v2ecoli's `parca_prep` kicks off a full ParCa inside its
            # body — ~163s, ~4.5 GB of untracked files — on a workspace with no
            # cache). A read-only listing must never execute a generator body.
            #
            # The process count is not available as declared metadata, so it is
            # computed lazily OFF the listing path: the frontend fills each
            # card's "· N processes" badge on demand via /api/composite-resolve
            # when (and only when) that specific card is viewed (see
            # static/composite-card.js `_ensureCompositeProcCount`). Leaving
            # n_processes None here triggers exactly that lazy fallback.
            n_proc = None
            out[gid] = {
                "name": entry.get("name"),
                "description": entry.get("description", ""),
                "parameters": entry.get("parameters") or {},
                "module": entry.get("module"),
                "default_n_steps": entry.get("default_n_steps"),
                "visualizations": list(entry.get("visualizations") or []),
                # Modeling-provenance metadata (process-bigraph methods/fidelity)
                # so the HTTP process can report how a composite is built + its
                # fidelity without importing @composite_generator modules.
                "methods": list(entry.get("methods") or []),
                "fidelity": entry.get("fidelity") or "",
                "n_processes": n_proc,
            }
    # Belt-and-suspenders: any registry key discover_all missed (mirrors the old
    # known_composite_ids direct-registry union).
    for gid in reg_keys:
        out.setdefault(gid, {"name": None, "description": "", "parameters": {},
                             "module": None, "default_n_steps": None, "visualizations": [],
                             "methods": [], "fidelity": ""})
    return {"generators": out}


def _validate_generated_visualization(params: dict) -> dict:
    """Smoke-test a just-accepted generated visualization module (spec §11), in
    the workspace's env (import-verify → `build_core()` → class discovery) — the
    write-path equivalent of the old in-process ``visualization_accept`` verify.
    A warm worker may already hold the module, so **reload** it (picks up an edit).
    Returns ``{"ok": True}`` or a structured ``{"error", "code"}`` (import_failed /
    build_core_failed / class_not_found) — the workbench maps ``error`` to a 500."""
    import importlib

    pkg = (params or {}).get("pkg") or ""
    snake = (params or {}).get("module") or ""
    class_name = (params or {}).get("class_name") or ""
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)

    mod_name = f"{pkg}.visualizations.{snake}"
    try:
        if mod_name in sys.modules:
            importlib.reload(sys.modules[mod_name])
        else:
            __import__(mod_name)
        pkg_viz_mod = f"{pkg}.visualizations"
        if pkg_viz_mod in sys.modules:
            importlib.reload(sys.modules[pkg_viz_mod])
    except Exception as e:  # noqa: BLE001
        return {"error": f"generated file failed to import: {type(e).__name__}: {e}",
                "code": "import_failed"}

    # Invalidate the cached base core so build_core re-walks the new module.
    try:
        import bigraph_schema.core as _bsc
        _bsc._cached_base_core = None
    except Exception:  # noqa: BLE001
        pass
    try:
        core_module = __import__(f"{pkg}.core", fromlist=["build_core"])
        core_module.build_core()
    except Exception as e:  # noqa: BLE001
        return {"error": ("workspace build_core() failed after importing the generated "
                          f"file: {type(e).__name__}: {e}"), "code": "build_core_failed"}

    if class_name:
        found = False
        mod = sys.modules.get(mod_name)
        if mod is not None:
            for attr_val in vars(mod).values():
                if not isinstance(attr_val, type):
                    continue
                if getattr(attr_val, "__name__", None) != class_name:
                    continue
                marker = getattr(attr_val, "is_visualization", None)
                if callable(marker):
                    try:
                        if marker() is True:
                            found = True
                            break
                    except Exception:  # noqa: BLE001
                        pass
                if not found:
                    try:
                        from process_bigraph.visualization import Visualization as _VizBase
                        if issubclass(attr_val, _VizBase) and attr_val is not _VizBase:
                            found = True
                            break
                    except ImportError:
                        pass
        if not found:
            return {"error": (f"class {class_name!r} not found in generated file after "
                              "import; check the @as_visualization name= argument matches"),
                    "code": "class_not_found"}
    return {"ok": True}


def _run_study_analyses(params: dict) -> dict:
    """Run a study's ``spec.analyses`` over its parquet output, in the workspace
    env. Returns ``{"written": [paths], "errors": [dicts]}`` — never raises.

    Two kinds of analysis are dispatched, partitioned by base class:

    - **Generic** record-based analyses — ``discovery_engine.integration.post_sim.AnalysisStep``
      subclasses (e.g. viva-simularium's ``SimulariumAnalysis``) — run directly
      over a ``ResultsHandle`` built from the run's emitter output. These need no
      v2ecoli, so a plain workspace's analyses run in the flush. See
      ``_run_generic_analyses``.
    - **v2ecoli** live-``conn`` analyses (``Analysis`` subclasses) — run through
      v2ecoli's ``run_analyses`` scale machinery as before. See
      ``_run_v2ecoli_analyses``; only reached when such an entry is present, so
      v2ecoli's absence never blocks a generic-only study.
    """
    import time

    p = params or {}
    entries = list(p.get("entries") or [])
    sweep_dir = p.get("sweep_dir")
    sim_data_path = p.get("sim_data_path")
    # Generic (record-based) analyses read whatever persistent store the run
    # wrote, via ResultsHandle: store_paths (parquet dir or sqlite .db) +
    # simulation_id (for sqlite). Falls back to sweep_dir when not provided.
    store_paths = list(p.get("store_paths") or ([sweep_dir] if sweep_dir else []))
    simulation_id = p.get("simulation_id")
    output_dir = p.get("output_dir")
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)
    if not entries:
        return {"written": [], "errors": []}

    t_start = time.time()

    # Partition entries by base class. Resolve names from the shared
    # viva_superpowers registry (into which BOTH record-based AnalysisStep and
    # v2ecoli's live-conn Analysis subclasses register); a record-based
    # AnalysisStep that is NOT a live-conn Analysis takes the generic path.
    generic: list = []      # (name, params, cls)
    remaining: list = []    # entries handed to the v2ecoli path
    try:
        from discovery_engine.integration.post_sim import (
            ANALYSIS_REGISTRY as _VIVA_REG,
            AnalysisStep as _AStep,
            Analysis as _LiveAnalysis,
        )
    except Exception:  # noqa: BLE001 — viva_superpowers should be present; degrade to v2ecoli-only
        _VIVA_REG, _AStep, _LiveAnalysis = {}, None, None

    for entry in entries:
        name = entry.get("name")
        if not name:
            continue
        cls = _VIVA_REG.get(name) if _VIVA_REG else None
        if (cls is not None and _AStep is not None
                and issubclass(cls, _AStep)
                and not (_LiveAnalysis is not None and issubclass(cls, _LiveAnalysis))):
            generic.append((name, dict(entry.get("params") or {}), cls))
        else:
            remaining.append(entry)

    written: list = []
    errors: list = []

    if generic:
        gw, ge = _run_generic_analyses(
            generic, store_paths, simulation_id, output_dir, sim_data_path, t_start)
        written += gw
        errors += ge

    if remaining:
        vw, ve = _run_v2ecoli_analyses(remaining, sweep_dir, sim_data_path, t_start)
        written += vw
        errors += ve

    # De-dup written paths (generic + v2ecoli both scan sd/viz) preserving order.
    seen: set = set()
    written = [w for w in written if not (w in seen or seen.add(w))]
    return {"written": written, "errors": errors}


def _run_generic_analyses(generic: list, store_paths, simulation_id, output_dir,
                          sim_data_path, t_start) -> tuple:
    """Run record-based ``AnalysisStep`` analyses over a ``ResultsHandle`` built
    from the run's persistent store — ``store_paths`` (a parquet dir or a sqlite
    ``.db``, backend auto-detected) + ``simulation_id`` (for sqlite). Each writes
    into ``output_dir`` (default ``output_path``), which the flush collects.
    Returns ``(written, errors)``; each analysis is isolated so one failure never
    blocks the others."""
    from pathlib import Path
    if not store_paths:
        return [], [{"error": "no store path for generic analyses"}]
    try:
        from discovery_engine.integration.post_sim import ResultsHandle
        from bigraph_schema import allocate_core
    except Exception as exc:  # noqa: BLE001
        return [], [{"error": f"viva_superpowers post-sim unavailable: {exc}"}]

    if output_dir:
        out_dir = Path(output_dir)
    else:
        base = Path(store_paths[0])
        out_dir = (base if base.is_dir() else base.parent) / "viz"
    out_dir.mkdir(parents=True, exist_ok=True)
    handle = ResultsHandle(paths=list(store_paths), sim_data_ref=sim_data_path,
                           simulation_id=simulation_id)
    core = allocate_core()

    errors: list = []
    for name, aparams, cls in generic:
        # Default the output into the study's viz dir so it's collected + the
        # Simularium tool finds it.
        aparams.setdefault("output_path", str(out_dir / name))
        try:
            step = cls(aparams, core=core)
            step.update({"results": handle})
        except Exception as exc:  # noqa: BLE001 — isolate per analysis
            import traceback
            errors.append({"analysis": name,
                           "error": f"{type(exc).__name__}: {exc}",
                           "traceback": traceback.format_exc()})

    written = [str(f) for f in out_dir.iterdir()
               if f.is_file() and f.stat().st_mtime >= t_start]
    return written, errors


def _run_v2ecoli_analyses(entries: list, sweep_dir, sim_data_path, t_start) -> tuple:
    """Run v2ecoli live-``conn`` analyses through the scale machinery. Returns
    ``(written, errors)``. Unchanged behavior from the pre-generic dispatch,
    reached only when a non-generic (v2ecoli) analysis entry is present."""
    import traceback
    from pathlib import Path

    # Import the analyses PACKAGE first (best-effort): ANALYSIS_REGISTRY is filled
    # by each analysis module's import-time self-registration.
    try:
        import v2ecoli.workflow.analyses  # noqa: F401
    except Exception:  # noqa: BLE001
        pass
    try:
        from v2ecoli.workflow.analysis import ANALYSIS_REGISTRY
    except ImportError:
        return [], [{"error": "v2ecoli not installed; cannot resolve analysis scales"}]

    analysis_options: dict = {}
    build_errors: list = []
    for entry in entries:
        name = entry.get("name")
        if not name:
            continue
        step_cls = ANALYSIS_REGISTRY.get(name)
        if step_cls is None:
            build_errors.append({"analysis": name,
                                 "error": f"unknown analysis {name!r} (not in ANALYSIS_REGISTRY)"})
            continue
        scale = getattr(step_cls, "scale", None)
        if not scale:
            build_errors.append({"analysis": name,
                                 "error": f"analysis {name!r} has no scale attribute"})
            continue
        analysis_options.setdefault(scale, {})[name] = entry.get("params") or {}
    if not analysis_options:
        return [], build_errors

    try:
        from v2ecoli.workflow.analysis_runner import run_analyses
        results = run_analyses(str(sweep_dir), analysis_options, sim_data_path=sim_data_path)
        written: list = []
        sd = Path(sweep_dir)
        for sub in ("ptools", "viz"):
            sub_dir = sd / sub
            if sub_dir.is_dir():
                for f in sub_dir.iterdir():
                    if f.is_file() and f.stat().st_mtime >= t_start:
                        written.append(str(f))
        analysis_json = sd / "analysis.json"
        if analysis_json.is_file() and analysis_json.stat().st_mtime >= t_start:
            written.append(str(analysis_json))
        errors = list(build_errors)
        for scale_results in results.values():
            for aname, groups in (scale_results or {}).items():
                for gstr, val in (groups or {}).items():
                    if isinstance(val, dict) and "error" in val:
                        errors.append({"analysis": aname, "group": gstr, "error": val["error"]})
        return written, errors
    except Exception as exc:  # noqa: BLE001 — never crash the run
        return [], [{"error": f"_run_study_analyses failed: {type(exc).__name__}: {exc}",
                     "traceback": traceback.format_exc()}]


def _run_investigation_analysis(params: dict) -> dict:
    """Run ONE investigation-level Analysis directly (investigation-as-composite
    design, §Architecture 2-3): the ``AnalysisStep`` dispatches here rather than
    through ``run_study_analyses``, which is structurally unusable for this case
    — its ``build_cell_records`` globs a study's ``history/**/*.pq`` sweep output
    and returns ``{}`` for an investigation dir, so the Analysis would silently
    never run (the #712 blocker). Here the Analysis is invoked directly:
    ``ANALYSIS_REGISTRY[name](config, core=allocate_core()).update()`` — no
    parquet, no scale lookup, no ``run_analyses`` sweep machinery.

    ``params``:
      - ``workspace`` (str) — the workspace root (used only to import the
        workspace's own package, matching ``_run_study_analyses``).
      - ``name`` (str, required) — the ``ANALYSIS_REGISTRY`` key.
      - ``config`` (dict) — the Analysis's ``config_schema`` payload (e.g. for a
        config-only Analysis like ``comparison_matrix``, ``config_verdicts`` +
        whatever else it declares).
      - ``report_dir`` (str, required) — directory each string-valued output is
        written into, as ``<report_dir>/<name>_<key>.html`` (created if absent).

    Returns ``{"written": [paths], "errors": [dicts]}``. NEVER raises — an
    unknown ``name``, a missing/failed ``ANALYSIS_REGISTRY`` import, a bad
    ``config``, or a raising ``update()`` all land in ``errors`` instead.
    """
    import traceback
    from pathlib import Path

    p = params or {}
    workspace = p.get("workspace") or _workspace
    name = p.get("name")
    config = p.get("config") if isinstance(p.get("config"), dict) else {}
    report_dir = p.get("report_dir")

    if not name:
        return {"written": [], "errors": [{"error": "missing name"}]}
    if not report_dir:
        return {"written": [], "errors": [{"error": "missing report_dir"}]}

    if workspace and workspace not in sys.path:
        sys.path.insert(0, workspace)
    _import_workspace_package(workspace)

    try:  # best-effort self-registration; kept separate so absent/faked v2ecoli
        import v2ecoli.workflow.analyses  # noqa: F401
    except Exception:  # noqa: BLE001 — reaches the lookup below regardless
        pass
    try:
        from v2ecoli.workflow.analysis import ANALYSIS_REGISTRY
    except ImportError as exc:
        return {"written": [], "errors": [
            {"error": f"v2ecoli not installed; cannot resolve analysis {name!r}: "
                      f"{type(exc).__name__}: {exc}"}]}

    step_cls = ANALYSIS_REGISTRY.get(name)
    if step_cls is None:
        return {"written": [], "errors": [
            {"error": f"unknown analysis {name!r} (not in ANALYSIS_REGISTRY)"}]}

    try:
        from bigraph_schema import allocate_core
        step = step_cls(config, core=allocate_core())
        outputs = step.update() or {}
    except Exception as exc:  # noqa: BLE001 — never crash the run
        return {"written": [], "errors": [
            {"analysis": name,
             "error": f"{type(exc).__name__}: {exc}",
             "traceback": traceback.format_exc()}]}

    written: list = []
    errors: list = []
    try:
        out_dir = Path(report_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        for key, value in outputs.items():
            if not isinstance(value, str):
                continue
            out_file = out_dir / f"{name}_{key}.html"
            out_file.write_text(value, encoding="utf-8")
            written.append(str(out_file))
    except Exception as exc:  # noqa: BLE001 — never crash the run
        errors.append({"analysis": name,
                       "error": f"write failed: {type(exc).__name__}: {exc}",
                       "traceback": traceback.format_exc()})

    return {"written": written, "errors": errors}


#: How much of a failed launch's stdout/stderr to keep, from the END -- a
#: traceback is at the tail, and the interesting part of a truncated log almost
#: never is at the head.
_LAUNCH_OUTPUT_TAIL = 4000


def _declared_variant_names(ws_root, study_slug: str) -> list:
    """Best-effort: the variant names declared in a study's ``study.yaml``
    (v3 top-level ``variants:`` list, or v4 ``conditions.variants:`` projected
    onto that legacy shape) — mirrors exactly how
    ``vivarium_workbench.lib.study_runs.run_study_variant`` loads + projects
    the spec, so a variant name returned here is guaranteed resolvable by it.

    Used by ``_run_study`` to default ``run_spec["variants"]`` to "every
    declared variant" when the caller doesn't name any explicitly (the
    ``StudyStep`` composite-dispatch shape never does — see module docstring
    below). Never raises: any missing/unreadable study.yaml, or an import/
    projection failure, yields an empty list (baseline-only), same as if the
    study genuinely declares no variants.
    """
    try:
        from vivarium_workbench.lib import study_runs as _study_runs
        from vivarium_workbench.lib import study_spec as _study_spec
        from viva_core.spec_migration import migrate_v2_to_v3
        import yaml as _yaml

        study_dir = _study_runs._resolve_study_dir(ws_root, study_slug)
        sf = _study_spec.study_spec_file(study_dir)
        if not sf.is_file():
            return []
        spec = _yaml.safe_load(sf.read_text(encoding="utf-8")) or {}
        spec = migrate_v2_to_v3(spec)
        if spec.get("schema_version") == 4 and isinstance(spec.get("conditions"), dict):
            from vivarium_workbench.lib.investigations import (
                _project_v4_redesign_to_legacy_view,
            )
            spec = _project_v4_redesign_to_legacy_view(spec)
        return [
            v.get("name") for v in (spec.get("variants") or [])
            if isinstance(v, dict) and v.get("name")
        ]
    except Exception:  # noqa: BLE001 — best-effort; never blocks the run
        return []


def _study_precheck(params: dict) -> dict:
    """Would this study be refused for scale if run here? Arithmetic only.

    §12 says the worker is not a runner — this does not run anything. It reads a
    study spec and multiplies two declared numbers, which is exactly the kind of
    interactive question the worker exists to answer.

    It exists because the SAME check already runs inside `launch_into_study`, and
    by then it is too late to be useful: the worker is occupied, and the refusal
    comes back as an entry in a harvest's ``errors[]`` — which under the task
    tier's own semantics reads as "the science failed" when it actually means
    "you sent this to the wrong tier". Asking first lets the tier refuse the
    submission instead of mis-reporting it.

    ``params``: ``{workspace, study_slug}``, plus any of the run knobs
    (``n_seeds``, ``n_generations``) a caller intends to override with.

    Returns ``{declared, budget, exceeds, hint}``. Never raises: a study that
    cannot be read is reported as not-exceeding, because silence is not a claim
    of scale (the same rule `_declared_scale_exceeds_budget` follows).
    """
    from pathlib import Path

    import yaml

    from vivarium_workbench.lib.study_runs import (
        _SCALE_BUDGET_DEFAULT,
        _SCALE_BUDGET_ENV,
        _declared_scale_exceeds_budget,
        _resolve_study_dir,
    )

    p = params or {}
    slug = str(p.get("study_slug") or "").strip()
    ws_root = Path(str(p.get("workspace") or _workspace or "."))

    # Start from the caller's own knobs, then fall back to what the study
    # declares. A caller overriding n_seeds upward must be judged on the value
    # they sent, not on the spec's.
    knobs = {k: p[k] for k in ("n_seeds", "n_generations") if p.get(k) is not None}
    if slug and not knobs:
        try:
            spec_file = _resolve_study_dir(ws_root, slug) / "study.yaml"
            spec = yaml.safe_load(spec_file.read_text(encoding="utf-8")) or {}
            for entry in list(spec.get("baseline") or []) + list((spec.get("conditions") or {}).values()):
                if not isinstance(entry, dict):
                    continue
                declared_params = entry.get("params") or {}
                for key in ("n_seeds", "n_generations"):
                    if declared_params.get(key) is not None and key not in knobs:
                        knobs[key] = declared_params[key]
        except Exception:  # noqa: BLE001 - an unreadable spec is not a scale claim
            knobs = {}

    exceeds = _declared_scale_exceeds_budget(knobs)
    if exceeds is None:
        def _one(key: str) -> int:
            try:
                return max(1, int(knobs.get(key) or 1))
            except (TypeError, ValueError):
                return 1

        return {
            "declared": _one("n_seeds") * _one("n_generations"),
            "budget": _SCALE_BUDGET_DEFAULT,
            "exceeds": False,
            "hint": "",
        }
    declared, budget = exceeds
    return {
        "declared": declared,
        "budget": budget,
        "exceeds": True,
        "hint": (
            f"{slug or 'this study'} declares {declared} simulations, over the "
            f"{budget} an env worker may take. Dispatch it to Batch instead, or "
            f"raise {_SCALE_BUDGET_ENV}."
        ),
    }


def _qualify_verdict_on_incomplete_evidence(result: dict) -> None:
    """Stop a harvest presenting a verdict as if the failed runs had happened.

    A conclusion card is computed by `build_conclusion_verdict`, which is pure
    and spec-derived: it answers *what does this study's evidence chain say*, and
    it is correct in that frame. A run harvest asks a different question —
    *what did this run establish* — and answering the first while reporting
    failures for the second is how a card reading `overall: within_tol` ended up
    attached to a run where two of three conditions never executed.

    Observed on dev: a study whose baseline succeeded and whose two variants both
    failed came back with `"overall": "within_tol"`, because one spec-derived
    track was PASS and `overall` is the worst of the tracks. Nothing lied; the
    card simply was not answering the question its position implied.

    So qualify it HERE, in the harvest, and leave the card on disk untouched —
    the artifact is not wrong and rewriting someone else's science is not this
    function's business. `overall` becomes `ungraded`, which is the existing
    vocabulary's own word for "not graded", and the original is preserved so
    nothing is lost.
    """
    verdict = result.get("verdict")
    errors = result.get("errors") or []
    if not isinstance(verdict, dict) or not errors:
        return
    stages = [e.get("stage") for e in errors if isinstance(e, dict) and e.get("stage")]
    # A verdict is about the science. Failures in READING the verdict, or in
    # harvesting run refs, say nothing about whether the runs happened — they are
    # plumbing, and demoting the verdict for them would cry wolf.
    science_stages = [st for st in stages if st not in ("read_verdict", "harvest_run_refs")]
    if not science_stages:
        return
    verdict["evidence_incomplete"] = {
        "failed_stages": science_stages,
        "overall_before": verdict.get("overall"),
        "note": (
            f"{len(science_stages)} stage(s) of this run failed, so the evidence this "
            "verdict describes is not the evidence this run produced. The card on disk "
            "is unchanged; `overall` is reported as 'ungraded' here because a verdict "
            "over runs that did not happen is not a verdict."
        ),
    }
    verdict["overall"] = "ungraded"


def _run_study(params: dict) -> dict:
    """Run a Study's baseline (plus any ``run_spec``-named variants) TO
    COMPLETION, synchronously, in this worker process.

    This is the ``run_study`` worker capability from the investigation-as-
    composite design (§Architecture 2): the ``StudyStep`` blocks on this call
    as *its* async boundary, so — unlike the HTTP routes — there is nothing
    left to detach here.

    Reuses ``vivarium_workbench.lib.study_runs.run_study_baseline`` /
    ``run_study_variant`` verbatim for the composite/params/sim_name
    resolution + launch (both already resolve to a synchronous, BLOCKING
    ``subprocess.run(...)`` inside ``composite_subprocess.run_composite_subprocess``
    — there is no detach to undo; the HTTP routes that call them are plain
    (sync) FastAPI handlers that already block the calling thread until the
    subprocess exits and the full post-run flush — viz/analyses/outcomes/
    conclusion-card — has run). This function just calls them directly with
    ``ws_root`` from ``params``, then harvests the durable artifacts they
    wrote rather than trusting their transient response dicts:
      - run refs: rows from ``studies/<slug>/runs.db``'s ``runs_meta`` table
        for each ``simulation_id`` returned by a launch call;
      - verdict: the conclusion-card JSON
        (``<study_dir>/viz/report_card/conclusion.verdict.json``) the
        baseline/variant post-run flush writes via
        ``conclusion_card.write_conclusion_card``.

    ``params``:
      - ``workspace`` (str, required) — the workspace root. Falls back to
        this worker's own ``--workspace`` if omitted (they're normally the
        same environment; explicit in ``params`` for parity with the
        capability's documented contract).
      - ``study_slug`` (str, required) — the study to run.
      - ``run_spec`` (dict, optional):
          - ``composite`` — baseline entry name (default: baseline[0]).
          - ``steps`` — overrides ``params.n_steps`` for every launch.
          - ``overrides`` — param overrides layered onto the baseline entry.
          - ``variants`` — list of variant names (``spec.yaml`` ``variants[].name``)
            to also run, each via ``run_study_variant``. When the key is
            ABSENT entirely (e.g. the ``StudyStep`` composite dispatch, which
            only sends ``{workspace, study_slug}``), this DEFAULTS to every
            variant the study's ``study.yaml`` declares — matching the old
            ``prepare_investigation`` full-run behavior (baseline + every
            comparison variant), so composite-driven runs don't silently
            drop variants a ``comparative_visualizations`` overlay
            references. Pass an explicit empty list (``[]``) to run
            baseline-only.

    Returns ``{"run_refs": [...], "verdict": {...} | None, "errors": [...],
    "analyses": {name: <output dict incl. "verdict">, ...}}`` — the
    ``"analyses"`` key (store data-flow refactor, Task 1) is present only
    when the study's ``study.yaml`` declares an ``analyses:`` list; each
    entry is invoked directly (``ANALYSIS_REGISTRY[name]({**params,
    study_dir, runs_db}, core=allocate_core()).update()``), mirroring
    ``_run_investigation_analysis``, so a config study's comparison verdict
    (e.g. ``comparison_cards``) flows back in this reply instead of via
    disk. NEVER raises — a missing workspace/study, an unavailable
    ``vivarium_workbench.lib`` (this worker runs on the WORKSPACE's own
    interpreter, which may not have it installed), a failed baseline/variant
    launch, a harvest failure, or an analysis failure all land in ``errors``
    instead.
    """
    import sqlite3
    import traceback
    from pathlib import Path as _Path

    p = params or {}
    workspace = p.get("workspace") or _workspace
    study_slug = p.get("study_slug")
    run_spec = p.get("run_spec")
    if not isinstance(run_spec, dict):  # tolerate malformed caller input
        run_spec = {}

    result: dict = {"run_refs": [], "verdict": None, "errors": []}
    if not workspace:
        result["errors"].append({"stage": "params", "error": "missing workspace"})
        return result
    if not study_slug:
        result["errors"].append({"stage": "params", "error": "missing study_slug"})
        return result

    # Register the workspace's OWN @composite_generators in THIS worker process
    # before resolving the study's baseline/variant composites. run_study_baseline
    # -> study_run_state.build_composite_state looks spec_id up in the generator
    # _REGISTRY, but its `if not _REGISTRY: discover_generators()` guard does NOT
    # import a workspace package that is only on sys.path and not pip-installed —
    # which is exactly the no-`.venv` case, where this worker runs on the fallback
    # (workbench) interpreter. Without this priming the workspace generator never
    # registers and every study run dies "composite ... not found" (HTTP 502,
    # reported by a Claude Science field test on a `.venv`-less `pbg_smoke`
    # workspace). Prime it the same way _list_generators / _resolve_composite_state
    # do. Best-effort: a workspace with no package just yields no local generators.
    if workspace and workspace not in sys.path:
        sys.path.insert(0, workspace)
    _import_workspace_package(workspace)
    try:
        _ensure_generators_discovered()
    except Exception:  # noqa: BLE001 — best-effort; resolve whatever registered
        pass

    try:
        from vivarium_workbench.lib import study_runs as _study_runs
    except Exception as exc:  # noqa: BLE001 — not installed on this interpreter
        result["errors"].append({
            "stage": "import",
            "error": f"vivarium_workbench.lib.study_runs unavailable: "
                     f"{type(exc).__name__}: {exc}",
        })
        return result

    ws_root = _Path(workspace)
    run_ids: list = []

    def _launch(stage: str, fn, body: dict) -> None:
        try:
            resp, code = fn(ws_root, body)
        except Exception as exc:  # noqa: BLE001 — a launch must never raise out
            result["errors"].append({
                "stage": stage, "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
            })
            return
        run_id = resp.get("simulation_id") if isinstance(resp, dict) else None
        if code != 200:
            entry = {"stage": stage, "status": code}
            if isinstance(resp, dict):
                entry["error"] = resp.get("error") or resp
                # Carry the child's own output. `run_composite_subprocess`
                # deliberately captures stdout/stderr on a parse failure and
                # hands them up -- and this frame used to drop them, because
                # `resp.get("error")` is truthy and the `or resp` fallback (which
                # WOULD have kept everything) never fired. So the one path that
                # needs a traceback reported "could not parse run output" and
                # nothing else, leaving a failed study undiagnosable from its
                # own result.
                #
                # Tail-bounded: a traceback is worth carrying, a multi-megabyte
                # simulation log is not -- this lands in a JSONB column and in
                # every status read of the task.
                #
                # "traceback" is FIRST because it is the key the failing path
                # actually uses: composite_subprocess returns
                # {"error": "run failed", "traceback": tb} on 502. The previous
                # pass carried stderr/stdout and stopped there, so a real
                # partial harvested on dev still read
                #     {"error": "run failed", "status": 502}
                # and nothing else -- the traceback was three feet away in the
                # response dict, under a key nobody read.
                #
                # This list names EVERY diagnostic key the producer
                # (composite_subprocess) ships on a 4xx/5xx — stderr/stdout/
                # traceback plus the truncation-guard trio detail/
                # recorded_steps/expected_steps and the partial results dict
                # (#1275). test_launch_carries_stderr parses the producer's own
                # failure-return keys and fails the moment one is dropped here,
                # so a new diagnostic added on the producing side is a failing
                # test on the consuming side rather than a silent drop.
                #
                # String diagnostics (tracebacks, logs) are tail-bounded so a
                # multi-megabyte log can't be carried in a JSONB task record;
                # scalar/structured diagnostics (step counts, the partial
                # results dict) are small and pass through unchanged.
                _diag_keys = ("traceback", "stderr", "stdout", "detail", "recorded_steps", "expected_steps", "results")  # noqa: E501
                for key in _diag_keys:
                    text = resp.get(key)
                    if text:
                        entry[key] = (str(text)[-_LAUNCH_OUTPUT_TAIL:]
                                      if isinstance(text, str) else text)
            result["errors"].append(entry)
        if run_id:
            run_ids.append(run_id)

    # 1. Baseline — always. skip_analyses=True: this function invokes the
    #    study's declared analyses: itself (step 5, below), with real
    #    study_dir/runs_db context — the parquet post-run flush must not
    #    double-run them (store data-flow refactor, Task 1). Threaded via
    #    the body dict (not a call kwarg) — run_study_baseline/
    #    run_study_variant pop it off before building launch params, so it
    #    layers onto the body shape every caller already sends.
    baseline_body: dict = {"study": study_slug, "skip_analyses": True}
    if run_spec.get("composite"):
        baseline_body["composite"] = run_spec["composite"]
    if run_spec.get("steps") is not None:
        baseline_body["steps"] = run_spec["steps"]
    if run_spec.get("overrides"):
        baseline_body["overrides"] = run_spec["overrides"]
    _launch("baseline", _study_runs.run_study_baseline, baseline_body)

    # 2. run_spec-named variants — default to EVERY study-declared variant
    #    when the caller didn't name any explicitly (the StudyStep composite
    #    dispatch never does; see the run_spec.variants docstring above).
    #    An explicit "variants" key (including []) is honored as-is.
    if "variants" in run_spec:
        variant_names = run_spec.get("variants") or []
    else:
        variant_names = _declared_variant_names(ws_root, study_slug)
    for variant_name in variant_names:
        variant_body: dict = {
            "study": study_slug, "variant": variant_name, "skip_analyses": True,
        }
        if run_spec.get("steps") is not None:
            variant_body["steps"] = run_spec["steps"]
        _launch(f"variant:{variant_name}", _study_runs.run_study_variant, variant_body)

    # 3. Harvest run refs from runs.db — the canonical record, not the
    #    transient response dicts above (F2 convention: runs_meta IS the
    #    source of truth for a completed run).
    try:
        study_dir = _study_runs._resolve_study_dir(ws_root, study_slug)
    except Exception as exc:  # noqa: BLE001
        result["errors"].append({
            "stage": "resolve_study_dir", "error": f"{type(exc).__name__}: {exc}",
        })
        study_dir = None

    if study_dir is not None and run_ids:
        db_file = study_dir / "runs.db"
        if db_file.is_file():
            try:
                conn = sqlite3.connect(str(db_file))
                conn.row_factory = sqlite3.Row
                placeholders = ",".join("?" for _ in run_ids)
                rows = conn.execute(
                    "SELECT run_id, spec_id, label, sim_name, status, "
                    "started_at, completed_at, n_steps FROM runs_meta "
                    f"WHERE run_id IN ({placeholders})",
                    run_ids,
                ).fetchall()
                conn.close()
                by_id = {r["run_id"]: dict(r) for r in rows}
                # Preserve launch order; a run_id present in run_ids but
                # missing from runs_meta (e.g. a delegated-ensemble variant
                # whose row didn't land under this run_id) is skipped rather
                # than fabricated.
                result["run_refs"] = [by_id[rid] for rid in run_ids if rid in by_id]
            except Exception as exc:  # noqa: BLE001
                result["errors"].append({
                    "stage": "harvest_run_refs", "error": f"{type(exc).__name__}: {exc}",
                })

    # 4. Verdict — the conclusion-card the post-run flush already wrote.
    if study_dir is not None:
        verdict_file = study_dir / "viz" / "report_card" / "conclusion.verdict.json"
        if verdict_file.is_file():
            try:
                import json as _json
                result["verdict"] = _json.loads(verdict_file.read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                result["errors"].append({
                    "stage": "read_verdict", "error": f"{type(exc).__name__}: {exc}",
                })
        _qualify_verdict_on_incomplete_evidence(result)

    # 5. Per-study analyses — invoked DIRECTLY (store data-flow refactor,
    #    Task 1; design §1), the same way _run_investigation_analysis
    #    invokes an investigation-level Analysis: ANALYSIS_REGISTRY[name]
    #    (config, core=allocate_core()).update(). Unlike the parquet
    #    post-flush's run_study_analyses (skipped above via skip_analyses),
    #    each Analysis is handed study_dir/runs_db directly — so e.g.
    #    comparison_cards, which resolves its candidate_run/reference_run
    #    from the study's runs.db, gets the context it needs by
    #    construction, not by discovering it. Only added to the reply when
    #    the study declares at least one analysis (additive, no key when
    #    empty — a study with no analyses: behaves exactly as before).
    analyses_entries: list = []
    if study_dir is not None:
        try:
            from vivarium_workbench.lib import study_spec as _study_spec
            from viva_core.spec_migration import migrate_v2_to_v3
            import yaml as _yaml

            sf = _study_spec.study_spec_file(study_dir)
            if sf.is_file():
                a_spec = _yaml.safe_load(sf.read_text(encoding="utf-8")) or {}
                a_spec = migrate_v2_to_v3(a_spec)
                if a_spec.get("schema_version") == 4 and isinstance(a_spec.get("conditions"), dict):
                    from vivarium_workbench.lib.investigations import (
                        _project_v4_redesign_to_legacy_view,
                    )
                    a_spec = _project_v4_redesign_to_legacy_view(a_spec)
                analyses_entries = [
                    e for e in (a_spec.get("analyses") or []) if isinstance(e, dict) and e.get("name")
                ]
        except Exception as exc:  # noqa: BLE001 — best-effort; never blocks the run
            result["errors"].append({
                "stage": "load_analyses_spec", "error": f"{type(exc).__name__}: {exc}",
            })

    if analyses_entries:
        result["analyses"] = {}
        try:  # best-effort self-registration; kept separate so absent/faked v2ecoli
            import v2ecoli.workflow.analyses  # noqa: F401
        except Exception:  # noqa: BLE001 — reaches the lookup below regardless
            pass
        try:
            from v2ecoli.workflow.analysis import ANALYSIS_REGISTRY
        except Exception as exc:  # noqa: BLE001
            result["errors"].append({
                "stage": "analyses",
                "error": f"v2ecoli not installed; cannot resolve analyses: "
                         f"{type(exc).__name__}: {exc}",
            })
            ANALYSIS_REGISTRY = {}
        for entry in analyses_entries:
            a_name = entry.get("name")
            a_params = entry.get("params") if isinstance(entry.get("params"), dict) else {}
            step_cls = ANALYSIS_REGISTRY.get(a_name)
            if step_cls is None:
                result["errors"].append({
                    "stage": f"analysis:{a_name}", "analysis": a_name,
                    "error": f"unknown analysis {a_name!r} (not in ANALYSIS_REGISTRY)",
                })
                continue
            config = {
                **a_params,
                "study_dir": str(study_dir),
                "runs_db": str(study_dir / "runs.db"),
            }
            try:
                from bigraph_schema import allocate_core
                step = step_cls(config, core=allocate_core())
                result["analyses"][a_name] = step.update() or {}
            except Exception as exc:  # noqa: BLE001 — never crash the run
                result["errors"].append({
                    "stage": f"analysis:{a_name}", "analysis": a_name,
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(),
                })

    return result


# --- viz rendering (spec §11): build_core + viz-class registration + Composite.run
#     all in-worker (live viz classes + core can't cross the socket). Cached per
#     worker — build_core is ~15s and every viz render reuses it. --------------
_VIZ_CORE = None  # (core, registry) once built


def _build_viz_core():
    """Build the workspace core + register every Visualization class onto it
    (viva_superpowers defaults + the whole Visualization subclass tree), cached per
    worker. Faithful port of study_run_post.render_study_visualizations' in-process
    core+registry build. Returns ``(core, registry_dict)``."""
    global _VIZ_CORE
    if _VIZ_CORE is not None:
        return _VIZ_CORE
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    package_name, _pkgs, _ws = _workspace_meta(_workspace)
    core_module = __import__(f"{package_name}.core", fromlist=["build_core"])
    core = core_module.build_core()
    registry = dict(core.link_registry)

    try:
        from process_bigraph.visualizations import (
            Distribution, Heatmap, ParamVsObservable, PhaseSpace, TimeSeriesPlot,
        )
        for cls in (TimeSeriesPlot, ParamVsObservable, Distribution, PhaseSpace, Heatmap):
            core.register_link(cls.__name__, cls)
            registry[cls.__name__] = cls
    except ImportError:
        pass

    try:
        from process_bigraph.visualization import Visualization

        # Same global scan, deduped: it is called here to force-load packages so
        # @Visualization classes appear, and if some earlier call already scanned
        # they are already loaded.
        _ensure_generators_discovered()

        # Force-import the workspace's own <pkg>.visualizations submodules so
        # their Visualization subclasses become discoverable via __subclasses__
        # below — mirroring _list_visualizations. Without this, workspace-local
        # viz classes are absent from viz_class_inputs (build_viz_composite then
        # can't assemble their docs). This gap was masked while
        # viva_superpowers._demo_visualizations shipped framework Demo* classes
        # that populated __subclasses__; the pbg->viva rebrand removed them
        # (viva-superpowers 0.22), exposing it.
        try:
            import importlib as _importlib
            import pkgutil as _pkgutil
            # Scan the `.visualizations` subpackage of the workspace package, of every
            # workspace-module package (`_pkgs`), AND of every package that contributed
            # a registered class. A viz class shipped by a DEPENDENCY package — e.g. the
            # colony viz classes in `v2ecoli.visualizations`, not
            # `{package_name}.visualizations` — would otherwise never be imported, so it
            # never appears in `__subclasses__` below and its `local:` figures silently
            # drop from the report.
            _cand = {package_name} | set(_pkgs or ())
            for _c in registry.values():
                _mod = getattr(_c, "__module__", "")
                if _mod:
                    _cand.add(_mod.split(".")[0])
            for _pkg in _cand:
                try:
                    _viz_pkg = _importlib.import_module(f"{_pkg}.visualizations")
                except Exception:  # noqa: BLE001 — no .visualizations subpackage is fine
                    continue
                for _, _modname, _ in _pkgutil.iter_modules(_viz_pkg.__path__):
                    try:
                        _importlib.import_module(f"{_pkg}.visualizations.{_modname}")
                    except Exception:  # noqa: BLE001 — best-effort, per module
                        pass
        except Exception:  # noqa: BLE001 — discovery is best-effort
            pass

        def _walk(cls):
            for sub in cls.__subclasses__():
                yield sub
                yield from _walk(sub)
        for sub in _walk(Visualization):
            if sub.__name__ in registry:
                continue
            try:
                core.register_link(sub.__name__, sub)
                registry[sub.__name__] = sub
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001 — discovery is best-effort
        pass

    _VIZ_CORE = (core, registry)
    return _VIZ_CORE


def _viz_class_inputs() -> dict:
    """``{class_name: declared_inputs}`` for every registered class (spec §11), so
    the workbench's ``build_viz_composite`` can assemble viz docs without holding
    the live class objects. Presence in the map == 'registered'."""
    _core, registry = _build_viz_core()
    out: dict = {}
    for name, cls in registry.items():
        try:
            inp = cls.__new__(cls).inputs()
            out[name] = inp if isinstance(inp, dict) else {}
        except Exception:  # noqa: BLE001
            out[name] = {}
    return {"inputs": out}


def _render_viz_doc(params: dict) -> dict:
    """Render ONE viz composite doc → HTML: ``Composite({'state': doc}, core).run(1)``
    against the cached viz core, extracting ``output_store`` (spec §11). Faithful
    port of the old in-process ``build_and_run`` hook."""
    viz_doc = (params or {}).get("viz_doc")
    core, _registry = _build_viz_core()
    from process_bigraph import Composite
    composite = Composite({"state": viz_doc}, core=core)
    composite.run(1)
    state = composite.state
    html = state.get("output_store")
    if isinstance(html, dict):
        html = html.get("value") or html.get("_value") or ""
    return {"html": html if isinstance(html, str) else ""}


# Synthetic demo states for the 5 built-in viva_superpowers Visualization classes
# (byte-identical to lib.viz_core.BUILTIN_VIZ_DEMOS). Used when previewing a viz
# without real run data, or as a fallback when investigation data is incompatible.
_BUILTIN_VIZ_DEMOS: dict = {
    "TimeSeriesPlot": {
        "observable": [
            [1.0, 1.4, 2.1, 3.0, 4.2, 5.7, 7.1, 8.0, 8.3, 8.4],
            [2.0, 2.6, 3.5, 4.6, 5.9, 7.3, 8.5, 9.1, 9.3, 9.3],
            [0.5, 0.7, 1.1, 1.7, 2.5, 3.5, 4.6, 5.5, 6.1, 6.4],
        ],
        "time": [
            [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5],
            [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5],
            [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5],
        ],
        "_run_labels": ["rate=1.0", "rate=2.0", "rate=0.5"],
    },
    "ParamVsObservable": {
        "sweep_param_values": [0.1, 0.5, 1.0, 2.0, 5.0],
        "reduced_observable": [3.0, 7.5, 12.0, 17.5, 21.0],
    },
    "Distribution": {
        "samples": [
            10.0, 10.3, 10.1, 10.6, 10.4, 10.2, 10.5, 10.9, 10.7, 10.4,
            10.8, 10.3, 10.5, 11.0, 10.6, 10.2, 10.4, 10.7, 10.5, 10.8,
        ],
    },
    "PhaseSpace": {
        "x": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 4.0, 3.0, 2.0, 1.0],
        "y": [0.0, 0.8, 1.5, 1.8, 1.5, 0.8, 0.0, -0.8, -1.5, -0.8],
    },
    "Heatmap": {
        "x_params": [0.1, 0.5, 1.0, 2.0, 5.0],
        "y_params": [10.0, 20.0, 30.0],
        "z_values": [
            [1.0, 2.0, 3.0, 4.0, 5.0],
            [2.0, 4.0, 6.0, 8.0, 10.0],
            [3.0, 6.0, 9.0, 12.0, 15.0],
        ],
    },
}


def _demo_state_for(cls, class_key: str) -> dict:
    """Synthetic state dict for previewing ``cls`` (byte-identical to
    lib.viz_core.demo_state_for). Priority: ``cls.demo()`` classmethod →
    built-in demo map → empty dict."""
    if hasattr(cls, "demo") and callable(getattr(cls, "demo")):
        try:
            state = cls.demo()
            if isinstance(state, dict):
                return state
        except Exception:  # noqa: BLE001
            pass
    return dict(_BUILTIN_VIZ_DEMOS.get(class_key, {}))


def _viz_preview(params: dict) -> dict:
    """Render a Visualization class to preview HTML entirely in the worker (spec §11).

    Faithful port of the class-touching half of ``viz_preview_views.visualization_preview``
    + ``viz_core.resolve_viz_class``/``demo_state_for``: resolve the class off the cached
    viz core, then render via a bare-instance ``.update()`` — demo (single update),
    streaming (12 synthetic scalar timesteps), or investigation (an ``inputs_store``
    already assembled HTTP-side by ``build_viz_composite``, since that is workbench code).

    ``params``: ``{address, config, source, investigation_inputs_store?, note_prefix?}``.
    Returns ``{"status": "not_registered"}`` (the workbench maps it to 404) OR
    ``{"ok", "html", "source_used", "notes"}`` — mirroring the old in-process contract
    where only validation is non-200 and every render outcome (including a raise) is a
    200 body."""
    p = params or {}
    address = p.get("address") or ""
    config = p.get("config") or {}
    source = p.get("source") or "demo"
    inv_inputs_store = p.get("investigation_inputs_store")
    notes = list(p.get("note_prefix") or [])

    # Resolve the class off the cached viz core (viva_superpowers builtins + the
    # workspace Visualization subclass tree). Presence in the registry == registered.
    core, registry = _build_viz_core()
    raw_key = address.split(":", 1)[1] if ":" in address else address
    short = raw_key.rsplit(".", 1)[-1]
    cls = None
    for key in (raw_key, short):
        cls = registry.get(key)
        if cls is not None:
            break
    if cls is None:
        return {"status": "not_registered"}
    class_key = short  # match viz_core.resolve_viz_class's returned short name

    # Investigation source first (its inputs_store is built HTTP-side).
    if source.startswith("investigation:") and inv_inputs_store is not None:
        inv_name = source.split(":", 1)[1].strip()
        try:
            inst = cls.__new__(cls)
            inst.config = config or {}
            html = inst.update(dict(inv_inputs_store)).get("html", "")
            if html:
                return {"ok": True, "html": html,
                        "source_used": f"investigation:{inv_name}",
                        "notes": "; ".join(notes)}
            notes.append("investigation render produced empty html; falling back to demo")
        except Exception as e:  # noqa: BLE001
            notes.append(f"investigation render failed ({type(e).__name__}: {e}); falling back to demo")

    # Demo path (default or fallback).
    try:
        state = _demo_state_for(cls, class_key)

        # Streaming-style viz (all inputs scalar) get N synthetic timesteps fed
        # through the accumulator; list-input classes render in one update().
        scalar_types = {"float", "integer", "string", "boolean"}
        probe = cls.__new__(cls)
        try:
            probe.config = config or {}
        except Exception:  # noqa: BLE001
            pass
        declared: dict = {}
        try:
            declared = probe.inputs() or {}
        except Exception:  # noqa: BLE001
            pass
        is_streaming = (
            bool(declared)
            and all(t in scalar_types for t in declared.values())
            and not state
        )

        inst = None
        if is_streaming:
            # Streaming viz usually need __init__ to build accumulator buffers;
            # try a real constructor with the workspace core, else allocate_core,
            # else a bare instance.
            ctor_core = core
            if ctor_core is None:
                try:
                    from bigraph_schema import allocate_core
                    ctor_core = allocate_core()
                except Exception:  # noqa: BLE001
                    ctor_core = None
            for ctor_args in (
                {"config": config or {}, "core": ctor_core},
                {"config": config or {}},
            ):
                try:
                    inst = cls(**ctor_args)
                    break
                except Exception:  # noqa: BLE001
                    continue
        if inst is None:
            inst = cls.__new__(cls)
            try:
                inst.config = config or {}
            except Exception:  # noqa: BLE001
                pass

        if is_streaming:
            import math
            html = ""
            for step in range(12):
                synth: dict = {}
                for port, port_type in declared.items():
                    if port_type == "float":
                        if port in ("time", "t"):
                            synth[port] = float(step) * 0.5
                        else:
                            phase = (hash(port) & 0xff) / 40.0
                            synth[port] = 1.0 + 0.5 * math.sin(step * 0.6 + phase) + step * 0.1
                    elif port_type == "integer":
                        synth[port] = int(50 + step * 7)
                    elif port_type == "boolean":
                        synth[port] = step % 2 == 0
                    else:
                        synth[port] = f"step-{step}"
                result = inst.update(synth) or {}
                html = result.get("html", "") or html
        else:
            html = inst.update(state).get("html", "")

        if not html:
            html = (
                f'<div style="padding:20px;font-family:system-ui">'
                f'<p><strong>{class_key}</strong>: no demo state available.</p>'
                f'<p style="color:#666">Add a <code>demo()</code> classmethod to '
                f'the viz class, or register an instance in workspace.yaml and '
                f'use the Preview button on the instance row to render against '
                f'real emitter data.</p></div>'
            )
        return {"ok": True, "html": html, "source_used": "demo",
                "notes": "; ".join(notes)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False,
                "html": f'<p style="color:#991b1b">demo render failed: {type(e).__name__}: {e}</p>',
                "source_used": "demo", "notes": "; ".join(notes)}


def _report_core_snapshot(params: dict) -> dict:
    """Registry snapshot (process/type names) + the workspace document for the
    report render (spec §11) — imports ``<pkg>.core`` (registry_snapshot) +
    ``<pkg>.document`` (build_document) in the worker. Faithful port of
    report._load_registry + _load_document. Returns finite JSON."""
    package_path = (params or {}).get("package_path")
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)

    registry = {"processes": [], "types": []}
    warning = None
    if package_path:
        try:
            core = __import__(f"{package_path}.core", fromlist=["build_core"])
            build_core = getattr(core, "build_core", None)
            registry_snapshot = getattr(core, "registry_snapshot", None)
            if build_core is None or registry_snapshot is None:
                warning = (f"{package_path}.core imported but missing build_core() or "
                           "registry_snapshot().")
            else:
                build_core()
                snap = registry_snapshot()

                def _names(items):
                    if not items:
                        return []
                    if isinstance(items[0], str):
                        return list(items)
                    return [it.get("name", str(it)) for it in items]
                registry = {"processes": _names(snap.get("processes", [])),
                            "types": _names(snap.get("types", []))}
        except ModuleNotFoundError:
            warning = (f"Package '{package_path}' is not importable — registry shown as "
                       "empty. Install it in the workspace venv or run /pbg-pull-processes.")
        except Exception as exc:  # noqa: BLE001
            warning = f"{package_path}.core raised {type(exc).__name__}: {exc}"

    document: dict = {}
    if package_path:
        try:
            doc_mod = __import__(f"{package_path}.document", fromlist=["build_document"])
            build_document = getattr(doc_mod, "build_document", None)
            if build_document is not None:
                document = build_document() or {}
        except Exception:  # noqa: BLE001
            document = {}

    return {"registry": registry, "registry_warning": warning, "document": document}


def _reexport_map(params: dict) -> dict:
    """Map re-exported classes → the allow-listed package that re-exports them
    (spec §11) — imports each allow-listed package + scans its namespace in the
    worker. Faithful port of registry._build_reexport_map."""
    import importlib
    import inspect

    include = set((params or {}).get("include") or [])
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    framework = {"process_bigraph", "bigraph_schema", "bigraph_viz",
                 "viva_superpowers", "vivarium_workbench"}
    reexports: dict = {}
    for pkg in sorted(include):
        try:
            mod = importlib.import_module(pkg)
        except Exception:  # noqa: BLE001
            continue
        for attr in dir(mod):
            try:
                obj = getattr(mod, attr)
            except Exception:  # noqa: BLE001
                continue
            if not inspect.isclass(obj):
                continue
            def_mod = getattr(obj, "__module__", "") or ""
            def_top = def_mod.split(".")[0].replace("-", "_")
            if not def_top or def_top == pkg:
                continue
            if def_top in include or def_top in framework:
                continue
            qualname = getattr(obj, "__qualname__", attr) or attr
            reexports[f"{def_mod}.{qualname}"] = pkg
            reexports[f"{def_top}::{qualname}"] = pkg
    return {"reexports": reexports}


def _data_sources_provider(params: dict) -> dict:
    """Import + invoke the workspace's ``dashboard.data_sources`` provider (spec §11)
    — a ``module:func`` spec that usually resolves into the workspace's own package,
    so the import must not run in the HTTP process. Faithful port of
    ``data_sources.import_provider`` + the ``fn()`` call.

    Returns ``{"rows": [...], "error": None}`` on success, else ``{"rows": [],
    "error": "TypeName: msg"}`` — the worker CATCHES the provider exception (rather
    than raising) so the workbench reproduces the old in-process
    ``{"sources": [], "error": ...}`` degrade verbatim."""
    import importlib

    spec = str((params or {}).get("provider") or "").strip()
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    try:
        if ":" not in spec:
            raise ValueError(f"provider must be 'module:func', got {spec!r}")
        mod_name, _, func_name = spec.partition(":")
        mod = importlib.import_module(mod_name)
        fn = getattr(mod, func_name)
        if not callable(fn):
            raise TypeError(f"provider {spec!r} is not callable")
        rows = list(fn() or [])
        return {"rows": rows, "error": None}
    except Exception as e:  # noqa: BLE001 — degrade, never crash the dashboard
        return {"rows": [], "error": f"{type(e).__name__}: {e}"}


# --- analysis viewers (spec §11): discover + launch repo-contributed viewers ----
#     A workspace/pbg-* package MAY expose a ``workbench_viewers`` module with
#     ``get_viewers(ws_root) -> [dict]`` (callables for applies/launch/targets).
#     Discovery, predicate evaluation, target resolution, and launch all touch the
#     contributor's live callables, so they run here; only JSON-safe descriptors +
#     launch-result dicts cross the socket. Faithful port of lib.analysis_viewers.


def _av_workspace_package(ws_root) -> str:
    import yaml as _yaml
    try:
        ws_data = _yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return ""
    return ws_data.get("package_path") or (
        "pbg_" + str(ws_data.get("name", "")).replace("-", "_"))


def _av_candidate_packages(ws_root) -> list:
    import importlib.metadata as _metadata
    seen: set = set()
    out: list = []

    def _add(pkg: str) -> None:
        if pkg and pkg not in seen:
            seen.add(pkg)
            out.append(pkg)

    _add(_av_workspace_package(ws_root))
    try:
        for dist in _metadata.distributions():
            name = (dist.metadata.get("Name") or "").strip()
            if name.startswith("pbg-"):
                _add(name.replace("-", "_"))
    except Exception:  # noqa: BLE001
        pass
    return out


def _av_load_viewers_module(pkg: str):
    import importlib
    import warnings
    mod_name = f"{pkg}.workbench_viewers"
    try:
        return importlib.import_module(mod_name)
    except ModuleNotFoundError:
        return None
    except Exception as e:  # noqa: BLE001 — a broken contributor must not 500 the page
        warnings.warn(f"analysis_viewers: {mod_name} failed to import: "
                      f"{type(e).__name__}: {e}", stacklevel=2)
        return None


def _av_applies(viewer: dict, ws_root) -> bool:
    cond = viewer.get("applies", True)
    if callable(cond):
        try:
            return bool(cond(ws_root))
        except Exception:  # noqa: BLE001
            return False
    return bool(cond)


def _av_discover_viewers(ws_root) -> list:
    import warnings
    out: list = []
    for pkg in _av_candidate_packages(ws_root):
        mod = _av_load_viewers_module(pkg)
        if mod is None or not hasattr(mod, "get_viewers"):
            continue
        try:
            viewers = mod.get_viewers(ws_root) or []
        except Exception as e:  # noqa: BLE001
            warnings.warn(f"analysis_viewers: {pkg}.workbench_viewers.get_viewers raised "
                          f"{type(e).__name__}: {e}", stacklevel=2)
            continue
        for v in viewers:
            if not isinstance(v, dict) or not v.get("id"):
                continue
            if not _av_applies(v, ws_root):
                continue
            rec = dict(v)
            rec["package"] = pkg
            rec["uid"] = f"{pkg}::{v['id']}"
            out.append(rec)
    return out


def _av_resolve_targets(viewer: dict, ws_root) -> list:
    t = viewer.get("targets")
    if callable(t):
        try:
            t = t(ws_root)
        except Exception:  # noqa: BLE001
            return []
    if not isinstance(t, list):
        return []
    out: list = []
    for item in t:
        if not isinstance(item, dict):
            continue
        # A target is keyed by ``study`` (a local study's exports) or by ``run``
        # (a landed run's exports, e.g. a GovCloud compose analysis whose PTools
        # TSVs the workbench copied into ``.pbg/runs/<id>/ptools/``). Forward
        # both — dropping run-keyed rows silently hides every landed run from
        # the viewer menu.
        study = item.get("study")
        run = item.get("run")
        if not (study or run):
            continue
        entry = {
            "study": str(study) if study else None,
            "run": str(run) if run else None,
            "label": str(item.get("label") or study or run),
            "detail": str(item.get("detail") or ""),
        }
        # Preserve a self-contained static ``href`` (a viewer that IS a
        # standalone page, e.g. a study's viz/.../index.html). It lets a
        # matched-tool chip deep-link the static viewer in the read-only
        # snapshot, where the /api/.../launch endpoint has no live server.
        href = item.get("href")
        if isinstance(href, str) and href:
            entry["href"] = href
        out.append(entry)
    return out


def _av_resolve_runs(viewer: dict, ws_root) -> list:
    """The runs a launcher viewer can open, from its optional ``runs`` (a list or a
    ``(ws_root) -> list`` callable, resolved here like ``targets``). Each item is a
    run id, or ``{"run": id, "study": slug}`` to scope the id to one study. The
    Simulations table gives each of these runs the viewer's button, the way a
    capability match does: for a viewer whose runs carry no capability tags (an
    output format the workbench's store reader does not read)."""
    r = viewer.get("runs")
    if callable(r):
        try:
            r = r(ws_root)
        except Exception:  # noqa: BLE001 — a broken runs callable lists no runs
            return []
    if not isinstance(r, (list, tuple)):
        return []
    out: list = []
    for item in r:
        if isinstance(item, str) and item:
            out.append({"run": item, "study": None})
        elif isinstance(item, dict) and item.get("run"):
            study = item.get("study")
            out.append({"run": str(item["run"]), "study": str(study) if study else None})
    return out


def _av_public_spec(viewer: dict, ws_root) -> dict:
    assets = viewer.get("assets") or {}
    return {
        "uid": viewer["uid"],
        "id": viewer.get("id"),
        "package": viewer.get("package"),
        "title": viewer.get("title") or viewer.get("id"),
        "description": viewer.get("description", ""),
        "kind": viewer.get("kind", "launcher"),
        # Optional per-viewer rail icon, forwarded verbatim for the client's
        # `iconMarkup` to resolve (a built-in name like "flask"/"network", an
        # emoji/short glyph, an asset path, or an inline SVG string). Absent →
        # None, and the rail row falls back to the generic launcher/embed icon.
        "icon": viewer.get("icon"),
        # Forward the contract's `requires` capability tags so the analysis-
        # tools matcher can pair a contributed viewer with compatible runs
        # (per-run links), not just its study-level targets. Without this the
        # documented `requires` field is silently dropped for contributed
        # viewers and they can never match a run.
        "requires": list(viewer.get("requires") or []),
        "targets": _av_resolve_targets(viewer, ws_root),
        "runs": _av_resolve_runs(viewer, ws_root),
        # An ``embed-3d`` (or any bundled) viewer declares the distribution that
        # carries its webapp bundle; the workbench serves it generically at
        # ``/contributed-viewer/<bundle_package>/`` with no package-specific core
        # knowledge. ``bundle_subdir`` defaults to ``viewer`` server-side.
        "bundle_package": viewer.get("bundle_package"),
        "bundle_subdir": viewer.get("bundle_subdir"),
        "assets": {
            "js": list(assets.get("js") or []),
            "mount_id": assets.get("mount_id"),
            "api_prefix": assets.get("api_prefix"),
        } if assets else None,
    }


def _av_resolve_launch(ws_root, uid, study, run, ctx) -> dict:
    ctx = ctx or {}
    match = next((v for v in _av_discover_viewers(ws_root) if v.get("uid") == uid), None)
    if match is None:
        return {"error": f"viewer not found: {uid}", "status": 404}
    launch = match.get("launch")
    if not callable(launch):
        return {"error": f"viewer {uid} is not launchable", "status": 400}
    try:
        result = launch(ws_root, study, run, ctx)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}", "status": 500}
    if not isinstance(result, dict):
        return {"error": "viewer launch returned a non-dict result", "status": 500}
    return result


def _analysis_viewers(params: dict) -> dict:
    """List JSON-safe viewer descriptors, or resolve+invoke a viewer's launch (spec §11).

    ``params``: ``{"action": "list"}`` → ``{"viewers": [public_spec...]}``; or
    ``{"action": "launch", "uid", "study"?, "run"?, "ctx"?}`` → ``{"result": {...}}``
    (the contributor's launch dict, or a shaped error). Faithful port of
    ``analysis_viewers.viewers_public`` / ``resolve_launch``."""
    from pathlib import Path
    p = params or {}
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    ws_root = Path(_workspace) if _workspace else Path(".")
    action = p.get("action")
    if action == "launch":
        return {"result": _av_resolve_launch(
            ws_root, p.get("uid"), p.get("study"), p.get("run"), p.get("ctx"))}
    # default / "list"
    return {"viewers": [_av_public_spec(v, ws_root) for v in _av_discover_viewers(ws_root)]}


_DISCOVERED = False


def _ensure_generators_discovered() -> None:
    """Run process-bigraph's global generator scan exactly once per process.

    **Replaces `if not _REGISTRY: discover_generators()`, which was wrong at six
    call sites.** That guard reads as "scan if we have not scanned", but
    `_REGISTRY` is not a record of scanning — it is a record of anything having
    registered, and `_import_workspace_package` always registers the workspace's
    own generators *first*. Measured in the deployed image:

        fresh import                0 generators
        after `import v2ecoli`     33   <- registry now non-empty
        after discover_generators()53   <- spatio_flux's 19 appear only here

    So the guard was always False by the time it was reached, the scan never
    ran, and a perfectly valid `spatio_flux...` reference came back
    `__not_registered__`. The symptom looked like call-order dependence, which
    sent two separate investigations chasing a caching bug that did not exist.

    A non-empty registry is not a COMPLETE registry. Track the scan itself.
    """
    global _DISCOVERED
    if _DISCOVERED:
        return
    from process_bigraph.composite_generator import discover_generators

    try:
        discover_generators()
    except Exception:  # noqa: BLE001 - best-effort; a broken sibling package
        # must not make the workspace's own generators unreachable.
        pass
    # Set even on failure: a scan that raised will raise again, and retrying it
    # per call would turn one broken install into a per-request cost.
    _DISCOVERED = True


def _reset_generator_discovery() -> None:
    """Re-arm the once-per-process generator scan after a runtime install.

    ``_ensure_generators_discovered`` runs the global ``discover_generators``
    scan exactly once and latches ``_DISCOVERED`` for the process's life. That is
    correct for a fresh worker, but this worker is long-lived: in the single-pod
    HeLx topology env_worker is an in-pod subprocess that has usually already
    scanned before the user installs anything. When the workbench then pushes a
    Catalog install via ``install_modules``, the latched gate would swallow the
    new package's ``@composite_generator``s forever. Clearing the gate (and the
    import caches) makes the next ``_ensure_generators_discovered`` re-scan, so a
    just-installed composite becomes resolvable without restarting the pod.
    """
    global _DISCOVERED
    _DISCOVERED = False
    importlib.invalidate_caches()


def _import_workspace_package(workspace: str) -> None:
    """Import the workspace's own package so its ``@composite_generator``s register
    into *this worker's* process registry. Best-effort — a workspace without a
    package (or an unparseable ``workspace.yaml``) just yields no workspace-local
    generators. Uses pyyaml (a workspace-venv dep, spec §4); falls back to a
    minimal ``package_path:`` scan if pyyaml is unavailable."""
    import importlib
    from pathlib import Path

    ws_yaml = Path(workspace) / "workspace.yaml"
    if not ws_yaml.is_file():
        return
    text = ws_yaml.read_text(encoding="utf-8")
    pkg = None
    try:
        import yaml
        data = yaml.safe_load(text) or {}
        pkg = data.get("package_path") or (
            "pbg_" + str(data.get("name", "")).replace("-", "_") if data.get("name") else None)
    except Exception:  # pyyaml absent / parse error → cheap line scan for package_path
        for line in text.splitlines():
            if line.strip().startswith("package_path:"):
                pkg = line.split(":", 1)[1].strip().strip("'\"") or None
                break
    if pkg:
        try:
            importlib.import_module(pkg)
        except Exception:  # noqa: BLE001 — a broken workspace package must not crash the worker
            pass


def _list_generators() -> dict:
    """Registry keys for this worker's environment (spec §11) — the workspace's
    own ``@composite_generator``s plus installed bigraph-package generators, held
    in THIS process (isolated from the HTTP process and from other sessions)."""
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    _import_workspace_package(_workspace)
    from process_bigraph.composite_generator import _REGISTRY
    try:
        _ensure_generators_discovered()
    except Exception:  # noqa: BLE001 — best-effort; return whatever registered
        pass
    return {"generators": sorted(_REGISTRY.keys())}


_WS_CORE: dict = {}
# Per-package cores for running a registry process that belongs to an INSTALLED
# package other than the served workspace (the registry lists processes from every
# installed package, but each package registers its OWN custom port types — e.g.
# viva_munk's `pymunk_agent` — in its own build_core). Keyed by top-level package.
_PKG_CORES: dict = {}


def _get_workspace_core():
    """Build (once, cached) the workspace's core — reused across run-process calls."""
    if "c" in _WS_CORE:
        return _WS_CORE["c"]
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    package_name, _pkgs, _ws = _workspace_meta(_workspace)
    mod = __import__(f"{package_name}.core", fromlist=["build_core"])
    _WS_CORE["c"] = mod.build_core()
    return _WS_CORE["c"]


def _core_for_package(pkg: str):
    """Return the core to run a process whose address starts with ``pkg``.

    The registry lists processes from every installed package, but each package
    registers its OWN custom port types in its own ``build_core`` (e.g.
    ``viva_munk`` registers ``pymunk_agent``, used as ``map[pymunk_agent]``). The
    served workspace's core only has the served package's types, so running a
    process from another installed package fails to parse its ports ("cannot
    resolve type"). Build + cache that package's own core and run against it.

    Falls back to the served workspace core when ``pkg`` is the served package,
    is empty, or has no importable ``<pkg>.core.build_core``.
    """
    if not pkg:
        return _get_workspace_core()
    try:
        served_pkg, _p, _w = _workspace_meta(_workspace)
    except Exception:
        served_pkg = None
    if pkg == served_pkg:
        return _get_workspace_core()
    if pkg in _PKG_CORES:
        return _PKG_CORES[pkg]
    try:
        mod = __import__(f"{pkg}.core", fromlist=["build_core"])
        core = mod.build_core()
        _PKG_CORES[pkg] = core
        return core
    except Exception:
        # No package core (or it failed) — fall back to the served core; the run
        # may still fail, but no worse than before and with the same diagnostics.
        return _get_workspace_core()


def _json_safe(obj):
    """Coerce update() outputs (numpy arrays/scalars, sets, nested) to JSON."""
    try:
        import numpy as _np
    except Exception:
        _np = None
    if _np is not None:
        if isinstance(obj, _np.ndarray):
            return obj.tolist()
        if isinstance(obj, _np.generic):
            return obj.item()
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(v) for v in obj]
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    return str(obj)


def _resolve_registry_class(core, address: str):
    """Find a registered class by full address (preferred) or short name."""
    short = address.split(".")[-1]
    found = None
    for n, c in (getattr(core, "link_registry", {}) or {}).items():
        if not isinstance(c, type):
            continue
        addr = f"{getattr(c, '__module__', '')}.{getattr(c, '__qualname__', '')}"
        if addr == address:
            return c
        if found is None and (n == address or getattr(c, "__qualname__", "") == short):
            found = c
    return found


def _class_is_step(cls) -> bool:
    for anc in getattr(cls, "__mro__", []):
        if anc.__name__ in ("Process", "ProcessEnsemble"):
            return False
        if anc.__name__ == "Step":
            return True
    return False


def _process_template(params: dict) -> dict:
    """Resolved default config + input-port VALUES for a process/step, via
    ``core.fill(schema, {})`` — real defaults (paths, numbers, nested stores),
    not the null-heavy client-side ``_default`` template. Prefills the run panel."""
    p = params or {}
    address = p.get("address") or ""
    try:
        core = _get_workspace_core()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"build_core failed: {e}"}
    if core is None:
        return {"ok": False, "error": "workspace core unavailable"}
    cls = _resolve_registry_class(core, address)
    if cls is None:
        return {"ok": False, "error": f"class not found: {address}"}
    is_step = _class_is_step(cls)

    # Optional ``config`` override (from the card's "Apply"): merge it over the
    # filled defaults, then re-instantiate so ``inputs()``/``outputs()`` reflect
    # config-dependent ports. Absent → the plain resolved-defaults template.
    override = p.get("config") if isinstance(p.get("config"), dict) else None

    config = {}
    try:
        cs = getattr(cls, "config_schema", {}) or {}
        config = core.fill(cs, {}) if hasattr(core, "fill") else {}
    except Exception:
        config = {}
    if override:
        if not isinstance(config, dict):
            config = {}
        config.update(override)

    inputs = {}
    inputs_schema = {}
    outputs_schema = {}

    def _schema(obj, meth):
        try:
            s = getattr(obj, meth)()
            return s if isinstance(s, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    in_schema: dict = {}
    out_schema: dict = {}
    try:
        inst = cls(config if isinstance(config, dict) else {}, core)
        in_schema, out_schema = _schema(inst, "inputs"), _schema(inst, "outputs")
    except Exception:  # noqa: BLE001
        # Full instantiation failed — e.g. a Step whose initialize() reads a
        # composite-injected config key (current_timeline) that isn't a
        # standalone default. Fall back to the DECLARED interface via __new__
        # (no __init__), so the run panel still shows input-port defaults for
        # EVERY process, filled by core.fill of the declared schema.
        try:
            probe = cls.__new__(cls)
            in_schema, out_schema = _schema(probe, "inputs"), _schema(probe, "outputs")
        except Exception:  # noqa: BLE001
            in_schema, out_schema = {}, {}
    if in_schema:
        inputs_schema = _json_safe(in_schema)
        try:
            inputs = core.fill(in_schema, {}) if hasattr(core, "fill") else {}
        except Exception:  # noqa: BLE001
            inputs = {}
    if out_schema:
        outputs_schema = _json_safe(out_schema)

    return {
        "ok": True,
        "kind": "step" if is_step else "process",
        "config": _json_safe(config) if isinstance(config, dict) else {},
        "inputs": _json_safe(inputs) if isinstance(inputs, dict) else {},
        "inputs_schema": inputs_schema if isinstance(inputs_schema, dict) else {},
        "outputs_schema": outputs_schema if isinstance(outputs_schema, dict) else {},
    }


_SOURCE_DEP_DIR_PARTS = {".venv", "venv", "site-packages", "dist-packages", "__pypackages__"}
# The workspace's own control directories (git metadata, dashboard state) and the file types the source editor
# handles. Twin of ``viva_core.path_safety.PROTECTED_DIRS``: this file must not import workbench
# code, so ``tests/test_path_safety.py`` pins the two together.
_PROTECTED_DIR_PARTS = {".git", ".pbg"}
_SOURCE_SUFFIXES = (".py", ".yaml", ".yml", ".json")


def _resolve_inside(root: str, rel: str, suffixes: "tuple | None" = None) -> "tuple[str | None, str | None]":
    """Twin of ``path_safety.resolve_inside``: ``(path, None)`` when ``rel`` stays under ``root``, avoids the
    protected directories and has an allowed suffix; else ``(None, reason)``. Lexical (``normpath``), and the
    normalised path is the one to use."""
    if not isinstance(rel, str) or not rel or "\x00" in rel:
        return None, "invalid path"
    for base in dict.fromkeys((os.path.abspath(root), os.path.realpath(root))):
        full = os.path.normpath(os.path.join(base, rel))
        if full == base or not full.startswith(base.rstrip(os.sep) + os.sep):
            continue
        if _PROTECTED_DIR_PARTS & {p.casefold() for p in full[len(base):].split(os.sep)}:
            return None, "that location is not accessible"
        if suffixes is not None and os.path.splitext(full)[1].lower() not in suffixes:
            return None, "unsupported file type"
        return full, None
    return None, "it must be inside the workspace"


def _source_path_editable(path: str, workspace: str) -> bool:
    """True iff ``path`` is a file we may write process edits back to.

    The rule (the safety gate for save-back): the resolved source file must live
    INSIDE the workspace tree and NOT inside an installed-dependency directory.
    A dependency editable/pip-installed into the workspace's own ``.venv`` is
    under the workspace root but must still be refused — otherwise an edit to a
    framework class would corrupt ``site-packages``. Any resolution failure is
    treated as not-editable (fail closed)."""
    from pathlib import Path
    if not path or not workspace:
        return False
    try:
        p = Path(path).resolve()
        ws = Path(workspace).resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    try:
        rel = p.relative_to(ws)
    except ValueError:
        return False  # outside the workspace tree
    if (_SOURCE_DEP_DIR_PARTS | _PROTECTED_DIR_PARTS) & {p.casefold() for p in rel.parts}:
        return False  # dependency code, or the workspace's git / dashboard control files
    return p.suffix.lower() in _SOURCE_SUFFIXES


def _validate_python(source: str, filename: str) -> "tuple[bool, str]":
    """Compile ``source`` to check syntax WITHOUT touching disk. Returns
    ``(ok, error_message)``; a rejected write never reaches the file."""
    try:
        compile(source, filename or "<edited>", "exec")
        return True, ""
    except SyntaxError as e:
        loc = f" (line {e.lineno})" if e.lineno else ""
        return False, f"{e.msg}{loc}"


def _lang_for_path(path: str) -> str:
    """Editor language for a source file, by extension."""
    ext = ("." + str(path).rsplit(".", 1)[-1].lower()) if "." in str(path) else ""
    if ext in (".yaml", ".yml"):
        return "yaml"
    if ext == ".json":
        return "json"
    return "python"


def _validate_source(source: str, lang: str, filename: str) -> "tuple[bool, str]":
    """Validate edited source before it reaches disk, by language. Python is
    syntax-checked with ``compile``; YAML/JSON are parsed. Returns
    ``(ok, error_message)``."""
    if lang == "yaml":
        try:
            import yaml
            yaml.safe_load(source)
            return True, ""
        except Exception as e:  # noqa: BLE001
            return False, f"yaml error: {e}"
    if lang == "json":
        try:
            import json as _json
            _json.loads(source)
            return True, ""
        except Exception as e:  # noqa: BLE001
            return False, f"json error: {e}"
    ok, err = _validate_python(source, filename)
    return ok, (f"syntax error: {err}" if not ok else "")


def _source_file_for_address(address: str) -> "tuple[object, str | None, str | None]":
    """Resolve ``address`` → ``(cls, source_path, error)``. ``cls``/``path`` are
    ``None`` on failure and ``error`` is a human message; on success ``error`` is
    ``None``. Shared by the read and write methods."""
    import inspect

    try:
        core = _get_workspace_core()
    except Exception as e:  # noqa: BLE001
        return None, None, f"build_core failed: {e}"
    if core is None:
        return None, None, "workspace core unavailable"
    # Registry cards send a dotted ``module.qualname`` address; composite nodes
    # send a bare ``local:Name``. Try the address verbatim, then without the
    # scheme prefix so both forms resolve.
    cls = _resolve_registry_class(core, address or "")
    if cls is None and ":" in (address or ""):
        cls = _resolve_registry_class(core, address.split(":", 1)[1])
    if cls is None:
        return None, None, f"class not found: {address}"
    try:
        path = inspect.getsourcefile(cls) or inspect.getfile(cls)
    except (TypeError, OSError) as e:
        return cls, None, f"source unavailable: {e}"
    if not path:
        return cls, None, "source file not found"
    return cls, path, None


def _process_source(params: dict) -> dict:
    """Return the source of the file defining the process/step at ``address``.

    Reads the WHOLE module file (not just the class body) so the editor can save
    the file back coherently. ``editable`` reflects the save-back safety gate."""
    from pathlib import Path
    address = (params or {}).get("address") or ""
    cls, path, err = _source_file_for_address(address)
    if err is not None:
        return {"ok": False, "error": err}
    try:
        source = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        return {"ok": False, "error": f"read failed: {e}"}
    first_line = None
    try:
        import inspect
        first_line = inspect.getsourcelines(cls)[1]
    except (OSError, TypeError):
        pass
    return {
        "ok": True,
        "address": address,
        "path": path,
        "source": source,
        "editable": _source_path_editable(path, _workspace),
        "package": str(getattr(cls, "__module__", "")).split(".")[0],
        "qualname": getattr(cls, "__qualname__", getattr(cls, "__name__", "")),
        "first_line": first_line,
    }


def _process_source_write(params: dict) -> dict:
    """Write edited source back to the process/step file at ``address``.

    Refuses unless the resolved file passes ``_source_path_editable`` (inside the
    workspace, not a dependency) and the new text compiles. Writes the whole file
    verbatim; no auto-reload, no git commit — the user commits via their own
    flow. Edits are picked up by the next env-worker spawn."""
    p = params or {}
    address = p.get("address") or ""
    new_source = p.get("source")
    if not isinstance(new_source, str):
        return {"ok": False, "error": "missing source"}
    cls, path, err = _source_file_for_address(address)
    if err is not None:
        return {"ok": False, "error": err}
    if not _source_path_editable(path, _workspace):
        return {
            "ok": False,
            "error": "refused: source file is not inside the editable workspace tree",
            "path": path,
        }
    ok, verr = _validate_python(new_source, path)
    if not ok:
        return {"ok": False, "error": f"syntax error: {verr}"}
    from pathlib import Path
    try:
        Path(path).write_text(new_source, encoding="utf-8")
    except OSError as e:
        return {"ok": False, "error": f"write failed: {e}"}
    return {"ok": True, "path": path, "bytes": len(new_source.encode("utf-8"))}


def _is_discovered_spec(source: str) -> bool:
    """True iff ``source`` is exactly the ``source`` of a composite the registry lists — how a spec that lives
    outside the workspace (an installed package, a shared checkout) is named. Read access only follows this
    list, never a client-chosen absolute path."""
    if not os.path.isabs(source) or os.path.splitext(source)[1].lower() not in _SOURCE_SUFFIXES:
        return False
    try:
        from pathlib import Path as _Path
        from viva_core.composite_lookup import composites_data
        return any(c.get("source") == source for c in composites_data(_Path(_workspace)).get("composites", []))
    except Exception:  # noqa: BLE001
        return False


def _composite_source_path(params: dict) -> "tuple[str | None, str | None, str | None]":
    """Resolve a composite record to ``(path, lang, error)``.

    Two kinds, deterministically (never trusting a client-supplied path):
      * ``source`` given → a declarative spec file, resolved under the workspace.
      * else ``module`` → the ``@composite_generator``'s module file (shows the
        whole module = all the composite code defined there)."""
    from pathlib import Path
    p = params or {}
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    # ``source_path`` is the spec file's workspace-relative path. (Not ``source``
    # — on a write that key carries the NEW file content, not a path.)
    source_rel = p.get("source_path")
    if source_rel:
        inside, why = _resolve_inside(_workspace, str(source_rel), _SOURCE_SUFFIXES)
        if inside is None and _is_discovered_spec(str(source_rel)):
            inside, why = str(source_rel), None
        if inside is None:
            return None, None, f"invalid source_path: {why}"
        path = Path(inside).resolve()
        if not path.is_file():
            return None, None, f"spec file not found: {source_rel}"
        return str(path), _lang_for_path(str(path)), None
    module = p.get("module")
    if not module:
        cid = str(p.get("id") or "")
        module = cid.rsplit(".", 1)[0] if "." in cid else cid
    if not module:
        return None, None, "composite has no module or source"
    try:
        import importlib
        mod = importlib.import_module(str(module))
    except Exception as e:  # noqa: BLE001
        return None, None, f"import failed: {module}: {e}"
    f = getattr(mod, "__file__", None)
    if not f:
        return None, None, f"module file unavailable: {module}"
    return str(Path(f).resolve()), "python", None


def _composite_source(params: dict) -> dict:
    """Return the source defining a composite (its spec YAML, or its generator's
    module file). ``editable`` reflects the same save-back safety gate as
    processes."""
    from pathlib import Path
    path, lang, err = _composite_source_path(params)
    if err is not None:
        return {"ok": False, "error": err}
    try:
        source = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        return {"ok": False, "error": f"read failed: {e}"}
    p = params or {}
    return {
        "ok": True,
        "id": p.get("id"),
        "path": path,
        "source": source,
        "lang": lang,
        "editable": _source_path_editable(path, _workspace),
    }


def _composite_source_write(params: dict) -> dict:
    """Write edited composite source back. Re-resolves the file from the record
    (never a client path), enforces ``_source_path_editable``, and validates by
    language (YAML/JSON parsed, Python compiled) before touching disk."""
    from pathlib import Path
    p = params or {}
    new_source = p.get("source")
    if not isinstance(new_source, str):
        return {"ok": False, "error": "missing source"}
    path, lang, err = _composite_source_path(params)
    if err is not None:
        return {"ok": False, "error": err}
    if not _source_path_editable(path, _workspace):
        return {"ok": False,
                "error": "refused: source file is not inside the editable workspace tree",
                "path": path}
    use_lang = p.get("lang") or lang
    ok, verr = _validate_source(new_source, use_lang, path)
    if not ok:
        return {"ok": False, "error": verr}
    try:
        Path(path).write_text(new_source, encoding="utf-8")
    except OSError as e:
        return {"ok": False, "error": f"write failed: {e}"}
    return {"ok": True, "path": path, "bytes": len(new_source.encode("utf-8"))}


# ── Authoring: scaffold + validate + create new processes/steps/composites ────

def _authoring_slug(s: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9_]+", "_", str(s or "")).strip("_") or "new_item"


def _ws_pkg_dir() -> "tuple":
    from pathlib import Path
    pkg, _pkgs, _ws = _workspace_meta(_workspace)
    return Path(_workspace) / pkg, pkg


def _scaffold_target(kind: str, name: str):
    """Conventional (path, package) for a new artifact of ``kind`` named ``name``."""
    pkg_dir, pkg = _ws_pkg_dir()
    if kind in ("process", "step"):
        return pkg_dir / "processes.py", pkg
    if kind == "generator":
        return pkg_dir / "composites" / (_authoring_slug(name) + ".py"), pkg
    return pkg_dir / "composites" / (_authoring_slug(name) + ".composite.yaml"), pkg


def _authoring_template_text(kind: str, name: str) -> "tuple[str | None, str | None]":
    name = (name or "").strip()
    if kind in ("process", "step"):
        base = "Process" if kind == "process" else "Step"
        cls = name or ("MyProcess" if kind == "process" else "MyStep")
        if kind == "process":
            update = (
                "    def update(self, state, interval):\n"
                "        # Compute and return the update for your output ports. This skeleton\n"
                "        # takes ONE first-order (forward-Euler) step across `interval`:\n"
                "        # delta = rate * level * interval. Fine as a starting point, but it is a\n"
                "        # demo, not a reference integrator — for a real ODE, integrate the\n"
                "        # right-hand side across `interval` (e.g. RK4 sub-steps no larger than a\n"
                "        # `max_substep` config) so accuracy no longer rides on the step size.\n"
                "        rate = (self.config or {}).get('rate', 1.0)\n"
                "        return {'level': state['level'] * rate * interval}\n"
            )
            in_ports, out_ports = "'level': 'float',", "'level': 'float',"
            cfg = "        'rate': {'_type': 'float', '_default': 1.0},  # e.g. growth rate (1/s)\n"
        else:
            update = (
                "    def update(self, state):\n"
                "        # Steps run to a fixed point (no interval) — derive outputs.\n"
                "        threshold = (self.config or {}).get('threshold', 0.0)\n"
                "        return {'above': state['value'] > threshold}\n"
            )
            in_ports, out_ports = "'value': 'float',", "'above': 'boolean',"
            cfg = "        'threshold': {'_type': 'float', '_default': 0.0},\n"
        src = (
            f"from process_bigraph import {base}\n\n\n"
            f"class {cls}({base}):\n"
            f'    """One-line summary of what {cls} does (docstring = fallback description)."""\n\n'
            "    # Formal description — the ecosystem `describe()` standard. Tooling (the\n"
            "    # Registry, viz inspectors) surfaces this; markdown / unicode equations OK.\n"
            f'    description = """\n    TODO: describe {cls} — governing equations, assumptions, units.\n    """\n\n'
            "    # Config: typed parameters with defaults (the inline notes document them).\n"
            "    config_schema = {\n"
            f"{cfg}"
            "    }\n\n"
            "    # Metadata for categorization + future features (grouping, provenance).\n"
            "    metadata = {\n"
            "        'tags': [],\n"
            "    }\n\n"
            "    def inputs(self):\n"
            "        # The input contract: typed ports this reads.\n"
            "        return {\n"
            f"            {in_ports}\n"
            "        }\n\n"
            "    def outputs(self):\n"
            "        # The output contract: typed ports this writes.\n"
            "        return {\n"
            f"            {out_ports}\n"
            "        }\n\n"
            f"{update}"
        )
        return src, "python"
    if kind == "generator":
        fn = _authoring_slug(name) if name else "my_composite"
        src = (
            "from process_bigraph.composite_generator import composite_generator\n\n\n"
            "@composite_generator(\n"
            f'    name="{fn}",\n'
            '    description="TODO: describe this composite — what it models and why.",\n'
            "    parameters={\n"
            "        # 'rate': {'type': 'float', 'default': 1.0, 'description': 'growth rate'},\n"
            "    },\n"
            ")\n"
            f"def {fn}(core=None):\n"
            '    """Return the composite state tree wiring processes + stores together."""\n'
            "    return {\n"
            "        # 'my_process': {\n"
            "        #     '_type': 'process',\n"
            "        #     'address': 'local:MyProcess',\n"
            "        #     'config': {},\n"
            "        #     'inputs': {'level': ['stores', 'level']},\n"
            "        #     'outputs': {'level': ['stores', 'level']},\n"
            "        # },\n"
            "        # 'stores': {'level': 1.0},\n"
            "    }\n"
        )
        return src, "python"
    if kind in ("composite", "spec"):
        nm = name or "my-composite"
        src = (
            f"name: {nm}\n"
            'description: "TODO: describe this composite — what it models and why."\n'
            "tags: []\n"
            "requires:\n"
            "  processes: []          # e.g. [IncreaseProcess]\n"
            "parameters:\n"
            "  rate:\n"
            "    type: float\n"
            "    default: 1.0\n"
            '    description: "TODO: describe this parameter."\n'
            "state:\n"
            "  # Wire processes + stores together. Example:\n"
            "  # my_process:\n"
            "  #   _type: process\n"
            '  #   address: "local:IncreaseProcess"\n'
            '  #   config: {rate: "${rate}"}\n'
            '  #   inputs: {level: ["stores", "level"]}\n'
            '  #   outputs: {level: ["stores", "level"]}\n'
            "  # stores:\n"
            "  #   level: 1.0\n"
        )
        return src, "yaml"
    return None, None


def _scaffold_template(params: dict) -> dict:
    """A starter template + the conventional target path for a new artifact.
    Does not write anything."""
    from pathlib import Path
    kind = (params or {}).get("kind") or "process"
    name = (params or {}).get("name") or ""
    src, lang = _authoring_template_text(kind, name)
    if src is None:
        return {"ok": False, "error": f"unknown kind: {kind}"}
    try:
        target, _pkg = _scaffold_target(kind, name)
        rel = str(Path(target).relative_to(Path(_workspace)))
    except Exception:  # noqa: BLE001
        rel = ""
    return {"ok": True, "kind": kind, "name": name, "source": src, "lang": lang, "target": rel}


def _class_has_ancestor(cls, ancestor_name: str) -> bool:
    return any(a.__name__ == ancestor_name for a in getattr(cls, "__mro__", []))


def _defines_own_method(cls, name: str) -> bool:
    """True iff ``name`` is defined on ``cls`` or a non-framework ancestor —
    i.e. the author actually implemented it, not inherited from the Process/Step
    base (whose ``update`` typically raises NotImplementedError)."""
    fn = getattr(cls, name, None)
    if not callable(fn):
        return False
    owner = getattr(fn, "__qualname__", "").split(".")[0]
    return owner not in ("Process", "Step", "ProcessInterface", "Edge", "")


def _authoring_validate(params: dict) -> dict:
    """Parse + import & register checks for a candidate artifact. Returns
    ``{ok, valid, checks:[{label, ok, detail}]}`` — a checklist the panel renders.
    Imports happen in a fresh namespace with the workspace on ``sys.path``."""
    p = params or {}
    kind = p.get("kind") or "process"
    name = (p.get("name") or "").strip()
    source = p.get("source") or ""
    lang = p.get("lang") or ("yaml" if kind in ("composite", "spec") else "python")
    checks: list = []

    def add(label, ok, detail="", level="error"):
        checks.append({"label": label, "ok": bool(ok), "detail": str(detail or ""), "level": level})

    def rec(label, ok, detail=""):
        add(label, ok, detail, level="warn")

    def done():
        # Only error-level checks gate validity; recommendations (warn) never block.
        errs = [c for c in checks if c.get("level") != "warn"]
        return {"ok": True, "valid": all(c["ok"] for c in errs), "checks": checks}

    okp, perr = _validate_source(source, lang, name or "<new>")
    add("Parses", okp, perr)
    if not okp:
        return done()

    if lang == "yaml":
        import yaml
        try:
            data = yaml.safe_load(source) or {}
        except Exception as e:  # noqa: BLE001
            add("Parses", False, str(e))
            return done()
        add("Has a name", bool(data.get("name")))
        st = data.get("state")
        rec("Has a non-empty state tree", isinstance(st, dict) and bool(st),
            "add process/store nodes under `state:`")
        rec("Has a description", bool(str(data.get("description") or "").strip()) and "TODO" not in str(data.get("description") or ""),
            "describe what this composite models")
        reqs = ((data.get("requires") or {}).get("processes")) or []
        if reqs:
            try:
                core = _get_workspace_core()
            except Exception:  # noqa: BLE001
                core = None
            reg = (getattr(core, "link_registry", {}) or {}) if core is not None else {}
            missing = [r for r in reqs if r not in reg]
            add("Required processes resolve", not missing,
                ("missing: " + ", ".join(map(str, missing))) if missing else "")
        return done()

    # Python kinds — exec in a throwaway namespace.
    if _workspace and _workspace not in sys.path:
        sys.path.insert(0, _workspace)
    ns: dict = {}
    try:
        exec(compile(source, name or "<new>", "exec"), ns)  # noqa: S102 — local authoring tool
        add("Imports cleanly", True)
    except Exception as e:  # noqa: BLE001
        add("Imports cleanly", False, f"{type(e).__name__}: {e}")
        return done()

    if kind in ("process", "step"):
        cls = ns.get(name)
        add(f"Defines class {name}", isinstance(cls, type),
            "" if isinstance(cls, type) else "class name not found in the file")
        if isinstance(cls, type):
            want = "Process" if kind == "process" else "Step"
            add(f"Subclasses {want}", _class_has_ancestor(cls, want))
            add("Has inputs()", callable(getattr(cls, "inputs", None)))
            add("Has outputs()", callable(getattr(cls, "outputs", None)))
            add("Has update()", _defines_own_method(cls, "update"))
            try:
                from process_bigraph import allocate_core
                c = allocate_core()
                c.register_link(name, cls)
                reg = getattr(c, "link_registry", {}) or {}
                add("Registers + resolves", reg.get(name) is cls)
            except Exception as e:  # noqa: BLE001
                add("Registers + resolves", False, str(e))
            # Recommendations (non-blocking): description + a typed contract.
            # Own description/docstring only — inspect.getdoc would inherit the
            # base Process/Edge docstring and mask a missing one.
            _desc = str(cls.__dict__.get("description", "") or "").strip()
            _doc = str(cls.__dict__.get("__doc__", "") or "").strip()
            rec("Has a description", bool(_desc or _doc) and "TODO" not in _desc,
                "set a `description` attribute (the describe() standard)")
            try:
                from process_bigraph import allocate_core as _ac
                inst = cls({}, _ac())
                nin = len(inst.inputs() or {}) if callable(getattr(inst, "inputs", None)) else 0
                nout = len(inst.outputs() or {}) if callable(getattr(inst, "outputs", None)) else 0
                rec("Declares typed ports", (nin + nout) > 0,
                    "define input/output ports so its contract is explicit")
            except Exception:  # noqa: BLE001 — can't instantiate to inspect ports; skip the rec
                pass
    elif kind == "generator":
        fn = ns.get(name)
        add(f"Defines {name}", callable(fn), "" if callable(fn) else "function name not found")
        try:
            from process_bigraph.composite_generator import _REGISTRY
            add("Registered as a composite generator", name in _REGISTRY,
                "" if name in _REGISTRY else "the @composite_generator name must match the function name you entered")
        except Exception as e:  # noqa: BLE001
            add("Registered as a composite generator", False, str(e))
        import re as _re
        m = _re.search(r"description\s*=\s*['\"](.+?)['\"]", source)
        rec("Has a description", bool(m and m.group(1).strip() and "TODO" not in m.group(1)),
            "pass description=... to @composite_generator")
    return done()


def _register_process_in_core(pkg: str, pkg_dir, cls_name: str) -> "tuple[bool, str]":
    """Best-effort: add an import + ``register_link`` for ``cls_name`` to
    ``<pkg>/core.py``'s ``build_core``. Returns ``(registered, note)``."""
    import re
    core_py = pkg_dir / "core.py"
    if not core_py.is_file():
        return False, "core.py not found — add register_link manually"
    text = core_py.read_text(encoding="utf-8")
    if re.search(rf"register_link\(\s*['\"]{re.escape(cls_name)}['\"]", text):
        return True, "already registered"
    import_line = f"from {pkg}.processes import {cls_name}"
    if import_line not in text:
        m = re.search(rf"^from {re.escape(pkg)}\.processes import (.+)$", text, re.M)
        if m:
            text = text[:m.start()] + f"from {pkg}.processes import {m.group(1).rstrip()}, {cls_name}" + text[m.end():]
        else:
            text = import_line + "\n" + text
    m = re.search(r"^([ \t]*)return core\b", text, re.M)
    if not m:
        core_py.write_text(text, encoding="utf-8")
        return False, "wrote import but could not find 'return core' — add core.register_link manually"
    indent = m.group(1)
    reg = f"{indent}core.register_link('{cls_name}', {cls_name})\n"
    text = text[:m.start()] + reg + text[m.start():]
    core_py.write_text(text, encoding="utf-8")
    return True, "registered in build_core"


def _authoring_create(params: dict) -> dict:
    """Write a new artifact into the workspace and auto-register it. Refuses if
    the target/name already exists or the source fails to parse."""
    from pathlib import Path
    p = params or {}
    kind = p.get("kind") or "process"
    name = (p.get("name") or "").strip()
    source = p.get("source") or ""
    lang = p.get("lang") or ("yaml" if kind in ("composite", "spec") else "python")
    if not name:
        return {"ok": False, "error": "a name is required"}
    ok, err = _validate_source(source, lang, name)
    if not ok:
        return {"ok": False, "error": err}
    try:
        target, pkg = _scaffold_target(kind, name)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"could not resolve target: {e}"}
    if not _source_path_editable(str(target), _workspace):
        return {"ok": False, "error": "target is outside the editable workspace tree"}

    if kind in ("process", "step"):
        pf = target
        pf.parent.mkdir(parents=True, exist_ok=True)
        existing = pf.read_text(encoding="utf-8") if pf.is_file() else ""
        if f"class {name}(" in existing:
            return {"ok": False, "error": f"{name} already exists in {pf.name}"}
        new_text = (existing.rstrip() + "\n\n\n" + source) if existing.strip() else source
        pf.write_text(new_text, encoding="utf-8")
        registered, note = _register_process_in_core(pkg, pf.parent, name)
        return {"ok": True, "path": str(pf), "registered": registered, "note": note,
                "address": f"{pkg}.processes.{name}", "lang": "python"}

    if target.exists():
        return {"ok": False, "error": f"{target.name} already exists"}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")
    if kind == "generator":
        init = target.parent / "__init__.py"
        line = f"from . import {target.stem}  # noqa: F401"
        prev = init.read_text(encoding="utf-8") if init.is_file() else ""
        if f"import {target.stem}" not in prev:
            init.write_text((prev.rstrip() + "\n" + line + "\n") if prev.strip() else line + "\n",
                            encoding="utf-8")
        return {"ok": True, "path": str(target), "registered": True,
                "note": "generator module wired into composites/__init__.py for discovery",
                "id": f"{pkg}.composites.{target.stem}", "lang": "python"}
    # spec
    return {"ok": True, "path": str(target), "registered": True,
            "note": "composite spec discovered by presence",
            "id": f"{pkg}.composites.{name}", "source_path": str(target.relative_to(Path(_workspace))),
            "lang": "yaml"}


def _run_process(params: dict) -> dict:
    """Instantiate a registry Process/Step with the given config, validate + fill
    the provided input-port values, and run one update() — returning outputs.

    Steps run as ``update(state)``; Processes as ``update(state, interval)``.
    Any failure (missing sim_data, bad config, un-fillable ports) degrades to a
    structured ``{ok: False, stage, error}`` rather than raising."""
    import traceback as _tb
    p = params or {}
    address = p.get("address") or ""
    config = p.get("config") if isinstance(p.get("config"), dict) else {}
    inputs = p.get("inputs") if isinstance(p.get("inputs"), dict) else {}
    interval = p.get("interval")

    try:
        # Use the process's OWN package core so its custom port types resolve,
        # even when it belongs to an installed package other than the served one.
        core = _core_for_package(address.split(".")[0] if address else "")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stage": "core", "error": f"build_core failed: {e}"}
    if core is None:
        return {"ok": False, "stage": "core", "error": "workspace core unavailable"}

    # Resolve the class by full address (preferred) or short name.
    cls = None
    short = address.split(".")[-1]
    for n, c in (getattr(core, "link_registry", {}) or {}).items():
        if not isinstance(c, type):
            continue
        addr = f"{getattr(c, '__module__', '')}.{getattr(c, '__qualname__', '')}"
        if addr == address:
            cls = c
            break
        if cls is None and (n == address or getattr(c, "__qualname__", "") == short):
            cls = c
    if cls is None:
        return {"ok": False, "stage": "resolve", "error": f"class not found: {address}"}

    is_step = False
    for anc in getattr(cls, "__mro__", []):
        if anc.__name__ in ("Process", "ProcessEnsemble"):
            is_step = False
            break
        if anc.__name__ == "Step":
            is_step = True
            break

    try:
        inst = cls(config, core)
    except KeyError as e:  # noqa: BLE001
        key = str(e).strip("'\"")
        cs = getattr(cls, "config_schema", {}) or {}
        if isinstance(cs, dict) and key not in cs:
            # The process reads a config key it doesn't declare — injected by its
            # composite at runtime (e.g. current_timeline from ParCa/the timeline).
            # Can't be defaulted standalone → guide the user to its composite.
            return {"ok": False, "stage": "config",
                    "error": (f"'{key}' is not a standalone default — this process reads it "
                              f"from its composite at runtime. Run it inside its composite, "
                              f"or set '{key}' in Configure."),
                    "trace": _tb.format_exc()[-1200:]}
        return {"ok": False, "stage": "config", "error": str(e), "trace": _tb.format_exc()[-1200:]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stage": "config", "error": str(e), "trace": _tb.format_exc()[-1200:]}

    try:
        in_schema = inst.inputs()
    except Exception:
        in_schema = {}
    state = inputs
    if isinstance(in_schema, dict) and hasattr(core, "fill"):
        try:
            state = core.fill(in_schema, inputs)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "stage": "inputs", "error": f"input validation failed: {e}"}

    try:
        if is_step:
            out = inst.update(state)
        else:
            try:
                iv = float(interval)
            except Exception:
                iv = 1.0
            out = inst.update(state, iv)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stage": "run", "error": str(e), "trace": _tb.format_exc()[-1200:]}

    return {"ok": True, "kind": "step" if is_step else "process", "outputs": _json_safe(out)}


# --- runtime module provisioning ------------------------------------------
# The env-worker runs a fixed image and cannot see the workbench's PVC, so a
# module the user installs through the Catalog tab (into /workspace/.venv on the
# PVC) is invisible here. The workbench pushes the workspace's declared install
# specs via the ``install_modules`` RPC; we pip-install them into an isolated
# writable dir (the existing ``/scratch`` emptyDir) and prepend it to sys.path,
# so a subsequent build_core / discovery sees the packages. Best-effort: a
# failed install is a reported result, never a worker crash (mirrors the
# discovery soft-degrade).

_PROVISION_SITE_DIRNAME = "env-worker-site"


def _workspace_site_leaf() -> str:
    """A per-workspace subdir name for the provision site, or ``""`` when no
    workspace is set.

    The install site is prepended to ``sys.path``, so it MUST NOT be shared
    between workspaces: on a host running several workbenches at once (the local
    multi-workspace laptop), a single shared ``env-worker-site`` accumulates every
    workspace's packages, and that cross-contaminated dir on ``sys.path`` makes
    ``importlib.metadata`` discovery hang — the server accepts connections but
    never responds. Namespacing the site by the absolute workspace path keeps each
    workspace's provisioned packages isolated. The leaf is
    ``<basename>-<8 hex of sha1(abspath)>`` (basename for legibility, hash for
    uniqueness across same-named checkouts). Empty when ``_workspace`` is unset so
    single-pod/two-pod deployments and tests keep the historical flat path.
    """
    ws = _workspace
    if not ws:
        return ""
    ws_abs = os.path.abspath(ws)
    digest = hashlib.sha1(ws_abs.encode("utf-8")).hexdigest()[:8]
    base = os.path.basename(ws_abs.rstrip("/")) or "ws"
    return f"{base}-{digest}"


def _default_provision_target() -> str:
    """Pick a writable install dir for the running topology.

    Two-pod (Stanford) env-worker Jobs mount a writable ``/scratch`` emptyDir, so
    prefer it when it actually exists and is writable. Single-pod HeLx (RENCI)
    runs env_worker as a **non-root in-pod subprocess** with no ``/scratch`` — a
    hardcoded ``/scratch`` default raised ``PermissionError`` there, so fall back
    to a user-writable temp dir. Either topology can still pin an explicit path
    via ``VIVARIUM_ENV_WORKER_SITE``.

    The site is namespaced per-workspace (``<base>/env-worker-site/<ws-leaf>``)
    when a workspace is known, so concurrent workbenches on one host never share a
    single install dir (see ``_workspace_site_leaf``). The shared parent still
    hosts the cross-workspace ``pkg-cache`` wheel cache (``_provision_cache_dir``),
    which is content-addressed and safe to share.
    """
    scratch = "/scratch"
    if os.path.isdir(scratch) and os.access(scratch, os.W_OK):
        base = os.path.join(scratch, _PROVISION_SITE_DIRNAME)
    else:
        base = os.path.join(tempfile.gettempdir(), _PROVISION_SITE_DIRNAME)
    leaf = _workspace_site_leaf()
    return os.path.join(base, leaf) if leaf else base


def _provision_target() -> str:
    """Writable dir the pushed modules install into (overridable for tests/dev)."""
    return os.environ.get("VIVARIUM_ENV_WORKER_SITE") or _default_provision_target()


def _pip_target_for_spec(spec: dict) -> "str | None":
    """The pip install target for one workspace ``imports`` spec, or None to skip.

    - ``mode: pypi`` -> the PyPI name.
    - anything with a git ``source`` (reference / submodule mode) -> a network
      ``git+<source>@<ref>`` install. The workbench-side ``external/<name>``
      editable path is deliberately NOT used — it does not exist in this pod.
    """
    mode = str(spec.get("mode") or "").lower()
    if mode == "pypi":
        name = spec.get("pypi_name") or spec.get("package") or spec.get("name")
        return str(name) if name else None
    source = spec.get("source")
    if source:
        ref = spec.get("ref")
        return f"git+{source}@{ref}" if ref else f"git+{source}"
    # A pypi_name without an explicit mode is still installable.
    if spec.get("pypi_name"):
        return str(spec["pypi_name"])
    return None


def _import_name_for_spec(spec: dict) -> "str | None":
    """The top-level importable module name for a spec — for a cheap "is this
    already importable in THIS worker?" probe. Prefer an explicit ``package``;
    else normalize a pypi/name (``viva-munk`` -> ``viva_munk``). Best-effort:
    a wrong guess just means we don't skip and fall through to installing."""
    pkg = spec.get("package")
    if pkg:
        return str(pkg)
    nm = spec.get("pypi_name") or spec.get("name")
    return str(nm).replace("-", "_") if nm else None


def _provision_cache_dir() -> "str | None":
    """A pip/uv download cache dir so a re-provision (pod restart / fresh worker)
    reuses wheels instead of re-downloading. Honors an existing
    ``UV_CACHE_DIR``/``PIP_CACHE_DIR`` (a deployment can point those at the PVC to
    survive restarts); otherwise a dir alongside the provision target."""
    for env in ("UV_CACHE_DIR", "PIP_CACHE_DIR"):
        v = os.environ.get(env)
        if v:
            return v
    try:
        return os.path.join(os.path.dirname(_provision_target()), "pkg-cache")
    except Exception:  # noqa: BLE001
        return None


def _interpreter_has_pip(interpreter: str) -> bool:
    """Does ``interpreter`` have an importable ``pip``?

    uv-created venvs do NOT ship ``pip`` (#1575), so ``<py> -m pip install``
    fails there with ``No module named pip`` and provisioning reports every
    declared module as failed. We probe in-process when ``interpreter`` is this
    worker (cheap, honors a monkeypatched ``find_spec`` in tests); for a foreign
    interpreter we ask it directly."""
    if interpreter == sys.executable:
        try:
            return importlib.util.find_spec("pip") is not None
        except Exception:  # noqa: BLE001
            return False
    try:
        proc = subprocess.run([interpreter, "-c", "import pip"],
                              capture_output=True, timeout=30)
        return proc.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def _interpreter_can_import(interpreter: str, module: str) -> bool:
    """Is ``module`` importable in ``interpreter``? In-process for this worker
    (so a monkeypatched ``find_spec`` still drives the skip tests), else probed
    out-of-process against the real target interpreter."""
    if interpreter == sys.executable:
        return importlib.util.find_spec(module) is not None
    probe = ("import importlib.util, sys; "
             f"sys.exit(0 if importlib.util.find_spec({module!r}) else 1)")
    proc = subprocess.run([interpreter, "-c", probe],
                          capture_output=True, timeout=60)
    return proc.returncode == 0


def _install_command(pkg: str, target: str, interpreter: str) -> "list[str] | None":
    """The command to install ``pkg`` into ``target`` for ``interpreter``.

    Prefer the interpreter's own ``pip`` when it has one; otherwise fall back to
    ``uv pip install --python <interpreter>``, which installs without needing pip
    inside the (uv-created) venv — the fix for #1575. Returns ``None`` when
    neither is available, so the caller reports a clean failure instead of
    crashing. ``--no-deps`` keeps the install cheap and hang-proof (see
    _provision_modules)."""
    if _interpreter_has_pip(interpreter):
        return [interpreter, "-m", "pip", "install", "--no-deps", "--target", target, pkg]
    uv = shutil.which("uv")
    if uv:
        return [uv, "pip", "install", "--no-deps",
                "--python", interpreter, "--target", target, pkg]
    return None


def _provision_modules(specs: "list[dict] | None", *, target: "str | None" = None,
                       timeout: float = 600.0,
                       interpreter: "str | None" = None) -> "list[dict]":
    """pip-install each spec into ``target`` and make them importable.

    Returns one ``{name, ok, detail}`` per spec. Never raises.

    A spec that is ALREADY importable in this worker is skipped (no reinstall):
    on single-pod HeLx the worker runs the workspace venv the Catalog install
    already populated, so a ``pip --target`` reinstall would re-download and even
    re-clone a package that is already present. A shared pip/uv cache dir makes
    any real install reuse wheels across restarts.
    """
    target = target or _provision_target()
    interpreter = interpreter or sys.executable
    results: list[dict] = []
    try:
        os.makedirs(target, exist_ok=True)
    except Exception as e:  # noqa: BLE001
        return [{"name": (s.get("name") or "?"), "ok": False,
                 "detail": f"target unusable: {type(e).__name__}: {e}"} for s in (specs or [])]
    cache_dir = _provision_cache_dir()
    if cache_dir:
        try:
            os.makedirs(cache_dir, exist_ok=True)
        except Exception:  # noqa: BLE001
            cache_dir = None
    sub_env = dict(os.environ)
    if cache_dir:
        sub_env.setdefault("PIP_CACHE_DIR", cache_dir)
        sub_env.setdefault("UV_CACHE_DIR", cache_dir)
    for spec in specs or []:
        name = spec.get("name") or spec.get("package") or "?"
        imp = _import_name_for_spec(spec)
        if imp:
            try:
                if _interpreter_can_import(interpreter, imp):
                    # Already importable here — no reinstall needed; the
                    # install_modules handler still re-scans discovery.
                    results.append({"name": name, "ok": True, "detail": "already importable"})
                    continue
            except Exception:  # noqa: BLE001 — a half-broken pkg can raise; install it
                pass
        pkg = _pip_target_for_spec(spec)
        if not pkg:
            results.append({"name": name, "ok": False, "detail": "no installable form (skipped)"})
            continue
        try:
            # ``--no-deps``: provisioning only needs the module ITSELF importable
            # in the worker; its dependencies are already present in the pod's
            # base venv (the image build / Catalog install put them there) and
            # resolve from ``sys.path``. Resolving deps here is not only redundant,
            # it HANGS: an ecosystem dep that isn't on PyPI (e.g. a module that
            # depends on ``vivarium-workbench``, which is git-only) sends pip into
            # repeated index lookups that burn the whole ``timeout`` — turning a
            # no-op re-provision of an already-installed module into a multi-minute
            # pod-startup stall. The find_spec skip above catches the common case;
            # ``--no-deps`` makes the fallback install cheap and hang-proof when a
            # package's import name doesn't match its spec (so the skip misses).
            cmd = _install_command(pkg, target, interpreter)
            if cmd is None:
                # Neither pip (uv venvs ship none — #1575) nor uv is available to
                # perform the install; report cleanly rather than crash.
                results.append({"name": name, "ok": False,
                                "detail": "no pip or uv available to install"})
                continue
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout, env=sub_env,
            )
        except subprocess.TimeoutExpired:
            results.append({"name": name, "ok": False, "detail": f"install timed out after {timeout:.0f}s"})
            continue
        except Exception as e:  # noqa: BLE001
            results.append({"name": name, "ok": False, "detail": f"pip launch failed: {type(e).__name__}: {e}"})
            continue
        if proc.returncode == 0:
            results.append({"name": name, "ok": True, "detail": "installed"})
        else:
            tail = (proc.stderr or "").strip().splitlines()
            results.append({"name": name, "ok": False,
                            "detail": tail[-1] if tail else f"pip exited {proc.returncode}"})
    # Make freshly installed packages importable by THIS process and any child
    # (build_core shells out): front of sys.path + PYTHONPATH, and drop stale
    # import caches so a previously-missing module now resolves.
    if any(r["ok"] for r in results):
        if target in sys.path:
            sys.path.remove(target)
        sys.path.insert(0, target)
        existing = os.environ.get("PYTHONPATH")
        parts = [target] + ([existing] if existing else [])
        os.environ["PYTHONPATH"] = os.pathsep.join(parts)
        importlib.invalidate_caches()
    return results


def _run_composite(params: dict) -> dict:
    """Run a composite IN THIS WARM WORKER — reusing the already-imported
    workspace stack + core — instead of a cold ``run-composite`` subprocess.

    This is the warm-run fast path for short/interactive runs (plan 2027 §1.2:
    keep a warm worker): it reads the SAME run-request file the detached runner
    uses and calls :func:`run_runner.execute`, so the result (runs.db, store,
    metadata) is byte-identical to the subprocess path — it just skips the cold
    spawn + base-stack import + first ``build_core``/discovery.

    The hard-runtime watchdog's ``os._exit`` would kill this SHARED worker, so it
    is neutralized here (a stuck run raises instead, and the worker survives);
    callers must still gate LONG runs to the detached path. Returns
    ``{ok, return_code, run_id}``.
    """
    from pathlib import Path

    request_path = (params or {}).get("request_path")
    if not request_path:
        return {"ok": False, "error": "run_composite requires request_path"}
    try:
        from vivarium_workbench.lib import run_runner
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"run_runner unavailable: {e}"}

    run_id = (params or {}).get("run_id")
    _orig = getattr(run_runner, "_force_terminate_stuck_run", None)

    def _raise_instead(req, step):  # keep the warm worker alive on a stuck run
        raise RuntimeError(f"run exceeded max runtime at step {step}")

    if _orig is not None:
        run_runner._force_terminate_stuck_run = _raise_instead
    try:
        rc = run_runner.execute(Path(request_path))
    except Exception as e:  # noqa: BLE001
        import traceback as _tb
        return {"ok": False, "run_id": run_id,
                "error": f"{type(e).__name__}: {e}", "traceback": _tb.format_exc()[-1500:]}
    finally:
        if _orig is not None:
            run_runner._force_terminate_stuck_run = _orig
    return {"ok": rc == 0, "return_code": rc, "run_id": run_id}


def _handle(method: str, params: dict) -> dict:
    """Dispatch one method (spec §11)."""
    if method == "ping":
        return {"ok": True, "uptime_s": time.monotonic() - _started}
    if method == "initialize":
        # Handshake. build_core is deferred to the environment methods (warm on
        # first query, protocol §17), keeping initialize cheap.
        return {
            "protocol_version": PROTOCOL_VERSION,
            "workspace": _workspace,
            "python": sys.version.split()[0],
            "pid": os.getpid(),
            "capabilities": _CAPABILITIES,
        }
    if method == "list_generators":
        return _list_generators()
    if method == "registry_catalog":
        return _registry_catalog()
    if method == "run_process":
        return _run_process(params)
    if method == "run_composite":
        return _run_composite(params)
    if method == "process_template":
        return _process_template(params)
    if method == "process_source":
        return _process_source(params)
    if method == "process_source_write":
        return _process_source_write(params)
    if method == "composite_source":
        return _composite_source(params)
    if method == "composite_source_write":
        return _composite_source_write(params)
    if method == "scaffold_template":
        return _scaffold_template(params)
    if method == "authoring_validate":
        return _authoring_validate(params)
    if method == "authoring_create":
        return _authoring_create(params)
    if method == "viz_classes":
        return _list_visualizations()
    if method == "resolve_composite_state":
        return _resolve_composite_state(params)
    if method == "config_to_composite":
        return _config_to_composite(params)
    if method == "composite_addresses":
        return _composite_addresses(params)
    if method == "composite_export":
        return _composite_export(params)
    if method == "composite_contract_audit":
        return _composite_contract_audit(params)
    if method == "resolve_inner_composite_state":
        return _resolve_inner_composite_state(params)
    if method == "observables":
        return _observables(params)
    if method == "study_readout_check":
        return _study_readout_check(params)
    if method == "attach_process_docs":
        return _attach_process_docs_method(params)
    if method == "discover_composites":
        return _discover_composites()
    if method == "composites_full":
        return _composites_full()
    if method == "validate_generated_visualization":
        return _validate_generated_visualization(params)
    if method == "run_study_analyses":
        return _run_study_analyses(params)
    if method == "study_precheck":
        return _study_precheck(params)
    if method == "run_study":
        return _run_study(params)
    if method == "run_investigation_analysis":
        return _run_investigation_analysis(params)
    if method == "viz_class_inputs":
        return _viz_class_inputs()
    if method == "render_viz_doc":
        return _render_viz_doc(params)
    if method == "viz_preview":
        return _viz_preview(params)
    if method == "report_core_snapshot":
        return _report_core_snapshot(params)
    if method == "reexport_map":
        return _reexport_map(params)
    if method == "data_sources_provider":
        return _data_sources_provider(params)
    if method == "analysis_viewers":
        return _analysis_viewers(params)
    if method == "install_modules":
        # Runtime provisioning: the workbench pushes the workspace's declared
        # module install specs so composites that reference them can register
        # here. Works both cold (two-pod, before any discovery) and warm
        # (single-pod, after discovery already latched) — see below. Idempotent.
        mods = params.get("modules") or []
        results = _provision_modules(mods)
        # Any push of modules means the workspace's importable set may have
        # changed, so re-arm discovery for the next query. Guard on a non-empty
        # push so an empty call stays a cheap no-op. This also covers single-pod,
        # where the package is already in the shared venv and the only thing
        # missing was the re-scan (the pip-to-target install may even no-op).
        if mods:
            _reset_generator_discovery()
        return {"ok": True, "results": results}
    if method == "shutdown":
        return {"ok": True}
    raise _MethodError(-32601, f"unknown method: {method!r}")


def _serve(sock: socket.socket, idle_timeout: float | None = None) -> None:
    """Serial request loop (spec §8): one request at a time, FIFO.

    ``idle_timeout`` bounds only the wait for the NEXT REQUEST, and is cleared
    for the duration of the call itself. That distinction is the whole point:
    the plan's §E asked "what must the idle reaper know so it does not reap a
    worker mid-job", and the answer is that idleness is the gap BETWEEN frames,
    never the time spent inside one. A `run_study` that takes an hour is not
    idle for any of it.

    Reaping is also a clean exit, not a crash. The bug this replaces surfaced as
    an unhandled ``TimeoutError`` traceback and a pod in ``Error`` — which reads
    as a fault rather than as a worker that was no longer needed.
    """
    while True:
        # Idle window: waiting for a header, holding nothing.
        with contextlib.suppress(OSError):
            sock.settimeout(idle_timeout)
        try:
            req = _read_frame(sock)
        except (TimeoutError, socket.timeout):
            print(
                f"env_worker: idle for {idle_timeout}s with no request; exiting cleanly",
                file=sys.stderr,
                flush=True,
            )
            return
        # In-call window: a slow method must never look like an idle worker.
        with contextlib.suppress(OSError):
            sock.settimeout(None)
        if req is None:  # parent closed the connection
            return
        rid = req.get("id")
        method = req.get("method")
        try:
            result = _handle(method, req.get("params") or {})
            _write_frame(sock, {"jsonrpc": "2.0", "id": rid, "result": result})
            if method == "shutdown":
                return
        except _MethodError as e:
            _write_frame(sock, {"jsonrpc": "2.0", "id": rid, "error": {
                "code": e.code, "message": e.message, "data": e.data}})
        except Exception as e:  # noqa: BLE001 — surface as a structured env error (spec §9)
            _write_frame(sock, {"jsonrpc": "2.0", "id": rid, "error": {
                "code": 2000, "message": str(e),
                "data": {"exc_type": type(e).__name__,
                         "traceback_tail": traceback.format_exc()[-2000:]}}})


def _dial_back(target: str, token: str | None, timeout: float) -> socket.socket:
    """Connect to the workbench and prove the token (dial-back transport).

    The workbench listens; we connect. Its first-frame handshake is a transport
    concern and deliberately sits *below* the protocol — the workbench closes the
    connection on a bad token before any JSON-RPC is exchanged, so an unauthorized
    peer never reaches the method catalog.
    """
    if not token:
        raise SystemExit("--connect-to requires --token or $VIVARIUM_ENV_WORKER_TOKEN")
    host, _, port = target.rpartition(":")
    if not host or not port.isdigit():
        raise SystemExit(f"--connect-to expects HOST:PORT, got {target!r}")
    sock = socket.create_connection((host, int(port)), timeout=timeout)
    body = json.dumps({"token": token}).encode("utf-8")
    sock.sendall(struct.pack(">I", len(body)) + body)
    # `create_connection(timeout=...)` sets the timeout for the socket's WHOLE
    # LIFE, not just the connect. Left in place it becomes an accidental idle
    # deadline: `_serve` blocks in recv() waiting for the next request, and 30 s
    # later the worker dies with an unhandled TimeoutError mid-session. That is
    # exactly what was happening -- measured on dev at 30 s to the second, with
    # `TimeoutError: timed out` raised out of `_recv_exact`.
    #
    # Clear it here. Idle is a policy decision that belongs to `_serve`, which
    # knows whether a call is in flight; a connect timeout does not.
    sock.settimeout(None)
    # Notice a peer that dies without closing (a viva-api pod evicted, a node
    # lost). Without this, a blocking recv on a half-open connection waits for
    # the OS default, which is hours.
    with contextlib.suppress(OSError):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    return sock


def main(argv=None) -> int:
    global _workspace
    parser = argparse.ArgumentParser(prog="env_worker")
    # Exactly one transport. --socket-fd is the local adapter (spec §5): an
    # inherited socketpair end. --connect-to is the dial-back adapter used when
    # the worker runs in its own pod from the simulator image (REFACTOR-PLAN
    # §2A.8): there is no parent to inherit from, so the worker connects out.
    transport = parser.add_mutually_exclusive_group(required=True)
    transport.add_argument("--socket-fd", type=int)
    transport.add_argument("--connect-to", metavar="HOST:PORT")
    parser.add_argument("--token", default=os.environ.get("VIVARIUM_ENV_WORKER_TOKEN"),
                        help="dial-back handshake token; defaults to $VIVARIUM_ENV_WORKER_TOKEN "
                             "so it need not appear in the pod's command line")
    parser.add_argument("--connect-timeout", type=float, default=30.0,
                        help="seconds to wait for the dial-back CONNECT only; it no longer "
                             "leaks into the serve loop (see _dial_back)")
    # 0 disables. Default matches the documented ENV_WORKER_IDLE_TTL so the two
    # transports agree on what "idle" means; a worker nobody stops should not
    # live forever, but 30s was never the intended number.
    parser.add_argument("--idle-timeout", type=float,
                        default=float(os.environ.get("VIVARIUM_ENV_WORKER_IDLE_TIMEOUT", "900")))
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args(argv)
    _workspace = args.workspace

    # Make the workspace's OWN package importable in this worker process, once,
    # for every capability — not just the ~two dozen that each repeat
    # `sys.path.insert(0, _workspace)` before importing workspace code. The
    # worker is launched as `python <env_worker.py> --workspace <dir>` (a script
    # invocation, so sys.path[0] is THIS file's directory, not the workspace),
    # with cwd=<workspace> but no PYTHONPATH — so neither `-c`/`-m`'s cwd-on-path
    # trick nor an inherited PYTHONPATH applies here. When the worker runs on the
    # fallback (workbench) interpreter because the workspace has no `.venv`
    # (env_resolver._fallback_interpreter), a pure-Python workspace package like
    # `pbg_smoke` is otherwise unimportable, and a capability that forgot the
    # per-call insert fails deep inside: `run_study` had no insert, so the
    # workspace's `@composite_generator`s never registered and every study run
    # died with "composite not found" / HTTP 502 (reported by a Claude Science
    # field test on a `.venv`-less workspace).
    #
    # Prepend (matching the existing per-capability inserts, which this hoists)
    # and idempotently: when a real workspace `.venv` has the package installed,
    # the worker runs on THAT interpreter and the editable install resolves to
    # the same tree, so this is a no-op in practice and never shadows a genuinely
    # provisioned environment.
    if _workspace and os.path.isdir(_workspace) and _workspace not in sys.path:
        sys.path.insert(0, _workspace)

    # This process IS the env worker: generator discovery reached from inside it
    # (composites_full -> composite_lookup.composites_data) runs here, in-process,
    # never through the pool -- which would launch a NESTED worker (and in a hosted
    # pod, which has no backend plugin, could not launch one at all).
    # Guarded like every other workbench import here: the worker must still start in an interpreter that cannot
    # import vivarium_workbench.lib (or PyYAML); only composites_full needs the hook.
    try:
        from viva_core import composite_lookup
        composite_lookup.IN_WORKER_DISCOVER = _discover_composites
    except ImportError:
        pass

    # A workspace that does not exist is not a workspace. Without this the worker
    # starts happily and _list_generators() falls through to discover_generators()
    # -- a GLOBAL scan of everything installed in the image -- so a mistyped or
    # unmounted path yields a populated, plausible, WRONG answer rather than an
    # error. Observed on dev: a bogus path returned 53 generators (19 of them from
    # an unrelated package) where the real workspace returns 33.
    #
    # Checked only for the dial-back transport: a local worker is spawned by a
    # parent that already resolved the path, and tests spawn against tmp dirs.
    if args.connect_to is not None and not os.path.isdir(args.workspace):
        raise SystemExit(
            f"env_worker: --workspace {args.workspace!r} is not a directory. "
            "A hosted worker reads the simulator image's own checkout; check "
            "ENV_WORKER_WORKSPACE_PATH on the deployment."
        )

    if args.connect_to is not None:
        sock = _dial_back(args.connect_to, args.token, args.connect_timeout)
    else:
        # Wrap the inherited fd as an AF_UNIX stream socket (the socketpair peer).
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM, fileno=args.socket_fd)
    try:
        _serve(sock, idle_timeout=(args.idle_timeout if args.idle_timeout > 0 else None))
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
