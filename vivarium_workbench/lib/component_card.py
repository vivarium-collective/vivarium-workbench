"""Component cards — one card data model (``component_card/v1``) per process/step.

A card gathers what a component *is* into a single shape: what it models, its I/O
ports + config schema, an example composite that uses it, its version + git-sha,
and — pulled, never recomputed — its reproduces-today status. It is a thin
aggregator over machinery that already exists; it writes no new introspection,
env, or reproduce code:

    description / ports / config / kind  <- registry.build_registry (env_worker)
    version + git_sha                    <- env_fingerprint.compute_env
    example composite                    <- composite_lookup.composites_data
    reproduces status                    <- a reproduce summary PASSED IN (lib/reproduce)

The reproduces pill is drawn with the reproduce badge's own shields color, so a
card's status matches the badge the reproduce workflow publishes. (A graded-test
block, when a process is used in a study, would reuse
``discovery_engine.reporting.test_vocab`` chips — a follow-up.)
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from vivarium_workbench.lib import registry
from viva_core import composite_lookup, env_fingerprint

CARD_SCHEMA = "component_card/v1"


# --------------------------------------------------------------------------- #
# Aggregation
# --------------------------------------------------------------------------- #
def _norm(s: object) -> str:
    return str(s or "").strip().lower().replace("_", "-")


def _find_process(processes: list[dict], component_id: str) -> dict | None:
    """Match a registry process by name, address, or an alias (case/._- lax)."""
    target = _norm(component_id)
    for rec in processes:
        names = [rec.get("name"), rec.get("address"), *(rec.get("aliases") or [])]
        addr = rec.get("address") or ""
        # also match the bare class name of a 'local:Foo' / 'pkg.mod.Foo' address
        tail = re.split(r"[.:]", str(addr))[-1] if addr else ""
        names.append(tail)
        if any(_norm(n) == target for n in names if n):
            return rec
    return None


def _version_for(rec: dict, sim_packages: dict) -> dict | None:
    """Best-effort {dist, version, git_sha} for the dist a process ships in.

    Matches tokens of the process's source/address/name against the installed
    sim-package dist names from ``compute_env``. ``None`` when nothing matches
    (e.g. a workspace-local process whose package is not a published dist)."""
    cands: set[str] = set()
    for s in (rec.get("source"), rec.get("address"), rec.get("name")):
        for tok in re.split(r"[.:/\\]", str(s or "")):
            if tok:
                cands.add(_norm(tok))
    for dist, info in (sim_packages or {}).items():
        if _norm(dist) in cands:
            out = {"dist": dist}
            out.update(info if isinstance(info, dict) else {"version": info})
            return out
    return None


def _example_composite(ws_root: Path, rec: dict) -> dict | None:
    """The first catalog composite whose ``requires.processes`` names this
    component — the card's runnable example. ``None`` if none use it."""
    name = rec.get("name")
    tail = re.split(r"[.:]", str(rec.get("address") or ""))[-1]
    wanted = {_norm(name), _norm(tail)}
    try:
        comps = (composite_lookup.composites_data(ws_root, scope="all") or {}).get("composites") or []
    except Exception:  # noqa: BLE001
        return None
    for c in comps:
        reqs = ((c.get("requires") or {}).get("processes")) or []
        if any(_norm(p) in wanted for p in reqs):
            return {"id": c.get("id"), "name": c.get("name"), "parameters": c.get("parameters")}
    return None


def _port_json_schema(core, ports):
    """Project a ports map ``{port_name: bigraph_type}`` to ``{port_name:
    json_schema}`` via bigraph-schema's ``to_json_schema``. Best-effort per port — a
    port whose type the base core can't project (e.g. a workspace-custom type) is
    dropped rather than failing the card."""
    if not isinstance(ports, dict):
        return None
    out = {}
    for name, type_schema in ports.items():
        try:
            out[name] = core.to_json_schema(type_schema)
        except Exception:  # noqa: BLE001 — unknown/custom type → skip this port
            continue
    return out


def _config_json_schema(core, config_schema):
    """Project a config schema (a record of typed params) to a JSON Schema object.

    A single-call projection of the whole record throws when any one field carries
    a wildcard type (``any``) — a legitimate declaration (e.g. an opaque fitted-model
    object), not a malformed schema, and the exact analogue of an ``any`` PORT, which
    ``_port_json_schema`` already tolerates. So when the whole-record projection
    fails and the schema is a record, project per-field best-effort: keep the fields
    that project and skip the wildcard ones. A well-formed record thus still projects
    (to an object with the projectable fields as ``properties``), and only a config
    that is neither a record nor projectable as a whole returns ``None``.
    """
    if config_schema is None:
        return None
    try:
        return core.to_json_schema(config_schema)
    except Exception:  # noqa: BLE001
        pass
    if isinstance(config_schema, dict):
        props = {}
        for name, field_schema in config_schema.items():
            try:
                props[name] = core.to_json_schema(field_schema)
            except Exception:  # noqa: BLE001 — wildcard/custom field type → skip it
                continue
        return {"type": "object", "properties": props}
    return None


