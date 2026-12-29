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
RUN_SCHEMA = "run_process/v1"
VALIDATE_SCHEMA = "validate_config/v1"

# JSON Schema "type" -> the Python types a conforming value may have.
_JSON_TYPES: dict[str, tuple] = {
    "number": (int, float),
    "integer": (int,),
    "string": (str,),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list, tuple),
    "null": (type(None),),
}


def _value_conforms(value: Any, json_schema: Any) -> "bool | None":
    """Does ``value``'s JSON type match ``json_schema['type']``? ``None`` when the
    schema declares no checkable ``type`` (unknown — not a failure). ``bool`` is a
    subclass of ``int`` in Python, so guard ``number``/``integer`` against it."""
    if not isinstance(json_schema, dict):
        return None
    t = json_schema.get("type")
    if not isinstance(t, str) or t not in _JSON_TYPES:
        return None
    allowed = _JSON_TYPES[t]
    if t in ("number", "integer") and isinstance(value, bool):
        return False
    return isinstance(value, allowed)


def _conformance(values: "dict | None", port_schema: "dict | None") -> tuple[list[dict], list[str]]:
    """Check each ``{port: value}`` against ``{port: json_schema}`` from the face.
    Returns ``(rows, issues)`` — one row per present port (``conforms`` true/false/
    None=unknown-type) and a flat list of the ports that failed."""
    rows: list[dict] = []
    issues: list[str] = []
    values = values if isinstance(values, dict) else {}
    schema = port_schema if isinstance(port_schema, dict) else {}
    for port, value in values.items():
        ok = _value_conforms(value, schema.get(port))
        rows.append({"port": port, "conforms": ok,
                     "declared": port in schema})
        if ok is False:
            issues.append(f"port '{port}' value does not match its declared type "
                          f"{(schema.get(port) or {}).get('type')!r}")
    return rows, issues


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


def _resolve_contract_obj(ws_root: Path, card: dict):
    """Best-effort: the structured ``ProcessContract`` object a process declares, or
    ``None`` (no contract, or the class is not importable in this process). Used to
    read declared conditions for runtime predicate conformance."""
    try:
        from vivarium_workbench.lib import process_docs

        address = card.get("id") or card.get("name") or ""
        cls = process_docs._resolve_class(
            address if str(address).startswith("local:") else f"local:{address}"
        )
        if cls is None:
            return None
        contract = getattr(cls, "contract", None)
        return contract if (contract is not None and not isinstance(contract, dict)) else None
    except Exception:  # noqa: BLE001
        return None


def _resolve_process_class(process: str):
    """Resolve a process name/address to its class, or ``None`` if not importable
    here (the registry may have been built in the env-worker subprocess)."""
    from vivarium_workbench.lib import process_docs

    addr = process if str(process).startswith("local:") else f"local:{process}"
    return process_docs._resolve_class(addr)


def _design_contract(ws_root: Path, card: dict) -> dict | None:
    """The process's design-by-contract (``config_requires`` / ``config_ensures`` /
    ``ensures`` with per-ensures ``trust``), if the class defines ``process_contract()``.
    Generic opt-in: any process declaring that classmethod surfaces it. ``None`` when
    absent or the class is not importable here."""
    try:
        cls = _resolve_process_class(card.get("id") or card.get("name") or "")
        pc = getattr(cls, "process_contract", None)
        if callable(pc):
            dc = pc()
            return dc if isinstance(dc, dict) else None
    except Exception:  # noqa: BLE001
        return None
    return None


