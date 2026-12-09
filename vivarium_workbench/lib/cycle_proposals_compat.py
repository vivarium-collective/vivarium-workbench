"""Version-tolerant shims for discovery-engine's per-cycle proposal storage.

discovery-engine >=0.9 unified the four per-cycle proposal working arrays
(``capability_gaps`` / ``viz_proposals`` / ``revision_proposals`` /
``model_acquisition_proposals``) into a single persisted ``cycle_proposals``
container. The engine's loaders (``discover.load_cycle_inputs``,
``load_yaml_mapping``) do NOT auto-hydrate the legacy working arrays, so any
workbench code that loads an inv spec and then reads e.g.
``spec.get("capability_gaps")`` gets ``None`` on a real (post-cycle/post-accept)
spec even though the data is present under ``cycle_proposals``.

These helpers restore location-agnostic access:

* :func:`hydrate_proposals` — call right after a spec is loaded, before any read
  of a legacy proposal array; repopulates the legacy working arrays from the
  container (and from any legacy top-level arrays, for back-compat).
* :func:`finalize_proposals` — call after EDITING a legacy working array on a
  write path; folds the edit back into the authoritative ``cycle_proposals``
  container and drops the legacy arrays, so the container stays the sole on-disk
  shape (no stale shadow).

Both are no-ops on older discovery-engine (no ``cycle_proposals`` module) and on
a spec without the structure — the import is guarded so the workbench keeps
working against DE <0.9.
"""
from __future__ import annotations


def hydrate_proposals(spec: dict) -> None:
    """Hydrate the legacy per-cycle proposal working arrays onto ``spec`` from the
    DE >=0.9 ``cycle_proposals`` container so reads are location-agnostic.

    No-op on older discovery-engine or a spec without the container."""
    try:
        from discovery_engine.discover.cycle_proposals import hydrate_cycle_proposals
    except Exception:
        return
    try:
        hydrate_cycle_proposals(spec)
    except Exception:
        pass


def finalize_proposals(spec: dict) -> None:
    """Fold edits made to the legacy working arrays back into the authoritative
    ``cycle_proposals`` container and drop the legacy arrays (the DE >=0.9
    edit-then-persist pattern), so a write path never leaves a stale shadow.

    No-op on older discovery-engine or a spec without proposal data."""
    try:
        from discovery_engine.discover.cycle_proposals import finalize_cycle_proposals
    except Exception:
        return
    try:
        finalize_cycle_proposals(spec)
    except Exception:
        pass
