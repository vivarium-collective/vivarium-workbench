"""Workspace-local + installed-package composite discovery.

Mirrors discovery_engine.composite_spec + composite_discovery for the dashboard's
use. Self-contained: no dependency on pbg-superpowers (which is a Claude Code
plugin, not always pip-installable in workspace venvs).

Discovery sources:
  1. The workspace's own pbg_<slug>/composites/ directory.
  2. Every installed distribution whose dist-name starts with `pbg-`, scanned
     for a top-level `composites/` package alongside its other modules.

The latter is what makes `pbg-caspule`, `pbg-tellurium`, etc. surface their
demo composites in any workspace that has them installed.
"""
from __future__ import annotations
import difflib
import importlib.metadata as metadata
import importlib.util
import json

import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

from vivarium_workbench.lib.path_safety import is_plain_name
from viva_core.registry_config import _registry_include_pkgs


_FULL_PLACEHOLDER = re.compile(r"^\$\{([a-zA-Z_][a-zA-Z0-9_]*)\}$")
_INLINE_PLACEHOLDER = re.compile(r"\$\{([a-zA-Z_][a-zA-Z0-9_]*)\}")




def _composite_top_pkg(rec: dict) -> str:
    """Derive a composite record's top-level package (normalized).

    A composite record carries ``module`` (its dotted Python path, e.g.
    ``v2ecoli.composites.foo`` or ``spatio_flux.composites.metabolism``) and
    sometimes ``source`` (a workspace-relative or absolute path, e.g.
    ``v2ecoli/composites/foo.composite.yaml``). The package is the first dotted
    segment of ``module``; when ``module`` is empty, fall back to the first
    path segment of ``source``. Dashes are normalized to underscores so
    ``pbg-bioreactordesign`` ↔ ``pbg_bioreactordesign`` matches the allow-list.

    Returns ``""`` when neither field yields a usable package root.
    """
    mod = str(rec.get("module") or "").strip()
    if mod:
        return mod.split(".")[0].replace("-", "_")
    src = str(rec.get("source") or "").strip()
    if src:
        segs = [s for s in src.replace("\\", "/").split("/") if s.strip()]
        # Installed-package sources are absolute paths whose package dir is the
        # segment immediately before ``composites/`` (e.g.
        # ``/…/site-packages/spatio_flux/composites/x.yaml`` → ``spatio_flux``).
        # Workspace-relative sources start at the package dir itself
        # (``v2ecoli/composites/foo.yaml`` → ``v2ecoli``). Prefer the
        # before-``composites`` segment; otherwise fall back to the first.
        for i, seg in enumerate(segs):
            if seg == "composites" and i > 0:
                return segs[i - 1].split(".")[0].replace("-", "_")
        return segs[0].split(".")[0].replace("-", "_") if segs else ""
    return ""


def filter_composites(records: list, ws_data: "dict | None") -> list:
    """Apply the per-workspace registry allow-list to a list of composite dicts.

    Keeps a record when EITHER it is flagged ``workspace_local: True`` (the
    workspace's own composites are always shown) OR its top-level package (see
    :func:`_composite_top_pkg`) is in the normalized
    ``dashboard.registry.{include,modules}`` allow-list. Reuses
    ``viva_core.registry_config._registry_include_pkgs`` so dash/underscore
    normalization matches the process-registry and catalog filters.

    No-op when no allow-list is configured (``None``) → returns ``records``
    unchanged, preserving the historical "show every installed package" view.
    """
    if not isinstance(records, list):
        return records
    include = _registry_include_pkgs(ws_data)
    if include is None:
        return records

    def _keep(rec: dict) -> bool:
        if not isinstance(rec, dict):
            return False
        if rec.get("workspace_local") is True:
            return True
        return _composite_top_pkg(rec) in include

    return [r for r in records if _keep(r)]


