"""Process-level tool bodies for the local ``viva-local`` MCP — a single
process-bigraph **Process/Step** as a typed, contract-bearing unit an agent can
*discover* and *contract-test*, not only run inside a whole composite.

Server-free: each ``tool_*(ws_root, …)`` is a plain function over the workspace,
backed by :mod:`vivarium_workbench.lib.component_card` (which already projects a
process's typed ports + config to JSON Schema via bigraph-schema's
``to_json_schema``). This module adds the **contract** view on top: a
type-completeness grade, the typed/untyped port split, and a callable
**contract test** (static type-conformance of the declared interface).

Validation here is **type-conformance** (option A): do the declared ports carry
types the schema system can project? Runtime predicate conformance (the retired
``contract_strict`` layer) is deliberately out of scope — see
``docs/superpowers/specs/2026-12-14-process-as-mcp-tool-design.md``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

DESCRIBE_SCHEMA = "describe_process/v1"
TEST_SCHEMA = "test_process/v1"


def _port_names(ports: "dict | None") -> list[str]:
    return list(ports.keys()) if isinstance(ports, dict) else []


def _typed_split(ports: "dict | None", ports_schema: "dict | None") -> tuple[list[str], list[str]]:
    """Split a side's ports into (typed, untyped) by whether ``to_json_schema``
    produced a non-empty JSON Schema for each — the machine-checkable core of the
    typed interface. A port with an empty projection ``{}`` is untyped."""
    names = _port_names(ports)
    schema = ports_schema if isinstance(ports_schema, dict) else {}
    typed, untyped = [], []
    for name in names:
        proj = schema.get(name)
        (typed if isinstance(proj, dict) and proj else untyped).append(name)
    return typed, untyped


def _type_completeness(card: dict) -> tuple[float, dict[str, list[str]], dict[str, list[str]]]:
    """Fraction of declared ports (inputs + outputs) that carry a projectable type,
    plus the typed/untyped port names per side. ``1.0`` when every declared port is
    typed; ``0.0`` when none are (or there are no ports)."""
    ports = card.get("ports") or {}
    ports_schema = card.get("ports_schema") or {}
    typed: dict[str, list[str]] = {}
    untyped: dict[str, list[str]] = {}
    n_typed = n_total = 0
    for side in ("inputs", "outputs"):
        t, u = _typed_split(ports.get(side), ports_schema.get(side))
        typed[side], untyped[side] = t, u
        n_typed += len(t)
        n_total += len(t) + len(u)
    frac = (n_typed / n_total) if n_total else 0.0
    return round(frac, 4), typed, untyped


def _declared_contract(ws_root: Path, card: dict) -> dict | None:
    """Best-effort: the process's declared ``ProcessContract`` — prose (summary,
    per-port semantics, assumptions) plus the predicate-aware ``completeness`` grade
    and declared condition kinds. ``None`` when the class carries no structured
    contract or cannot be resolved in this process (the registry may have been built
    in the env-worker subprocess, so the class is not always importable here); the
    card's type-completeness stands on its own in that case."""
    try:
        from vivarium_workbench.lib import process_docs

        address = card.get("id") or card.get("name") or ""
        cls = process_docs._resolve_class(
            address if str(address).startswith("local:") else f"local:{address}"
        )
        if cls is None:
            return None
        contract = getattr(cls, "contract", None)
        prose = process_docs._contract_for_class(cls)  # None unless a real contract
        block: dict[str, Any] = {}
        if prose:
            block["summary"] = prose.get("summary", "")
            block["inputs"] = prose.get("inputs", {})
            block["outputs"] = prose.get("outputs", {})
            block["assumptions"] = prose.get("assumptions", [])
        # The predicate-aware completeness + declared conditions, from the kept
        # bigraph-schema audit kernel — only when a structured ProcessContract is present.
        if contract is not None and not isinstance(contract, dict):
            try:
                from bigraph_schema import contract_audit

                block["declared_completeness"] = round(float(contract_audit.completeness(contract)), 4)
            except Exception:
                pass
            try:
                conds = contract.conditions()  # declarative condition dicts
                block["condition_count"] = len(conds) if conds else 0
            except Exception:
                pass
        return block or None
    except Exception:
        return None


