"""Runtime evaluation of a ProcessContract's declarative conditions against a run.

bigraph-schema ships the safe **parser** (``contract_expr.parse`` → a frozen,
whitelisted ``Expr`` tree) and ``names_in``, but its evaluator and the per-tick
``contract_strict`` checker were retired (Layer-B). This module is the workbench's
own bounded **interpreter** over that already-restricted AST (no ``eval``/``exec`` —
the tree only ever contains numeric/bool/str literals, ``inputs.*``/``outputs.*``
paths, ``tol``, a single comparison, arithmetic, and the whitelisted reducers), plus
the post-state reconstruction the retired checker used. It evaluates a process's
declared ``pre`` / ``post`` / ``invariant`` conditions on one ``update()``'s
(inputs, delta) — the "call the interface and validate against its predicates" leg.

``validity`` conditions (config-domain, actor-side ``reconfigure`` trigger) are not
reachable from a single update and are reported as skipped.
"""
from __future__ import annotations

from typing import Any

_CMP = {
    "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
    "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
}
_BIN = {"+": lambda a, b: a + b, "-": lambda a, b: a - b,
        "*": lambda a, b: a * b, "/": lambda a, b: a / b}
_REDUCE = {"sum": sum, "min": min, "max": max, "abs": abs, "all": all, "any": any}


def _eval(node: Any, env: dict, tol: float) -> Any:
    """Interpret one node of the frozen, whitelisted ``Expr`` tree. Raises
    ``KeyError`` for a referenced path the env does not carry."""
    kind = node.kind
    if kind == "lit":
        return node.value
    if kind == "name":
        if node.value == ("tol",):
            return tol
        if node.value not in env:
            raise KeyError(".".join(node.value))
        return env[node.value]
    if kind == "neg":
        return -_eval(node.args[0], env, tol)
    if kind == "bin":
        return _BIN[node.op](_eval(node.args[0], env, tol), _eval(node.args[1], env, tol))
    if kind == "cmp":
        return _CMP[node.op](_eval(node.args[0], env, tol), _eval(node.args[1], env, tol))
    if kind == "call":
        return _REDUCE[node.op](_eval(node.args[0], env, tol))
    raise ValueError(f"unknown Expr node kind {kind!r}")


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def reconstruct_outputs(inputs: dict, delta: dict) -> dict:
    """Post-state value per output port: ``inputs[port] + delta`` for a numeric delta
    (or the delta itself when the port has no input). Non-numeric / sentinel / list
    deltas are omitted — their post checks are skipped, not failed."""
    out: dict = {}
    if not isinstance(delta, dict):
        return out
    inputs = inputs if isinstance(inputs, dict) else {}
    for port, change in delta.items():
        if not _is_number(change):
            continue
        base = inputs.get(port)
        out[port] = (base + change) if _is_number(base) else change
    return out


def evaluate_conditions(contract: Any, inputs: dict, delta: dict) -> list[dict]:
    """Evaluate a ProcessContract's declared conditions against one update's
    ``(inputs, delta)``. ``pre`` is checked on the inputs; ``post`` and ``invariant``
    on the reconstructed post-state (inputs + delta); ``validity`` is skipped (not
    reachable from a single update). Returns one row per condition:
    ``{kind, name, expr, ok, reason}`` where ``ok`` is True/False, or ``None`` when
    the condition could not be evaluated (unknown path, skipped kind)."""
    from bigraph_schema import contract_expr

    try:
        conditions = contract.conditions() or []
    except Exception:  # noqa: BLE001 — a malformed/foreign contract yields nothing
        return []

    inputs = inputs if isinstance(inputs, dict) else {}
    outputs = reconstruct_outputs(inputs, delta if isinstance(delta, dict) else {})
    in_env = {("inputs", p): v for p, v in inputs.items()}
    full_env = dict(in_env)
    full_env.update({("outputs", p): v for p, v in outputs.items()})

    rows: list[dict] = []
    for cond in conditions:
        if not isinstance(cond, dict):
            continue
        kind = cond.get("kind")
        expr = cond.get("expr")
        name = cond.get("name")
        tol = cond.get("tol") or 0.0
        row = {"kind": kind, "name": name, "expr": expr, "ok": None, "reason": None}
        if kind == "validity":
            row["reason"] = "validity is config-domain (actor-side) — not checked on a single update"
            rows.append(row)
            continue
        env = in_env if kind == "pre" else full_env
        try:
            ast = contract_expr.parse(str(expr))
            row["ok"] = bool(_eval(ast, env, float(tol)))
            if row["ok"] is False:
                row["reason"] = f"{kind} condition does not hold"
        except KeyError as e:
            row["reason"] = f"could not evaluate — no value for {e.args[0] if e.args else '?'}"
        except Exception as e:  # noqa: BLE001 — a bad expr never breaks a run
            row["reason"] = f"could not evaluate ({e})"
        rows.append(row)
    return rows