def load_spec(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    return yaml.safe_load(text)


def resolve_generator_entry(spec_id: str, pkg: Optional[str] = None):
    """Resolve a ``@composite_generator`` entry by its short spec_id.

    Two gaps make a plain ``_REGISTRY.get(spec_id)`` miss for editable-workspace
    composites, so every run/flush/emitter lookup went through this same hole:

    1. ``_REGISTRY`` is keyed by ``entry.id`` — the fully-qualified module path
       (e.g. ``mosaic_compose.composites.community.mosaic_glv_vaginal``) — but the
       rest of the codebase passes the SHORT name (``entry.name``, e.g.
       ``mosaic_glv_vaginal``). The key never matches the short spec_id, so an
       import-registered composite is invisible to ``.get(spec_id)``.
    2. An editable-install workspace package isn't reached by
       ``discover_generators()`` (``packages_distributions()`` misses it — a
       known uv/hatchling editable gap, e.g. dist 'genesis' vs import package
       'viva_genesis'); its composites register only as a side effect of
       importing the package.

    So: look up by key; if missing and ``pkg`` is given, import it (and prefer
    its ``build_core``, the convention's registration hook) and retry by key;
    finally fall back to matching ``entry.name`` across the registry. Returns the
    ``GeneratorEntry`` or ``None``.
    """
    try:
        from process_bigraph.composite_generator import _REGISTRY, discover_generators
    except Exception:
        return None

    def _lookup():
        # _REGISTRY is keyed by entry.id (the fully-qualified module path), but
        # spec_id is usually the short entry.name -- match either.
        hit = _REGISTRY.get(spec_id)
        if hit is not None:
            return hit
        for candidate in _REGISTRY.values():
            if getattr(candidate, "name", None) == spec_id:
                return candidate
        return None

    # 1) Already registered (warm process, or imported earlier this process).
    entry = _lookup()
    if entry is not None:
        return entry

    # 2) Targeted import FIRST. A workspace-local @composite_generator registers
    # simply by importing its package, so try that before the global
    # discover_generators() walk in step 3 -- that walk imports every installed
    # pbg-*/process distribution (minutes cold), and a run of the workspace's own
    # composite must not have to pay it. (Previously the walk ran first whenever
    # _REGISTRY was empty -- i.e. on every cold detached run worker.)
    if pkg:
        try:
            __import__(pkg)
            try:
                core_mod = __import__(f"{pkg}.core", fromlist=["build_core"])
                if hasattr(core_mod, "build_core"):
                    core_mod.build_core()
            except Exception:
                pass
        except Exception:
            pass
        entry = _lookup()
        if entry is not None:
            return entry

    # 3) Global discovery walk -- only when the targeted import did not resolve it
    # (an installed-package composite outside `pkg`, or no `pkg` given).
    try:
        discover_generators()
    except Exception:
        pass
    return _lookup()


def _spec_record(spec: dict, package: str, stem: str, path: Path,
                 ws_root: Path | None) -> dict | None:
    """Validate + shape one discovered spec into the dict the API returns."""
    if not isinstance(spec, dict) or "state" not in spec or "name" not in spec:
        return None
    try:
        rel = str(path.relative_to(ws_root)) if ws_root else str(path)
    except ValueError:
        rel = str(path)
    return {
        "id": f"{package}.composites.{stem}",
        "name": spec.get("name"),
        "description": spec.get("description", ""),
        "tags": spec.get("tags") or [],
        "parameters": spec.get("parameters") or {},
        "requires": spec.get("requires") or {},
        "source": rel,
        "_state": spec.get("state"),
        "_path": str(path),
    }


def _stem(path: Path) -> str:
    name = path.name
    for suffix in (".composite.yaml", ".composite.yml", ".composite.json"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _scan_composites_dir(composites_dir: Path, package: str,
                         ws_root: Path | None) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not composites_dir.is_dir():
        return out
    for pattern in ("*.composite.yaml", "*.composite.yml", "*.composite.json"):
        for path in composites_dir.glob(pattern):
            stem = _stem(path)
            try:
                rec = _spec_record(load_spec(path), package, stem, path, ws_root)
            except Exception:
                continue
            if rec is not None:
                out[rec["id"]] = rec
    return out


def discover_workspace_composites(ws_root: Path, package_path: str) -> dict[str, dict]:
    """Scan the workspace's own pbg_<slug>/composites/; return {id: spec}."""
    return _scan_composites_dir(ws_root / package_path / "composites",
                                package_path, ws_root)


def _discover_installed_composites(
    name_predicate: Callable[[str], bool] | None = None,
) -> dict[str, dict]:
    """Scan installed distributions' <package>/composites/ directory.

    Strategy: enumerate installed distributions (optionally filtered by
    `name_predicate` on the dist's raw `Name`), derive the canonical Python
    package name (`pbg-foo` → `pbg_foo`), then `importlib.util.find_spec` to
    resolve the on-disk package directory. The `dist.files` shape varies
    between regular and editable installs, so name derivation is more robust.

    Best-effort: any single distribution that errors during resolution/scan
    is skipped, never raising.
    """
    out: dict[str, dict] = {}
    seen_pkgs: set[str] = set()
    for dist in metadata.distributions():
        try:
            name = (dist.metadata.get("Name") or "").strip()
            if not name:
                continue
            if name_predicate is not None and not name_predicate(name):
                continue
            pkg_name = name.replace("-", "_")
            if pkg_name in seen_pkgs:
                continue  # Same package may appear twice (regular + editable shim)
            seen_pkgs.add(pkg_name)
            try:
                spec = importlib.util.find_spec(pkg_name)
            except (ImportError, ValueError):
                continue
            if not spec or not spec.submodule_search_locations:
                continue
            for loc in spec.submodule_search_locations:
                out.update(_scan_composites_dir(Path(loc) / "composites", pkg_name, None))
        except Exception:
            continue
    return out


def discover_installed_pbg_composites() -> dict[str, dict]:
    """Scan every installed pbg-* distribution's <package>/composites/ directory.

    Public, pbg-only behavior preserved for existing callers (the Composites
    tab / composite resolution). See :func:`discover_installed_composites_all`
    for the generalized (all-distributions) variant used by module content
    stats, which need to count packaged composites for ANY wheel-installed
    module, not just the `pbg-` naming convention.
    """
    return _discover_installed_composites(lambda n: n.startswith("pbg-"))


def discover_installed_composites_all() -> dict[str, dict]:
    """Scan EVERY installed distribution's <package>/composites/ directory.

    Generalization of :func:`discover_installed_pbg_composites` with no name
    filter -- so wheel-installed modules that don't follow the `pbg-` naming
    convention (or the post-rebrand `viva-` one) still surface their packaged
    composites. Best-effort throughout (skips a distribution on any error;
    never raises) since this runs over the whole installed environment.
    """
    return _discover_installed_composites(None)


def _derive_module_from_spec_id(spec_id: str) -> str:
    """Best-effort friendly module name from a spec id.

    `pkg.composites.foo` -> `pkg.composites`, otherwise the bit before the
    last dot (or the whole id if no dot).
    """
    if ".composites." in spec_id:
        return spec_id.split(".composites.", 1)[0] + ".composites"
    if "." in spec_id:
        return spec_id.rsplit(".", 1)[0]
    return spec_id


#: Set by the env worker's ``main`` (``env_worker.py``) to its own ``discover_composites`` method: THIS process IS
#: an env worker, so generator discovery runs here, in-process, and never asks the pool for a (nested) worker. A
#: hosted worker pod has no backend plugin to launch one with, and a nested local subprocess inside a 1 CPU / 2 GiB
#: pod is not an environment either -- the worker already is the environment. ``None`` everywhere else.
IN_WORKER_DISCOVER: Optional[Callable[[], dict]] = None


def _discover_generators_via_worker(ws_root: Path) -> dict:
    """``{gid: entry}`` generator composites from the workspace's env worker
    (so the HTTP process never imports ``@composite_generator`` modules). Soft-
    degrades to ``{}`` when the worker is unavailable — the same spec-only fallback
    as when pbg-superpowers isn't importable. Inside an env worker
    (:data:`IN_WORKER_DISCOVER`), the same discovery runs in-process."""
    if IN_WORKER_DISCOVER is not None:
        r = IN_WORKER_DISCOVER()
        return r.get("generators", {}) if isinstance(r, dict) else {}
    from viva_core.executor import ExecutorUnavailable, current
    try:
        r = current().call(ws_root, "discover_composites")
        return r.get("generators", {}) if isinstance(r, dict) else {}
    except ExecutorUnavailable:
        return {}


def _discover_workspace_generators(ws_root: Path, package_path: str) -> dict:
    """``{gid: entry}`` ``@composite_generator`` composites from the WORKSPACE
    package ONLY, discovered IN-PROCESS.

    The env-worker path (:func:`_discover_generators_via_worker`) exists so the
    long-lived HTTP process never imports generator modules; but it discovers
    via ``process_bigraph.composite_generator.discover_generators``, which walks
    and imports *every* installed bigraph-schema distribution (dozens of
    packages, minutes of cold imports + provisioning). A short-lived CLI caller
    that only renders the workspace's own composites — ``gen-readme`` — must not
    pay that: it would keep just the handful whose module is the workspace
    package anyway. This imports only this workspace's ``<pkg>/composites/*.py``
    so their decorators fire, then reads the process-bigraph registry for
    generator specs under ``package_path``. Returns the same entry-dict shape as
    the worker, so :func:`discover_all_composites`'s merge is unchanged.
    Best-effort: a composite module that fails to import is skipped (never
    raises), matching the env-wide path's per-module tolerance.
    """
    out: dict = {}
    comp_dir = Path(ws_root) / package_path / "composites"
    if not comp_dir.is_dir():
        return out
    import importlib
    for py in sorted(comp_dir.glob("*.py")):
        if py.stem.startswith("_"):
            continue
        try:
            importlib.import_module(f"{package_path}.composites.{py.stem}")
        except Exception:  # noqa: BLE001 — best-effort, skip an unimportable module
            continue
    try:
        from process_bigraph.composite_generator import _cs, _entry_for
        specs = _cs.all_specs()
    except Exception:  # noqa: BLE001 — no process-bigraph registry → spec-only
        return out
    ws_prefix = package_path + "."
    for sid, s in specs.items():
        if getattr(s, "kind", None) != "generator":
            continue
        try:
            e = _entry_for(s)
        except Exception:  # noqa: BLE001
            continue
        mod = getattr(e, "module", "") or ""
        if not (mod == package_path or mod.startswith(ws_prefix)):
            continue  # only THIS workspace's generators, not leaked installed ones
        out[sid] = {
            "name": e.name,
            "description": getattr(e, "description", "") or "",
            "parameters": getattr(e, "parameters", {}) or {},
            "module": mod,
            "default_n_steps": getattr(e, "default_n_steps", None),
            "preferred_time": getattr(e, "preferred_time", None),
            "visualizations": list(getattr(e, "visualizations", []) or []),
            "methods": list(getattr(e, "methods", []) or []),
            "fidelity": getattr(e, "fidelity", "") or "",
            "n_processes": getattr(e, "n_processes", None),
        }
    return out


def discover_all_composites(ws_root: Path, package_path: str,
                            *, scope: str = "all") -> dict[str, dict]:
    """Discover composites (see :func:`_discover_all_composites_live`).

    Frozen publish (env-worker forbidden): serve the committed composites
    snapshot instead; a missing snapshot aborts loudly (read_frozen raises).
    """
    from vivarium_workbench.lib.frozen import FrozenModeViolation, read_frozen
    try:
        return _discover_all_composites_live(ws_root, package_path, scope=scope)
    except FrozenModeViolation:
        out: dict[str, dict] = {}
        for rec in read_frozen(Path(ws_root), "composites").get("composites") or []:
            if isinstance(rec, dict) and rec.get("id"):
                out[str(rec["id"])] = rec
        return out


def _discover_all_composites_live(ws_root: Path, package_path: str,
                                  *, scope: str = "all") -> dict[str, dict]:
    """Discover composites from the workspace + every installed pbg-* package.

    If the workspace's package is also pip-installed (e.g., `pip install -e .`),
    the installed scan would re-find the same specs; the workspace scan runs
    first so workspace-relative `source` paths win.

    Also merges in `@composite_generator`-decorated functions from installed
    bigraph-schema-dependent packages via
    :func:`viva_superpowers.composite_discovery.discover_all`. Generator entries
    carry ``kind: "generator"`` and a ``module`` field; spec entries are tagged
    ``kind: "spec"`` and gain a derived ``module``. If pbg-superpowers is not
    importable the function falls back to spec-only behavior.
    """
    # scope="workspace": discover ONLY this workspace's composites (FS docs +
    # in-process workspace-package generators) — no installed-package scan, no
    # federation, no env-worker import of the whole environment. Used by the
    # gen-readme CLI, whose output keeps only workspace-local composites anyway.
    workspace_only = scope == "workspace"

    out: dict[str, dict] = {}
    out.update(discover_workspace_composites(ws_root, package_path))
    if not workspace_only:
        for spec_id, rec in discover_installed_pbg_composites().items():
            if spec_id not in out:
                out[spec_id] = rec

        # Federated composites from linked workspaces under external/ (read-only).
        from vivarium_workbench.lib import federation as _fed
        for spec_id, rec in _fed.federated_composites(ws_root).items():
            out.setdefault(spec_id, rec)

    # Tag every spec entry with kind + derived module (idempotent).
    for spec_id, rec in out.items():
        rec.setdefault("kind", "spec")
        if not rec.get("module"):
            rec["module"] = _derive_module_from_spec_id(spec_id)

    # Merge @composite_generator entries — discovered in the env worker (importing
    # generator modules is workspace Python, kept out of the HTTP process). The
    # workbench keeps the pure FS/YAML spec scan above + the shaping below.
    _generators = (_discover_workspace_generators(ws_root, package_path)
                   if workspace_only else _discover_generators_via_worker(ws_root))
    for gid, entry in _generators.items():
        if gid in out:
            continue
        rec: dict = {
            "id": gid,
            "kind": "generator",
            "name": entry.get("name") or gid.rsplit(".", 1)[-1],
            "description": entry.get("description", ""),
            "tags": [],
            "parameters": entry.get("parameters") or {},
            "requires": {},
            "module": entry.get("module") or _derive_module_from_spec_id(gid),
        }
        # Generator entries always carry default_n_steps (int | None); emit it
        # unconditionally so callers can rely on the key being present.
        rec["default_n_steps"] = entry.get("default_n_steps")
        rec["preferred_time"] = entry.get("preferred_time")
        # Canonical visualizations declared on @composite_generator. Always a
        # list (empty when the generator omits the field). The dashboard's
        # study-run handlers merge these defaults into the Study's viz list
        # so callers inherit the composite's simulation-report panels.
        rec["visualizations"] = list(entry.get("visualizations") or [])
        # Modeling-provenance (process-bigraph methods/fidelity). Always present
        # (empty list / "" when the generator declares none) so callers — e.g.
        # the investigation-graph "Methods · Simulations" card — can rely on the
        # keys and degrade gracefully.
        rec["methods"] = list(entry.get("methods") or [])
        rec["fidelity"] = entry.get("fidelity") or ""
        # Number of process/step nodes in the composite (emitter excluded),
        # counted by the env worker when it built the doc. None when unavailable.
        rec["n_processes"] = entry.get("n_processes")
        out[gid] = rec

    # Tag origin: own/installed/generator composites get origin_repo None
    # unless already set (federated recs already carry a truthy origin_repo).
    # Runs last so it covers every record, including generator entries merged
    # above.
    for rec in out.values():
        rec.setdefault("origin_repo", None)
        rec.setdefault("read_only", False)

    return out


def find_composite_path(ws_root: Path, package_path: str, spec_id: str) -> Path | None:
    """Resolve a composite spec id back to its on-disk path.

    Looks first in the workspace, then in installed pbg-* packages.
    """
    parts = spec_id.split(".composites.")
    if len(parts) != 2:
        return None
    pkg, stem = parts
    if not (is_plain_name(pkg) and is_plain_name(stem)):
        return None  # the id's segments become directory / file names; a path is not an id
    comp_dir = ws_root / pkg / "composites"
    # Workspace package first — the id's last segment as a filename stem.
    for suffix in (".composite.yaml", ".composite.yml", ".composite.json"):
        candidate = comp_dir / f"{stem}{suffix}"
        if candidate.is_file():
            return candidate
    # Fallback: the id's last segment may be the composite's `name` (with spaces
    # — e.g. "Interaction Modalities") rather than the filename stem
    # ("fig04a-interaction-modalities"). Scan for a spec whose name matches, so a
    # name-derived id still resolves to run (matches how resolve found it).
    if comp_dir.is_dir():
        for f in sorted(comp_dir.glob("*.composite.*")):
            try:
                text = f.read_text(encoding="utf-8")
                doc = (json.loads(text) if f.suffix.lower() == ".json"
                       else __import__("yaml").safe_load(text))
            except Exception:
                continue
            if isinstance(doc, dict) and doc.get("name") == stem:
                return f
    # Installed & federated packages. The workspace scan above resolves the
    # workspace's OWN package; this fallback resolves a spec that lives in an
    # installed distribution or a linked (federated) workspace under external/.
    # Historically only `pbg-*` distributions were scanned here, so a
    # wheel-installed package that does not follow that naming convention
    # (e.g. `spatio-flux`, or the post-rebrand `viva-*` packages) was invisible
    # and its composites failed to resolve with "not a registered composite" --
    # even though the LISTING path (discover_all_composites) already found them
    # via discover_installed_composites_all + federation. Consult the same
    # broadened set so resolve is consistent with list. pbg-* is tried first as
    # the fast path; each source is best-effort.
    def _federated_specs() -> dict[str, dict]:
        from vivarium_workbench.lib import federation as _fed  # noqa: PLC0415
        return _fed.federated_composites(ws_root)

    for _source in (
        discover_installed_pbg_composites,
        discover_installed_composites_all,
        _federated_specs,
    ):
        try:
            rec = _source().get(spec_id)
        except Exception:  # noqa: BLE001
            continue
        if rec and rec.get("_path"):
            p = Path(rec["_path"])
            if p.is_file():
                return p
    return None


def _cast(value: Any, declared_type: str | None) -> Any:
    if declared_type == "float":
        return float(value)
    if declared_type == "int":
        return int(value)
    if declared_type in ("string", "str"):
        return str(value)
    if declared_type == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("true", "1", "yes")
        return bool(value)
    return value


# Memoize the "known composite ids" set. Computing it runs a workspace/installed
# FS scan, a federation scan, AND an env_worker discover_composites call — the
# same discovery cost as the Composites tab. /api/simulations calls this on EVERY
# request (to annotate whether each run maps to a registered composite), and the
# Runs tab re-hits /api/simulations on a 15s poll, so an uncached call hammered
# the single env_worker just to flag a handful of runs. The set is composite-set
# stable (changes only when composites/installs change): memoize per (workspace,
# package_path) with a TTL, and clear it on any catalog change via
# active_workspace.invalidate (registered below). The TTL bounds drift from a
# freshly authored composite that doesn't go through the catalog path.
_KNOWN_COMPOSITES_CACHE: dict = {}


def _known_composites_ttl() -> float:
    try:
        return float(os.environ.get("VIVARIUM_WORKBENCH_KNOWN_COMPOSITES_TTL", "60"))
    except (TypeError, ValueError):
        return 60.0


def clear_known_composites_cache(ws_root: "Path | str | None" = None) -> None:
    """Drop the memoized known-composite-ids sets. Registered as an
    ``active_workspace`` clear callback so a catalog install/uninstall refreshes
    it immediately (same signal used by the registry/composites/catalog caches)."""
    _KNOWN_COMPOSITES_CACHE.clear()


def known_composite_ids(ws_root: Path, package_path: str | None = None) -> set[str]:
    """All composite spec ids resolvable in this workspace.

    Unions the workspace's own ``.composite.yaml`` specs, installed ``pbg-*``
    package specs, AND the live ``@composite_generator`` registry. This is the
    "known set" the composite-resolution lint checks a study's declared refs
    against. Tolerant: returns whatever it can discover; never raises.

    Memoized per (workspace, resolved package_path) with a TTL — the underlying
    discovery is expensive (FS + federation scans + an env_worker call) and this
    is called on every /api/simulations request. Invalidated on catalog changes.
    """
    ws_root = Path(ws_root)
    if package_path is None:
        try:
            ws_data = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8")) or {}
            package_path = ws_data.get("package_path") or (
                "pbg_" + str(ws_data.get("name", "")).replace("-", "_"))
        except Exception:  # noqa: BLE001
            package_path = ""

    cache_key = (str(ws_root), package_path or "")
    slot = _KNOWN_COMPOSITES_CACHE.get(cache_key)
    if slot and (time.time() - slot["ts"]) < _known_composites_ttl():
        return set(slot["ids"])

    ids: set[str] = set()
    try:
        # discover_all_composites now includes the generator registry (via the
        # env worker's discover_composites, belt-and-suspenders over discover_all),
        # so no separate in-process _REGISTRY union is needed here.
        ids.update(discover_all_composites(ws_root, package_path or "").keys())
    except Exception:  # noqa: BLE001
        pass
    _KNOWN_COMPOSITES_CACHE[cache_key] = {"ids": set(ids), "ts": time.time()}
    return ids


def _study_composite_refs(spec: dict) -> list[str]:
    """Collect the composite refs a study DECLARES: ``baseline[].composite``,
    ``conditions.baseline.composite``, ``conditions.variants[].composite`` and
    ``simulation_set[].composite``. (Run records use short aliases and are NOT
    treated as canonical declarations.) Order-preserving, de-duplicated."""
    refs: list[str] = []

    def _add(r):
        if isinstance(r, str) and r.strip() and r not in refs:
            refs.append(r.strip())

    for b in (spec.get("baseline") or []):
        if isinstance(b, dict):
            _add(b.get("composite"))
    conds = spec.get("conditions")
    if isinstance(conds, dict):
        bl = conds.get("baseline")
        if isinstance(bl, dict):
            _add(bl.get("composite"))
        elif isinstance(bl, list):
            # Multi-arm study: every arm is a baseline composite in its own right.
            for arm in bl:
                if isinstance(arm, dict):
                    _add(arm.get("composite"))
        for v in (conds.get("variants") or []):
            if isinstance(v, dict):
                _add(v.get("composite"))
    for s in (spec.get("simulation_set") or []):
        if isinstance(s, dict):
            _add(s.get("composite"))
    return refs


def composite_steps_index(ws_root: Path, package_path: str | None = None) -> dict[str, int]:
    """Map composite id / trailing-name / ``name`` → positive ``default_n_steps``.

    Best-effort (empty dict on any discovery failure). Powers the ``--steps N``
    hint on a study's/investigation's run command so a study stays "runnable
    like a composite" — N is its baseline composite's natural run length.
    """
    ws_root = Path(ws_root)
    if package_path is None:
        try:
            ws_data = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8")) or {}
            package_path = ws_data.get("package_path") or (
                "pbg_" + str(ws_data.get("name", "")).replace("-", "_"))
        except Exception:  # noqa: BLE001
            package_path = ""
    idx: dict[str, int] = {}
    try:
        for cid, rec in discover_all_composites(ws_root, package_path).items():
            n = rec.get("default_n_steps")
            if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
                continue
            idx[cid] = n
            idx[cid.split(".")[-1]] = n
            nm = rec.get("name")
            if isinstance(nm, str) and nm:
                idx[nm] = n
    except Exception:  # noqa: BLE001
        pass
    return idx


def baseline_steps_for_study(spec: dict, steps_index: dict) -> "int | None":
    """The study baseline composite's ``default_n_steps`` (or ``None``).

    Matches the study's first declared composite ref (baseline first, per
    :func:`_study_composite_refs`) against ``steps_index`` by full ref, the part
    after a ``local:``-style protocol, and the trailing name segment.
    """
    if not steps_index:
        return None
    for ref in _study_composite_refs(spec):
        for key in (ref, ref.split(":")[-1], ref.split(".")[-1]):
            n = steps_index.get(key)
            if n:
                return n
    return None


def composite_provenance_index(
        ws_root: Path, package_path: str | None = None) -> dict[str, dict]:
    """Map composite id / trailing-name / ``name`` → modeling-provenance dict.

    The value is ``{"methods": [...], "fidelity": "...", "name": "..."}`` drawn
    from the process-bigraph ``methods`` / ``fidelity`` fields a composite
    declares (see :func:`discover_all_composites`). Keyed the same three ways as
    :func:`composite_steps_index` so a study's short baseline alias, a
    ``local:``-prefixed ref, or a dotted id all resolve. A composite that
    declares neither field is still indexed (empty methods, ``""`` fidelity) so
    callers can tell "declared nothing" from "not found". Best-effort: returns
    ``{}`` on any discovery failure.
    """
    ws_root = Path(ws_root)
    if package_path is None:
        try:
            ws_data = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8")) or {}
            package_path = ws_data.get("package_path") or (
                "pbg_" + str(ws_data.get("name", "")).replace("-", "_"))
        except Exception:  # noqa: BLE001
            package_path = ""
    idx: dict[str, dict] = {}
    try:
        for cid, rec in discover_all_composites(ws_root, package_path).items():
            prov = {
                "methods": list(rec.get("methods") or []),
                "fidelity": rec.get("fidelity") or "",
                "name": rec.get("name") or cid.rsplit(".", 1)[-1],
            }
            idx[cid] = prov
            idx.setdefault(cid.split(".")[-1], prov)
            nm = rec.get("name")
            if isinstance(nm, str) and nm:
                idx.setdefault(nm, prov)
    except Exception:  # noqa: BLE001
        pass
    return idx


def baseline_provenance_for_study(spec: dict, prov_index: dict) -> "dict | None":
    """The study baseline composite's ``{methods, fidelity, name}`` (or ``None``).

    Mirrors :func:`baseline_steps_for_study`: matches the study's first declared
    composite ref (baseline first) against ``prov_index`` by full ref, the part
    after a ``local:``-style protocol, and the trailing dotted segment.
    """
    if not prov_index:
        return None
    for ref in _study_composite_refs(spec):
        for key in (ref, ref.split(":")[-1], ref.split(".")[-1]):
            p = prov_index.get(key)
            if p is not None:
                return p
    return None


def _ref_resolves(ref: str, known_ids: set[str]) -> bool:
    """A declared ref resolves if it's a known spec id, OR shares the trailing
    ``.composites.<slug>`` segment with one (so a short ``slug`` alias matches
    a dotted ``pkg.composites.slug`` id), OR its final dotted segment is a
    UNIQUE match against a known id's final dotted segment.

    The last rule exists because generator ids have the shape
    ``<pkg>.composites.<module>.<name>`` — a bare/short ref (e.g. just the
    generator ``name``, or ``pkg.composites.name`` without the module) only
    has that trailing ``<name>`` in common with the registered id, not a full
    ``.composites.`` tail. It's deliberately unique-only: if two or more
    known ids share the same final segment, resolving on that basis would be
    a guess, so we leave it unresolved (ambiguous) rather than risk a false
    positive.
    """
    if ref in known_ids:
        return True
    tail = ref.rsplit(".composites.", 1)[-1]
    for kid in known_ids:
        if kid == ref or kid.rsplit(".composites.", 1)[-1] == tail:
            return True
    final = ref.rsplit(".", 1)[-1]
    matches = [kid for kid in known_ids if kid.rsplit(".", 1)[-1] == final]
    return len(matches) == 1


def suggest_composite_ref(ref: str, known_ids) -> Optional[str]:
    """Return the single closest known composite id to a non-resolving
    ``ref``, or ``None`` if nothing is reasonably close.

    Tries a full-string :func:`difflib.get_close_matches` first (catches
    near-typos of a full id). When that comes up empty, falls back to
    matching on the final dotted segment only (catches e.g. a Python
    function name — ``build_glucose_biomodel_do`` — copied in place of the
    registered generator ``name`` — ``glucose-biomodel-do``, which the
    full-string comparison scores too low to surface). Deterministic
    (inputs sorted); never raises.
    """
    try:
        ids_sorted = sorted(known_ids)
        matches = difflib.get_close_matches(ref, ids_sorted, n=1, cutoff=0.5)
        if matches:
            return matches[0]
        final = ref.rsplit(".", 1)[-1]
        # Map each known id's final segment back to one id (first, in sorted
        # order, wins) so the fallback match is deterministic even when
        # several ids share a final segment.
        final_to_id: dict[str, str] = {}
        for kid in ids_sorted:
            key = kid.rsplit(".", 1)[-1]
            final_to_id.setdefault(key, kid)
        final_matches = difflib.get_close_matches(
            final, sorted(final_to_id), n=1, cutoff=0.5)
        if final_matches:
            return final_to_id[final_matches[0]]
        return None
    except Exception:  # noqa: BLE001 — suggestion is best-effort, never fatal
        return None


def annotate_composite_registered(sims: list[dict], known_ids: set[str]) -> None:
    """Set ``row['composite_registered']`` on each Simulations-DB row in place.

    Enforcement: every simulation must map to exactly one registered composite.
    A row's ``spec_id`` is registered when it resolves against ``known_ids``
    ALIAS-TOLERANTLY (:func:`_ref_resolves`) — so a run recorded with the short
    ``baseline`` alias (or the doubled ``…baseline.baseline`` id) is recognised
    as the registered dotted ``v2ecoli.composites.baseline``, not falsely flagged
    as unregistered. A missing/empty ``spec_id`` is False (no composite).
    """
    for s in sims:
        cid = s.get("spec_id")
        s["composite_registered"] = bool(cid and _ref_resolves(cid, known_ids))


def unresolved_study_composite_refs(spec: dict, known_ids: set[str]) -> list[str]:
    """Return the study's declared composite refs that DON'T resolve to any
    registered composite id.

    Prefers ``discovery_engine.reporting.linter.unresolved_composite_refs`` (the
    canonical, spec-only contract) when available; falls back to the local
    extraction + last-segment match. Defensive: never raises.

    The canonical linter is a STRICT membership test (``ref not in known_ids``)
    with no registry knowledge, so it can't resolve a short slug alias — e.g. a
    study declaring ``composite: baseline`` against the registered dotted id
    ``v2ecoli.composites.baseline``. The dashboard owns that alias semantics
    (see :func:`_ref_resolves`), so we keep it: a ref the strict linter flags is
    only reported when the local alias match ALSO can't resolve it. Without this
    every study using the short ``baseline`` alias false-flags as "composite not
    found in registry".
    """
    known = set(known_ids)
    try:
        from discovery_engine.reporting.linter import unresolved_composite_refs as _ps
        flagged = list(_ps(spec, known))
    except Exception:  # noqa: BLE001 — older/absent viva_superpowers → local fallback
        return [r for r in _study_composite_refs(spec) if not _ref_resolves(r, known)]
    return [r for r in flagged if not _ref_resolves(r, known)]


def pinned_simulator_installed(spec: dict) -> Optional[bool]:
    """Whether a study's pinned simulator distribution is importable HERE.

    A study may pin the simulator that owns its composite via a ``simulator:``
    block (``{package, ref, registry}`` — the per-study reproducibility
    contract). That package is an external distribution installed from the pin;
    in a *framework-only* render env (e.g. the read-only workbench publish, which
    installs the render framework but NOT the sim engines — several aren't
    pip-buildable in CI) it is deliberately absent, so NONE of its composites can
    resolve against the live registry.

    Returns:
      * ``True``  — the study pins a simulator and its distribution is installed.
      * ``False`` — the study pins a simulator and its distribution is NOT
        installed (its composite refs are *simulation-deferred*, not broken).
      * ``None``  — the study declares no usable ``simulator:`` pin, so this
        notion doesn't apply (callers keep their normal behavior).

    Callers use ``False`` to suppress the "composite not found in registry" lint:
    in a sim-absent env that banner can't tell a deferred ref from a broken one,
    so claiming "not found / may not be real" would be a false positive. Genuine
    broken-ref detection belongs where the sim IS installed (its own CI).
    """
    sim = (spec or {}).get("simulator")
    if not isinstance(sim, dict):
        return None
    pkg = sim.get("package")
    if not isinstance(pkg, str) or not pkg.strip():
        return None
    try:
        metadata.distribution(pkg.strip())
        return True
    except Exception:  # noqa: BLE001 — PackageNotFoundError (and any metadata hiccup)
        return False


def _dedupe_alias_composites(records: list) -> list:
    """Collapse a composite that's registered under more than one id.

    A ``@composite_generator(name="baseline")`` in a same-named module registers
    under the DOUBLED id ``v2ecoli.composites.baseline.baseline``; a workspace may
    add a clean-id alias ``v2ecoli.composites.baseline`` so short study refs
    resolve. Both then surface in discovery, listing the SAME composite twice.
    Collapse generator records that share (name, module), keeping the canonical
    id (the one equal to its module, else the shortest) so each composite appears
    once and the kept id is the resolvable/explorable one. Records without a
    module, or with a unique (name, module), pass through unchanged.

    Moved from ``vivarium_workbench.server`` (Task 6) so it can be shared by
    ``server._composites_data`` (imported back) and ``lib.catalog`` without
    duplication.
    """
    def _rank(rec, mod):
        rid = rec.get("id") or ""
        return (0 if rid == mod else 1, len(rid))

    kept: dict = {}
    order: list = []
    out: list = []
    for rec in records:
        mod = rec.get("module") or ""
        if not mod or rec.get("kind") != "generator":
            out.append(rec)
            continue
        key = (rec.get("name"), mod)
        prev = kept.get(key)
        if prev is None:
            kept[key] = rec
            order.append(key)
            out.append(rec)
        elif _rank(rec, mod) < _rank(prev, mod):
            out[out.index(prev)] = rec
            kept[key] = rec
        # else: drop the non-canonical duplicate
    return out


def composites_data(ws_root: Path, *, scope: str = "all") -> dict:
    """Pure data builder for GET /api/composites — returns ``{"composites": [...]}``.

    Discovers every composite visible to *ws_root* (workspace-local + installed
    ``pbg-*`` packages), applies the per-workspace registry allow-list, and
    collapses alias duplicates. Called by ``lib.composites_query`` (in a fresh
    subprocess) and by ``publish.build_bundle``.

    ``scope="workspace"`` restricts discovery to this workspace's OWN composites
    (FS docs + in-process workspace-package generators), skipping the installed-
    package / federation / env-worker environment scan. The ``gen-readme`` CLI
    uses it: it keeps only ``workspace_local`` rows anyway, and the env-wide scan
    imports every installed bigraph-schema package (the ``readme-check`` timeout).

    Moved from ``vivarium_workbench.server._composites_data`` so it has no
    dependency on the retired stdlib server or a module-global ``WORKSPACE``.
    """
    import importlib as _importlib

    ws_root = Path(ws_root)
    ws = str(ws_root)
    if ws not in sys.path:
        sys.path.insert(0, ws)
    try:
        ws_data = yaml.safe_load((ws_root / "workspace.yaml").read_text(encoding="utf-8"))
        pkg = ws_data.get("package_path") or ("pbg_" + ws_data.get("name", "").replace("-", "_"))
        try:
            _importlib.import_module(pkg)
        except Exception:
            pass
        specs = discover_all_composites(ws_root, pkg, scope=scope)
        ws_prefix_dot = pkg + "."
        out: list = []
        for s in specs.values():
            rec = {k: v for k, v in s.items() if not k.startswith("_")}
            rec.setdefault("kind", "spec")
            rec.setdefault("module", "")
            if "default_n_steps" not in rec:
                rec["default_n_steps"] = None
            if "preferred_time" not in rec:
                rec["preferred_time"] = None
            mod = rec.get("module") or ""
            rec["workspace_local"] = bool(mod == pkg or mod.startswith(ws_prefix_dot))
            out.append(rec)
        out = filter_composites(out, ws_data)
        out = _dedupe_alias_composites(out)
        return {"composites": out, "workspace_package": pkg}
    except Exception as e:
        return {"composites": [], "error": str(e)}


def substitute_parameters(state: Any, params: dict, overrides: dict | None = None) -> Any:
    overrides = overrides or {}
    if isinstance(state, dict):
        return {k: substitute_parameters(v, params, overrides) for k, v in state.items()}
    if isinstance(state, list):
        return [substitute_parameters(v, params, overrides) for v in state]
    if isinstance(state, str):
        m = _FULL_PLACEHOLDER.match(state)
        if m:
            pname = m.group(1)
            pdef = params.get(pname, {})
            raw = overrides.get(pname, pdef.get("default"))
            return _cast(raw, pdef.get("type"))
        if _INLINE_PLACEHOLDER.search(state):
            return _INLINE_PLACEHOLDER.sub(
                lambda mm: str(overrides.get(mm.group(1), params.get(mm.group(1), {}).get("default", ""))),
                state,
            )
    return state


# A catalog install/uninstall (or any workspace switch) makes the known-composite
# set stale; register the cache so active_workspace.invalidate() clears it on the
# same signal the registry/composites/catalog caches already use.
from vivarium_workbench.lib import active_workspace as _aw  # noqa: E402
_aw.register_clear_cb(clear_known_composites_cache)
