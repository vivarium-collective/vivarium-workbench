"""Run/inspect seam behind the `vwb run/rerun/runs/status/logs` commands.

Local-first: study/investigation/composite runs reuse the same lib orchestration
the dashboard server uses. `server=<url>` delegates to the existing HTTP
endpoints instead. Pure-ish: no argparse here, returns (dict, int) like the
server handlers so it is unit-testable.
"""
from __future__ import annotations

import json
from pathlib import Path

from vivarium_workbench.lib import composite_runs as cr
from vivarium_workbench.lib import study_runs
from viva_core.workspace_paths import WorkspacePaths


def _post_server(base_url: str, route: str, payload: dict) -> tuple[dict, int]:
    import urllib.request
    import urllib.error
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        base_url.rstrip("/") + route, data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read().decode()), r.status
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()}, e.code
    except urllib.error.URLError as e:
        return {"error": f"could not reach server {base_url}: {e.reason}"}, 502


def run_study(ws_root, study, *, variant=None, steps=None, params=None,
              dry_run=False, detach=False, server=None,
              canonical=None, prefer_baseline=False) -> tuple[dict, int]:
    """Run a study's baseline, a named ``variant``, or its ``canonical_runs`` script.

    ``canonical`` (a canonical-run entry name, or ``True`` for the default entry)
    routes to the study's declared runner script; ``prefer_baseline`` forces the
    generic baseline-composite path even when the study declares a default
    ``canonical_runs`` entry (which ``run_study_baseline`` would otherwise prefer).
    """
    if server and dry_run:
        return (
            {"error": "--dry-run is local-only; drop --server to preview a run"},
            400,
        )
    body = {"study": study}
    if steps is not None:
        body["steps"] = int(steps)
    if params:
        body["overrides"] = dict(params)
    if variant:
        body["variant"] = variant
    if prefer_baseline:
        body["prefer_baseline"] = True
    if isinstance(canonical, str) and canonical:
        body["canonical_run"] = canonical
    if server:
        if canonical is not None and not variant:
            route = "/api/study-run-canonical"
        else:
            route = "/api/study-run-variant" if variant else "/api/study-run-baseline"
        return _post_server(server, route, body)
    if dry_run:
        body["dry_run"] = True
    if variant:
        return study_runs.run_study_variant(ws_root, body)
    # An explicit canonical request runs the script directly (the default-entry
    # auto-route lives in run_study_baseline, so a bare run still goes there).
    if canonical is not None:
        return study_runs.run_study_canonical(ws_root, body)
    return study_runs.run_study_baseline(ws_root, body)


def run_investigation(ws_root, name, *, studies=None, steps=None, server=None) -> tuple[dict, int]:
    body = {"name": name}
    if studies:
        body["studies"] = list(studies)
    if steps is not None:
        body["steps"] = int(steps)
    if server:
        return _post_server(server, "/api/investigation-run", body)
    from vivarium_workbench.lib import investigation_run_views
    return investigation_run_views.investigation_run(ws_root, body)


def run_composite(ws_root, spec_id, *, steps=5, emit_paths=None,
                  params=None, dry_run=False, detach=False, environment=None,
                  reran_from=None) -> tuple[dict, int]:
    from vivarium_workbench.lib import composite_test_run_views
    body = {"id": spec_id, "steps": int(steps),
            "emit_paths": list(emit_paths or [])}
    if params:
        body["overrides"] = dict(params)
    if reran_from:
        # The ORIGINAL run this one derives from (a param-varied rerun). Recorded
        # on the new run so its lineage is explicit and its completion tail can
        # verify_reproduction against the original (plan 2027 §2.4 derived_from /
        # the continuity gate's "linked run").
        body["reran_from"] = str(reran_from)
    if environment:
        # A compose-api run's settings (lib.run_environment); composite_test_run refuses them for any other run.
        body["environment"] = dict(environment)
    if dry_run:
        run_id = cr.generate_run_id(spec_id, params or {})
        return {"dry_run": True, "request": {
            "spec_id": spec_id, "steps": int(steps),
            "emit_paths": list(emit_paths or []),
            "overrides": dict(params or {}),
            **({"environment": dict(environment)} if environment else {}),
            "run_id": run_id}}, 200
    return composite_test_run_views.composite_test_run(ws_root, body)


def run_process(ws_root, address, *, config=None, inputs=None, interval=1.0) -> tuple[dict, int]:
    """Instantiate one registry process/step from the workspace core and run a
    single ``update()``, returning its outputs.

    Delegates to the warm env-worker (the same ``run_process`` path the dashboard
    uses), so class resolution, config/port filling, and Step-vs-Process dispatch
    stay identical to the UI. ``config`` is an optional dict of config overrides
    (empty by default). ``inputs`` seeds the process's input ports (empty by
    default — the worker then fills them from the port schema); ``interval`` is
    the update interval for a Process (ignored for a Step). Returns
    ``(payload, status)`` like the other run seams.

    Non-recording probe (Phase 0 / P0.2): a single-``update()`` diagnostic whose
    outputs are returned inline, with no emitter/store/run_id — intentionally NOT
    recorded as a run in ``runs.db`` (same class as :func:`check_composite` /
    :func:`export_composite`); recording a one-shot process probe would clutter
    the runs DB with non-runs. The seams that DO record a run are
    :func:`run_composite`, the sweep path (``mcp_server.tool_run_ensemble``), and
    the study-run path.
    """
    from vivarium_workbench.lib.env_worker_pool import get_pool, EnvWorkerUnavailable
    params = {"address": address, "config": dict(config or {}),
              "inputs": dict(inputs or {}), "interval": interval}
    try:
        r = get_pool().call(Path(ws_root).resolve(), "run_process", params)
    except EnvWorkerUnavailable as e:
        return {"error": f"environment worker unavailable: {e}"}, 503
    if isinstance(r, dict) and r.get("ok") is False:
        # Surface the worker's structured {stage, error} as a non-zero result.
        return {"error": r.get("error"), "stage": r.get("stage")}, 400
    return (r if isinstance(r, dict) else {"result": r}), 200