def tool_validate_config(ws_root: Path, process: str, config: "dict | None" = None) -> dict[str, Any]:
    """Pre-runtime config check over MCP: run the process's own ``validate_config``
    against a candidate ``config`` BEFORE a run is submitted — the same fail-loud
    guarantee local build gives. Returns ``{ok, findings}`` (``ok`` False on any
    violation); ``ok: None`` + ``notice`` when the process declares no config
    contract or can't be resolved here (never a false pass). ``process`` is a name
    or address (as ``list_simulators`` gives)."""
    config = config or {}
    try:
        cls = _resolve_process_class(process)
    except Exception:  # noqa: BLE001
        cls = None
    if cls is None:
        return {"schema": VALIDATE_SCHEMA, "process": process, "ok": None,
                "notice": f"could not resolve {process!r} to a class in this process"}
    vc = getattr(cls, "validate_config", None)
    if not callable(vc):
        return {"schema": VALIDATE_SCHEMA, "process": process, "ok": None,
                "notice": f"{process} declares no validate_config (no pre-runtime config contract)"}
    try:
        ok, findings = vc(config)
    except Exception as err:  # noqa: BLE001
        return {"schema": VALIDATE_SCHEMA, "process": process, "ok": False,
                "findings": [{"name": "validate_config_error", "message": str(err)}]}
    return {"schema": VALIDATE_SCHEMA, "process": process,
            "ok": bool(ok), "findings": list(findings or [])}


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
    design = _design_contract(Path(ws_root), card)
    if design:
        contract["design"] = design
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

    # The one RELIABLE hard gate is `config_projects`: a declared config schema that
    # won't project to JSON Schema is an unambiguous malformed-schema bug. The other
    # two are NON-gating observations:
    #  - `all_ports_typed`: an untyped port is usually a deliberate wildcard (`any`,
    #    e.g. an emitter's `results` port), and a malformed port-type also projects to
    #    `{}` — indistinguishable at this layer, so it can't be a reliable red. It
    #    feeds `completeness` instead; require fully-typed ports via `min_completeness`.
    #  - `declares_ports`: a port-less entry is often a base type (`edge`) or a step
    #    that declares ports dynamically from config (`MathExpressionStep`), not a bug.
    # So requiring typed/ported processes is opt-in via the CI gate's `--min-completeness`.
    checks = [
        {"name": "config_projects", "gating": True, "ok": config_projects,
         "detail": "config projects to JSON Schema" if config_projects else "config schema failed to project"},
        {"name": "declares_ports", "gating": False, "ok": n_declared > 0,
         "detail": f"{n_declared} declared port(s)"},
        {"name": "all_ports_typed", "gating": False, "ok": n_untyped == 0,
         "detail": f"{n_untyped} untyped (wildcard) port(s)" if n_untyped else "every declared port carries a type"},
    ]
    issues = []
    if not config_projects:
        issues.append("declared config schema does not project to JSON Schema")

    return {
        "schema": TEST_SCHEMA,
        "id": card.get("id"),
        "name": card.get("name"),
        "ok": all(c["ok"] for c in checks if c["gating"]),
        "completeness": frac,
        "untyped_port_count": n_untyped,
        "checks": checks,
        "issues": issues,
    }


CONTRACT_REPORT_SCHEMA = "contract_report/v1"
CHECK_WIRING_SCHEMA = "check_wiring/v1"
CHECK_COMPOSITE_SCHEMA = "check_composite/v1"


def tool_check_composite(ws_root: Path, composite: str, overrides: "dict | None" = None) -> dict[str, Any]:
    """Type-check a whole **composite**'s wiring before you run it — the per-process
    contract roll-up plus the inter-process wiring audit (ports that share a store
    must resolve to compatible types). Builds the composite's core + a live
    ``Composite`` in the isolated env-worker (so the wiring carries resolved
    port-type schemas), then audits it. Returns ``{ok, status, wiring, issues}`` —
    ``ok`` is false when the composite won't build or a wiring finding is raised, so
    an agent can catch a bad edge at design time instead of after a long run. The
    result also carries a ``coupling`` block — the per-store **coupling** surface
    (resolved guarantees + shift obligations) from process-bigraph's wire-check
    kernel; shift obligations are advisory and do not themselves set ``ok``.
    ``composite`` is a composite id (full dotted id or short name) +
    optional parameter ``overrides``."""
    from vivarium_workbench.lib import cli_runs

    # Resolve a short name (``lotka-volterra``) to its full dotted spec id — the
    # audit needs the resolvable id. Lazy import avoids a module-level cycle
    # (mcp_server imports this module).
    from vivarium_workbench.lib import mcp_server

    resolved, err = mcp_server._resolve_composite_id(Path(ws_root), composite)
    if err is not None:
        return {"schema": CHECK_COMPOSITE_SCHEMA, "ok": False, "error": err.get("error", err)}

    body, code = cli_runs.check_composite(Path(ws_root), resolved, overrides=overrides)
    if code != 200 or not isinstance(body, dict):
        return {"schema": CHECK_COMPOSITE_SCHEMA, "ok": False,
                "id": resolved, "error": (body or {}).get("error", body) if isinstance(body, dict) else body}

    status = body.get("status")
    if status == "unavailable":
        return {"schema": CHECK_COMPOSITE_SCHEMA, "ok": False, "id": resolved,
                "status": status, "error": body.get("notice") or "composite audit unavailable"}

    wiring = body.get("wiring") if isinstance(body.get("wiring"), dict) else {}
    findings = wiring.get("findings") if isinstance(wiring.get("findings"), list) else []
    ok = status in ("pass", "ok") and wiring.get("status") in ("pass", "ok", None)
    issues = []
    for f in findings:
        if isinstance(f, dict):
            issues.append(f.get("detail") or f.get("message") or f.get("reason") or str(f))
        else:
            issues.append(str(f))
    return {
        "schema": CHECK_COMPOSITE_SCHEMA,
        "id": resolved,
        "ok": bool(ok),
        "status": status,
        "n_processes": body.get("n_processes"),
        "wiring": wiring,
        "coupling": body.get("coupling") if isinstance(body.get("coupling"), dict) else None,
        "issues": issues,
    }


