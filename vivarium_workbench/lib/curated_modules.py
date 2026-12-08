"""Curated ecosystem modules that install from PyPI alone.

The modules listed here are simulator/engine packages verified to resolve from
PyPI with no git host and no system/native toolchain — so they work in a
restricted sandbox (Claude's *Run code on this computer*), where the hosted
viva-mcp's git-based ``viva:catalog`` install path cannot reach a repo.

Each is an independent process-bigraph package. Installing one makes its processes
and composites importable and runnable in the environment (e.g. to wrap or compose
via ``/viva:model``). Its classes appear in a workspace's ``catalog`` /
``list_simulators`` once that workspace's core imports the package — the registry
reflects the workspace's own ``build_core``, so a bare starter won't list them
until a composite references them.

This is the single source of the known-installable set for both surfaces:

* ``vwb local init --with <keys>`` (``lib/local_init``) installs them into the
  bootstrap venv, and
* the local MCP's ``install_module`` tool (``lib/mcp_server``) installs one into
  the running workspace venv mid-session, gated to exactly this set.

Adding one: append a :class:`CuratedModule`. Keep the list PyPI-only — confirm
``uv pip install --dry-run <dist>`` resolves against PyPI with no git/native deps
before adding. (``viva-cobra``, ``viva-smoldyn``, ``viva-fenics`` and the
Julia-backed engines do **not** qualify today — they are git-only or need a
native toolchain.)
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CuratedModule:
    """One known PyPI-installable ecosystem module."""

    key: str  #: short handle used by ``--with`` and ``install_module``
    dist: str  #: the PyPI distribution name
    summary: str  #: one line, for listings
    heavy: bool = False  #: pulls a large/native wheel (slower install), still PyPI-only


#: The curated, PyPI-only set. Order is the display order.
CURATED_MODULES: tuple[CuratedModule, ...] = (
    CuratedModule(
        "tellurium", "viva-tellurium",
        "ODE / SBML simulation via libRoadRunner", heavy=True,
    ),
    CuratedModule(
        "munk", "viva-munk",
        "2D rigid-body physics (pymunk)",
    ),
    CuratedModule(
        "cpm", "viva-cpm",
        "Cellular Potts model — lattice cell dynamics",
    ),
    CuratedModule(
        "spatio-flux", "spatio-flux",
        "spatial dynamic FBA with diffusing particles",
    ),
)


def _index() -> dict[str, CuratedModule]:
    """Lookup by key *and* by dist name — both are accepted wherever a name is taken."""
    idx: dict[str, CuratedModule] = {}
    for m in CURATED_MODULES:
        idx[m.key] = m
        idx[m.dist] = m
    return idx


def known_names() -> list[str]:
    """The accepted handles (keys), sorted — for help text and error messages."""
    return sorted(m.key for m in CURATED_MODULES)


def resolve(names: "list[str] | tuple[str, ...] | None") -> tuple[list[CuratedModule], list[str]]:
    """Map requested names to curated modules, de-duplicated and order-preserving.

    A name may be a key (``cpm``) or a dist (``viva-cpm``); the special name
    ``all`` expands to every curated module. Returns ``(modules, unknown)`` where
    ``unknown`` lists names that matched nothing (the caller decides whether that
    is an error)."""
    idx = _index()
    out: list[CuratedModule] = []
    unknown: list[str] = []
    seen: set[str] = set()
    for raw in names or []:
        name = str(raw).strip()
        if not name:
            continue
        if name.lower() == "all":
            for m in CURATED_MODULES:
                if m.key not in seen:
                    seen.add(m.key)
                    out.append(m)
            continue
        found = idx.get(name)
        if found is None:
            unknown.append(name)
        elif found.key not in seen:
            seen.add(found.key)
            out.append(found)
    return out, unknown


def as_dicts() -> list[dict]:
    """The curated set as plain dicts, for the MCP catalog and ``--list-modules``."""
    return [
        {"key": m.key, "dist": m.dist, "summary": m.summary, "heavy": m.heavy}
        for m in CURATED_MODULES
    ]