def tool_describe_process(ws_root: Path, process: str) -> dict[str, Any]:
    """Discover one Process/Step's **typed interface + contract** as one shape.

    Wraps the component card (ports + ports_schema + config_json_schema + kind +
    version) with a ``contract`` block: ``type_completeness`` (fraction of declared
    ports that carry a projectable type), the typed/untyped port split, and —
    best-effort — the declared ``ProcessContract`` prose + predicate-aware grade.
    ``process`` is a process name or address (as ``list_simulators`` gives)."""
    from vivarium_workbench.lib import component_card as _cc

    card = _cc.build_component_card(Path(ws_root), process)
    if card.get("error"):
        return {"schema": DESCRIBE_SCHEMA, "error": card["error"]}
    frac, typed, untyped = _type_completeness(card)
    contract: dict[str, Any] = {
        "type_completeness": frac,
        "typed_ports": typed,
        "untyped_ports": untyped,
    }
    declared = _declared_contract(Path(ws_root), card)
    if declared:
        contract["declared"] = declared
    return {
        "schema": DESCRIBE_SCHEMA,
        "id": card.get("id"),
        "name": card.get("name"),
        "kind": card.get("kind"),
        "models": card.get("models"),
        "ports": card.get("ports"),
        "ports_schema": card.get("ports_schema"),
        "config_schema": card.get("config_schema"),
        "config_json_schema": card.get("config_json_schema"),
        "contract": contract,
        "version": card.get("version"),
    }


def tool_test_process(ws_root: Path, process: str) -> dict[str, Any]:
    """Run the **contract test** for one Process/Step: static type-conformance of its
    declared interface. Checks that it declares ports, that every declared port carries
    a projectable type (``to_json_schema`` succeeds), and that any declared config
    projects too. Returns ``{ok, completeness, checks, issues}`` — ``ok`` is true when
    there are no failing checks. The same checks back the per-process pytest generator,
    so the contract tests are available, not ad-hoc."""
    from vivarium_workbench.lib import component_card as _cc

    card = _cc.build_component_card(Path(ws_root), process)
    if card.get("error"):
        return {"schema": TEST_SCHEMA, "ok": False, "error": card["error"]}

    frac, typed, untyped = _type_completeness(card)
    n_untyped = len(untyped.get("inputs", [])) + len(untyped.get("outputs", []))
    n_declared = sum(len(typed.get(s, [])) + len(untyped.get(s, [])) for s in ("inputs", "outputs"))
    config_schema = card.get("config_schema")
    config_json = card.get("config_json_schema")
    config_projects = (not config_schema) or bool(config_json)

    checks = [
        {"name": "declares_ports", "ok": n_declared > 0,
         "detail": f"{n_declared} declared port(s)"},
        {"name": "all_ports_typed", "ok": n_untyped == 0,
         "detail": f"{n_untyped} untyped port(s)" if n_untyped else "every declared port carries a type"},
        {"name": "config_projects", "ok": config_projects,
         "detail": "config projects to JSON Schema" if config_projects else "config schema failed to project"},
    ]
    issues = []
    if n_declared == 0:
        issues.append("process declares no ports — nothing to wire or validate against")
    for side in ("inputs", "outputs"):
        for port in untyped.get(side, []):
            issues.append(f"{side} port '{port}' has no projectable type")
    if not config_projects:
        issues.append("declared config schema does not project to JSON Schema")

    return {
        "schema": TEST_SCHEMA,
        "id": card.get("id"),
        "name": card.get("name"),
        "ok": all(c["ok"] for c in checks),
        "completeness": frac,
        "checks": checks,
        "issues": issues,
    }