def tool_check_wiring(ws_root: Path, process: str, provided: "dict | None" = None) -> dict[str, Any]:
    """Validate a proposed **wiring** of one Process/Step against its typed face —
    the composition law (``bigraph_schema.assembly.face_conforms``), the kept
    predicate/subtyping machinery. ``provided`` describes the types available at each
    of the process's ports in the target composite:
    ``{"inputs": {port: type}, "outputs": {port: type}}``. Each required port must be
    provided at a type the core **resolves** against the port's declared type — the
    rule ``face_conforms`` enforces (``core.resolve(required, provided)``): over-
    providing is fine; under-providing or a non-resolving type is not. Returns a
    per-port report plus an overall ``ok`` — so an agent can check "can I wire process
    X here?" before committing it to a composite. ``process`` is a name or address."""
    from bigraph_schema import allocate_core

    from vivarium_workbench.lib import component_card as _cc

    card = _cc.build_component_card(Path(ws_root), process)
    if card.get("error"):
        return {"schema": CHECK_WIRING_SCHEMA, "ok": False, "error": card["error"]}

    face = card.get("ports") or {}
    provided = provided if isinstance(provided, dict) else {}
    core = allocate_core()

    rows: list[dict] = []
    for direction in ("inputs", "outputs"):
        required = face.get(direction) if isinstance(face.get(direction), dict) else {}
        prov = provided.get(direction) if isinstance(provided.get(direction), dict) else {}
        for port, port_type in required.items():
            if port not in prov:
                rows.append({"port": port, "direction": direction,
                             "required_type": port_type, "provided_type": None,
                             "conforms": False, "reason": "not provided by the wiring"})
                continue
            # The composition-law check, per port: the provided type must resolve
            # against the declared port type (exactly what face_conforms does
            # internally). Degrade to a reason, never raise from a tool.
            try:
                core.resolve(port_type, prov[port])
                ok_p, reason_p = True, None
            except Exception as e:  # noqa: BLE001
                ok_p, reason_p = False, f"{prov[port]!r} does not resolve against {port_type!r}: {e}"
            rows.append({"port": port, "direction": direction,
                         "required_type": port_type, "provided_type": prov[port],
                         "conforms": ok_p, "reason": reason_p})

    return {
        "schema": CHECK_WIRING_SCHEMA,
        "id": card.get("id"),
        "name": card.get("name"),
        "ok": all(r["conforms"] for r in rows),
        "ports": rows,
    }


def _workspace_processes(ws_root: Path) -> list[dict]:
    """Every process/step class registered in the workspace (installed packages +
    the workspace's own). ``[]`` on any build failure — never raises."""
    try:
        from vivarium_workbench.lib.registry import build_registry

        reg = build_registry(Path(ws_root))
    except Exception:  # noqa: BLE001
        return []
    procs = reg.get("processes") if isinstance(reg, dict) else None
    return [p for p in (procs or []) if isinstance(p, dict)]


