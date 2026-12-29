"""Per-store **coupling** surface for a live composite — the positive resolved
guarantees plus the negative shift obligations, read from process-bigraph's
wire-check kernel (``process_bigraph.wire_check``).

Additive to the wiring audit (``viva_core.composite_audit.audit_composite``):
``coupling_report`` is attached under the ``coupling`` key of the composite-audit
result, so the HTTP composite-audit endpoint and the MCP ``composite_audit`` tool
both carry it. The authoritative detector lives in process-bigraph; this module
only projects its dataclasses to a JSON-safe shape (never a re-implementation).

Release-gated like the rest of the coupling program: a process-bigraph without
the wire-check kernel (or a bigraph-schema without ``bigraph_schema.coupling``)
degrades to ``{"status": "unavailable", "notice": ...}`` rather than raising, and
so does anything that is not a built composite.
"""
from __future__ import annotations

from typing import Any


def _store_key(path: Any) -> str:
    """A stable display key for a store/process path (``('a', 'b')`` → ``"a/b"``),
    matching the wiring audit's ``where`` keys."""
    if isinstance(path, (list, tuple)):
        return "/".join(str(p) for p in path)
    return str(path)


def _path_list(path: Any) -> list[str]:
    """The raw path as a list of string segments, for programmatic consumers."""
    if isinstance(path, (list, tuple)):
        return [str(p) for p in path]
    return [str(path)]


def coupling_report(comp: Any) -> dict[str, Any]:
    """Per-store coupling for a live ``process_bigraph.Composite``:

    - ``resolved`` — stores whose coupling is resolved and safe (≥1 producer, no
      shift): the positive guarantee a trust/MCP consumer reads. Each carries
      ``update_mode``, ``dimension`` (declared units or ``None``), ``producers``,
      and a ``trust`` tier (``"structural"`` — the type is the evidence).
    - ``shifts`` — output ports whose updates the store would apply differently
      (the obligations ``find_wire_shifts`` finds), each with a human ``message``.

    These are mutually exclusive per store. Shifts are advisory (they do not flip
    the composite audit's own pass/fail), so they are reported alongside, not
    folded into, the wiring status. Never raises; degrades to
    ``{"status": "unavailable", "notice": ...}``.
    """
    try:
        from process_bigraph.wire_check import (
            find_resolved_couplings,
            find_wire_shifts,
        )
    except Exception as e:  # noqa: BLE001 — pb too old / no coupling kernel
        return {"status": "unavailable",
                "notice": f"coupling kernel unavailable: {e}"}

    try:
        resolved = find_resolved_couplings(comp)
        shifts = find_wire_shifts(comp)
    except Exception as e:  # noqa: BLE001 — not a built composite, etc.
        return {"status": "unavailable",
                "notice": f"coupling detection unavailable: {e}"}

    resolved_out = [{
        "store": _store_key(r.store),
        "store_path": _path_list(r.store),
        "update_mode": r.update_mode,
        "dimension": r.dimension,
        "producers": r.producers,
        "trust": r.trust,
    } for r in resolved]

    shifts_out = [{
        "process": _store_key(s.path),
        "cls": s.cls,
        "port": s.port,
        "store": _store_key(s.store),
        "store_path": _path_list(s.store),
        "declared": s.declared,
        "applied": s.applied,
        "declared_by": list(s.declared_by),
        "message": str(s),
    } for s in shifts]

    return {
        "status": "available",
        "resolved": resolved_out,
        "shifts": shifts_out,
    }