def build_component_card(
    ws_root: Path, component_id: str, *, reproduce_summary: dict | None = None,
) -> dict[str, Any]:
    """Assemble the ``component_card/v1`` for a process/step id (name or address).

    ``reproduce_summary`` is pulled from a reproduce report by the caller (e.g.
    ``reproduce.reproduce_workspace(...)['badge']`` or a per-study ``ReproResult``)
    and rendered as-is — the card never recomputes reproducibility.
    """
    ws_root = Path(ws_root)
    reg = registry.build_registry(ws_root)
    rec = _find_process(reg.get("processes") or [], component_id)
    if rec is None:
        return {"schema": CARD_SCHEMA, "error": f"component not found: {component_id}"}

    env = env_fingerprint.compute_env(ws_root=ws_root)
    from bigraph_schema import allocate_core

    core = allocate_core()
    inputs, outputs = rec.get("inputs"), rec.get("outputs")
    config_schema = rec.get("config_schema")
    return {
        "schema": CARD_SCHEMA,
        "id": rec.get("address") or rec.get("name"),
        "name": rec.get("name"),
        "kind": rec.get("kind"),
        "models": rec.get("description"),
        "ports": {"inputs": inputs, "outputs": outputs},
        # Ports + config projected to JSON Schema via bigraph-schema's to_json_schema
        # — the type system's OWN description, not a hand re-extraction. A consumer
        # (an MCP client, a form generator) reads these directly.
        "ports_schema": {
            "inputs": _port_json_schema(core, inputs),
            "outputs": _port_json_schema(core, outputs),
        },
        "config_schema": config_schema,
        "config_json_schema": _config_json_schema(core, config_schema),
        "source": rec.get("source"),
        "use_count": rec.get("use_count"),
        "example_composite": _example_composite(ws_root, rec),
        "version": _version_for(rec, env.get("sim_packages") or {}),
        "workspace_commit": env.get("workspace_commit"),
        "env_id": env_fingerprint.env_id(env),
        "reproduces": reproduce_summary,  # pulled, not recomputed
    }


# --------------------------------------------------------------------------- #
# Rendering (reuses the shared verdict vocab for status pills)
# --------------------------------------------------------------------------- #
def _reproduces_pill(reproduces: dict | None) -> str:
    if not isinstance(reproduces, dict):
        return ""
    # A shields badge dict (label/message/color) or a ReproResult-ish dict.
    msg = reproduces.get("message") or reproduces.get("reconcile") or "—"
    color = reproduces.get("color") or (
        "#1a7f37" if reproduces.get("reproduced") else "#b00020"
    )
    return (
        f'<span style="background:{html.escape(str(color))};color:#fff;'
        f'padding:2px 8px;border-radius:10px;font-size:12px">reproduces: '
        f'{html.escape(str(msg))}</span>'
    )


def _ports_rows(ports: dict | None) -> str:
    rows = []
    for side in ("inputs", "outputs"):
        schema = (ports or {}).get(side) or {}
        if isinstance(schema, dict):
            for port, typ in schema.items():
                rows.append(
                    f"<tr><td>{html.escape(side[:-1])}</td>"
                    f"<td><code>{html.escape(str(port))}</code></td>"
                    f"<td>{html.escape(str(typ))}</td></tr>"
                )
    return "".join(rows) or '<tr><td colspan="3"><em>no declared ports</em></td></tr>'


def render_component_card_html(card: dict, *, title: str | None = None) -> str:
    """A self-contained HTML card. Deterministic (no timestamp)."""
    if card.get("error"):
        return f'<div class="component-card error">{html.escape(card["error"])}</div>'
    name = html.escape(str(card.get("name") or card.get("id") or "component"))
    kind = html.escape(str(card.get("kind") or ""))
    models = html.escape(str(card.get("models") or "")) or "<em>no description</em>"
    ver = card.get("version") or {}
    ver_txt = (
        f"{ver.get('dist')} {ver.get('version')}"
        + (f" ({str(ver.get('git_sha'))[:7]})" if ver.get("git_sha") else "")
    ) if ver else ""
    ex = card.get("example_composite") or {}
    ex_txt = html.escape(str(ex.get("id") or ex.get("name") or "")) if ex else ""
    cfg = card.get("config_schema") or {}
    cfg_keys = ", ".join(html.escape(str(k)) for k in cfg) if isinstance(cfg, dict) else ""
    return (
        '<div class="component-card" style="font-family:system-ui;border:1px solid #ddd;'
        'border-radius:10px;max-width:640px;overflow:hidden">'
        '<div style="background:#1b2330;color:#fff;padding:10px 14px;display:flex;'
        'align-items:center;gap:10px;flex-wrap:wrap">'
        f'<strong>{html.escape(title) if title else name}</strong>'
        f'<span style="opacity:.7;font-size:12px">{kind}</span>'
        + (f'<span style="opacity:.7;font-size:12px">{html.escape(ver_txt)}</span>' if ver_txt else "")
        + _reproduces_pill(card.get("reproduces"))
        + "</div>"
        f'<div style="padding:12px 14px"><p style="margin:.2em 0 .8em">{models}</p>'
        '<table style="border-collapse:collapse;width:100%;font-size:13px">'
        "<thead><tr><th align=left>port</th><th align=left>name</th><th align=left>type</th></tr></thead>"
        f"<tbody>{_ports_rows(card.get('ports'))}</tbody></table>"
        + (f'<p style="font-size:13px;margin:.8em 0 0"><strong>config:</strong> {cfg_keys}</p>' if cfg_keys else "")
        + (f'<p style="font-size:13px;margin:.4em 0 0"><strong>example:</strong> <code>{ex_txt}</code></p>' if ex_txt else "")
        + "</div></div>"
    )