def contract_report(ws_root: Path, *, min_completeness: float = 0.0) -> dict[str, Any]:
    """Run the contract test (:func:`tool_test_process`) across **every** process in
    the workspace — the CI gate. A process passes when its interface is
    type-conformant (``test_process.ok``) and its ``type_completeness`` is at least
    ``min_completeness``. Returns ``{ok, n_total, n_failing, processes[...]}``;
    ``ok`` is true when nothing fails. A CLI (`vwb test-contracts`) exits non-zero
    on ``not ok`` so a workspace's CI fails when a process breaks its contract."""
    rows: list[dict] = []
    for rec in _workspace_processes(Path(ws_root)):
        ident = rec.get("address") or rec.get("name")
        if not ident:
            continue
        res = tool_test_process(Path(ws_root), str(ident))
        completeness = float(res.get("completeness") or 0.0)
        passed = bool(res.get("ok")) and completeness >= float(min_completeness)
        rows.append({
            "name": rec.get("name"),
            "id": ident,
            "ok": passed,
            "completeness": res.get("completeness"),
            "issues": res.get("issues", []),
        })
    n_fail = sum(1 for r in rows if not r["ok"])
    return {
        "schema": CONTRACT_REPORT_SCHEMA,
        "ok": n_fail == 0,
        "min_completeness": float(min_completeness),
        "n_total": len(rows),
        "n_failing": n_fail,
        "processes": rows,
    }


def tool_contract_report(ws_root: Path, min_completeness: float = 0.0) -> dict[str, Any]:
    """The workspace-wide contract test: run ``test_process`` over every registered
    process/step and roll the results up to one pass/fail. ``min_completeness`` is an
    optional floor on each process's typed-port fraction (default 0.0 — pass on
    type-conformance alone). This is the same check a workspace's CI gate runs."""
    return contract_report(Path(ws_root), min_completeness=min_completeness)


def tool_run_process(
    ws_root: Path,
    process: str,
    *,
    config: "dict | None" = None,
    inputs: "dict | None" = None,
    interval: float = 1.0,
) -> dict[str, Any]:
    """**Call** one Process/Step once and validate its I/O against the typed face.

    Instantiates the class from the workspace core, seeds its input ports from
    ``inputs`` (the worker fills the rest from the port schema), and runs a single
    ``update()`` — ``update(state)`` for a Step, ``update(state, interval)`` for a
    Process. Returns the emitted ``outputs`` plus a **type-conformance** check of
    the seeded inputs and produced outputs against the process's declared face.
    Execution runs in the isolated env-worker (same path as the dashboard), so a
    bad config, un-fillable ports, or a runtime error degrade to
    ``{ok: False, stage, error}`` rather than raising. ``process`` is a name or
    address (as ``list_simulators`` gives)."""
    from vivarium_workbench.lib import cli_runs, component_card as _cc

    card = _cc.build_component_card(Path(ws_root), process)
    if card.get("error"):
        return {"schema": RUN_SCHEMA, "ok": False, "error": card["error"]}

    body, code = cli_runs.run_process(
        Path(ws_root), card.get("id") or process,
        config=config, inputs=inputs, interval=interval,
    )
    if code != 200 or not (isinstance(body, dict) and body.get("ok")):
        return {
            "schema": RUN_SCHEMA, "ok": False,
            "id": card.get("id"), "name": card.get("name"),
            "error": (body or {}).get("error", body) if isinstance(body, dict) else body,
            "stage": (body or {}).get("stage") if isinstance(body, dict) else None,
        }

    outputs = body.get("outputs")
    ports_schema = card.get("ports_schema") or {}
    in_rows, in_issues = _conformance(inputs, ports_schema.get("inputs"))
    out_rows, out_issues = _conformance(outputs, ports_schema.get("outputs"))
    issues = in_issues + out_issues

    # Predicate conformance: evaluate the process's declared pre/post/invariant
    # conditions on this update (inputs + the output delta). Best-effort — a process
    # with no declared conditions, or a class we can't import here, yields [].
    conditions: list[dict] = []
    contract_obj = _resolve_contract_obj(Path(ws_root), card)
    if contract_obj is not None:
        from vivarium_workbench.lib import condition_eval

        conditions = condition_eval.evaluate_conditions(contract_obj, inputs or {}, outputs or {})
        issues += [f"{r['kind']} condition {r['name']!r} failed ({r['expr']})"
                   for r in conditions if r["ok"] is False]

    return {
        "schema": RUN_SCHEMA,
        "id": card.get("id"),
        "name": card.get("name"),
        "kind": body.get("kind"),
        "ok": not issues,
        "outputs": outputs,
        "conformance": {"inputs": in_rows, "outputs": out_rows},
        "conditions": conditions,
        "issues": issues,
    }