def check_composite(ws_root, composite_id, *, overrides=None) -> tuple[dict, int]:
    """Composite-level contract + wiring audit for ``composite_id`` — the per-process
    contract roll-up plus the inter-process wiring check (ports sharing a store must
    resolve to compatible types). Delegates to the warm env-worker (same path the
    dashboard's ``/api/composite-contract-audit`` uses), which builds the composite's
    core + a live ``Composite`` so the wiring carries resolved port-type schemas.
    Returns ``(payload, status)``; the payload degrades to ``{status: "unavailable"}``
    for an unresolvable id, never raises.

    Non-recording probe (Phase 0 / P0.2): a structural audit, not a simulation —
    intentionally NOT recorded in ``runs.db``."""
    from vivarium_workbench.lib.env_worker_pool import get_pool, EnvWorkerUnavailable
    params = {"ref": composite_id, "overrides": dict(overrides or {})}
    try:
        r = get_pool().call(Path(ws_root).resolve(), "composite_contract_audit", params)
    except EnvWorkerUnavailable as e:
        return {"error": f"environment worker unavailable: {e}"}, 503
    return (r if isinstance(r, dict) else {"result": r}), 200


def export_composite(ws_root, composite_id, *, overrides=None) -> tuple[dict, int]:
    """``composite_id`` as the document compose-api runs, built in the warm env-worker; nothing is run.
    Returns ``(payload, status)``: ``{document, addresses}`` on success, ``{error}`` otherwise.

    Non-recording probe (Phase 0 / P0.2): builds the document but runs nothing —
    intentionally NOT recorded in ``runs.db``."""
    from vivarium_workbench.lib.env_worker_pool import get_pool, EnvWorkerUnavailable
    params = {"ref": composite_id, "overrides": dict(overrides or {})}
    try:
        r = get_pool().call(Path(ws_root).resolve(), "composite_export", params)
    except EnvWorkerUnavailable as e:
        return {"error": f"environment worker unavailable: {e}"}, 503
    if "document" not in r:
        return {"error": r.get("__error__", r)}, 422
    return r, 200


def find_run(ws_root, run_id) -> tuple[str | None, dict | None]:
    wp = WorkspacePaths.load(ws_root)
    candidates = [str(wp.pbg / "composite-runs.db")]
    for sd in wp.iter_study_dirs():
        candidates.append(str(sd / "runs.db"))
    for db_file in candidates:
        if not Path(db_file).is_file():
            continue
        conn = cr.connect(db_file)
        try:
            row = cr.query_run_meta(conn, run_id=run_id)
        finally:
            conn.close()
        if row:
            return db_file, row
    return None, None


def list_study_runs(ws_root, study) -> list[dict]:
    wp = WorkspacePaths.load(ws_root)
    db_file = wp.study_dir(study, must_exist=True) / "runs.db"
    if not db_file.is_file():
        return []
    conn = cr.connect(str(db_file))
    try:
        return cr.query_all_runs(conn)
    finally:
        conn.close()


def rerun(ws_root, run_id, *, steps=None, params=None, detach=False) -> tuple[dict, int]:
    """Replay a previously recorded run as a composite run.

    Looks up ``run_id`` across all known DBs (study runs.db files and the
    workspace-level composite-runs.db), then calls ``run_composite`` with the
    recorded ``spec_id``, ``params``, and ``n_steps`` (overridden by ``steps``
    if supplied). ``params`` is merged OVER the recorded overrides, so a caller
    can rerun the same model with one parameter changed.

    Note: runs that originally executed through the study path (baseline /
    variant) are replayed as composite runs — they are not re-resolved through
    the study path and do not restore study-specific emit paths or runtime
    config.  The recorded ``spec_id`` + params + step count are faithfully
    reproduced; only the landing DB changes (composite-runs.db, not the
    study's runs.db).
    """
    db_file, row = find_run(ws_root, run_id)
    if row is None:
        return {"error": f"run not found: {run_id}"}, 404
    # query_run_meta already deserializes params_json -> params (dict)
    overrides = {**(row.get("params") or {}), **(params or {})}
    n_steps = int(steps) if steps is not None else int(row.get("n_steps") or 5)
    return run_composite(ws_root, row["spec_id"], steps=n_steps,
                         params=overrides, emit_paths=[], detach=detach,
                         reran_from=run_id)


def read_run_log(ws_root, run_id) -> str | None:
    _db, row = find_run(ws_root, run_id)
    if not row or not row.get("log_path"):
        return None
    p = Path(ws_root) / row["log_path"]
    return p.read_text(encoding="utf-8") if p.is_file() else None
