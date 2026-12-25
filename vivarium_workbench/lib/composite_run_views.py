"""HTTP-free builders for the composite-run read routes.

These are the library seam behind five dashboard GET routes:

  * ``GET /api/composite-runs?spec_id=X``            → :func:`build_composite_runs`
  * ``GET /api/composite-run/{run_id}``              → :func:`build_composite_run`
  * ``GET /api/composite-run/{run_id}/state?step=N`` → :func:`build_composite_run_state`
  * ``GET /api/composite-run/{run_id}/status``       → :func:`build_composite_run_status`
  * ``GET /api/composite-run/{run_id}/download``     → :func:`build_composite_run_zip`

All read from the workspace's ``.pbg/composite-runs.db`` via ``lib.composite_runs``.
Pure ``ws_root``-parameterised functions: NO ``import server`` (docstring reference only).

The FastAPI app (``api/app.py``) imports these builders directly; ``server.py``
no longer has the ``_get_composite_run*`` handlers.
"""
from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path

from vivarium_workbench.lib import composite_runs as cr
from vivarium_workbench.lib.backends.ids import REMOTE_RUN_PREFIX
from vivarium_workbench.lib.remote_run import STOPPED_LOG_MARK
from viva_core.workspace_paths import WorkspacePaths

_TERMINAL_STATUSES = {"completed", "failed", "orphaned", "cancelled"}


def _db_file(ws_root: Path) -> Path:
    """Resolve the composite-runs database path for a workspace."""
    return WorkspacePaths.load(ws_root).pbg / "composite-runs.db"


def build_composite_runs(
    ws_root: Path, spec_id: str | None
) -> tuple[dict, int]:
    """Worker for ``GET /api/composite-runs?spec_id=X``.

    Returns ``(payload_dict, http_status)``:

    * HTTP 400 ``{"runs": [], "error": "missing spec_id"}`` — when ``spec_id``
      is absent or empty (mirrors ``_get_composite_runs`` line 8092).
    * HTTP 200 ``{"runs": []}`` — when the ``.pbg/composite-runs.db`` file is
      absent (first-launch, no runs yet).
    * HTTP 200 ``{"runs": [...]}`` — run list for the given spec, newest first.
    """
    if not spec_id:
        return {"runs": [], "error": "missing spec_id"}, 400
    db = _db_file(ws_root)
    if not db.is_file():
        return {"runs": []}, 200
    conn = cr.connect(db)
    try:
        runs = cr.query_runs(conn, spec_id=spec_id)
    finally:
        conn.close()
    return {"runs": runs}, 200


def build_composite_run(ws_root: Path, run_id: str) -> tuple[dict, int]:
    """Worker for ``GET /api/composite-run/{run_id}``.

    Returns ``(payload_dict, http_status)``:

    * HTTP 404 ``{"error": "no run database"}`` — db absent.
    * HTTP 404 ``{"error": "run not found"}`` — trajectory is empty (no history
      rows for ``run_id``).
    * HTTP 200 ``{"run_id": ..., "trajectory": [...]}`` — success.
    """
    # A remote composite run (``REMOTE_RUN_PREFIX`` + its id on its backend) has
    # no local trajectory — its data lives on its backend and surfaces in the
    # Runs tab. Return an empty trajectory so the loom degrades gracefully (no
    # inline graph) instead of throwing on a 404.
    if run_id.startswith(REMOTE_RUN_PREFIX):
        return {"run_id": run_id, "trajectory": [], "remote": True}, 200
    from vivarium_workbench.lib.cli_runs import find_run

    db, _meta = find_run(ws_root, run_id)
    db = Path(db) if db else _db_file(ws_root)
    if not db.is_file():
        return {"error": "no run database"}, 404
    conn = cr.connect(db)
    try:
        trajectory = cr.query_run(conn, run_id=run_id)
    finally:
        conn.close()
    if not trajectory:
        return {"error": "run not found"}, 404
    return {"run_id": run_id, "trajectory": trajectory}, 200


def build_composite_run_state(
    ws_root: Path, run_id: str, step: int
) -> tuple[dict, int]:
    """Worker for ``GET /api/composite-run/{run_id}/state?step=N``.

    The **caller** is responsible for parsing ``step`` from the query string
    and returning HTTP 400 on ``ValueError`` — this function only handles the
    database lookup (``step`` is already an ``int`` here).

    Returns ``(payload_dict, http_status)``:

    * HTTP 404 ``{"error": "no run database"}`` — db absent.
    * HTTP 404 ``{"error": "state not found for run+step"}`` — step not in history.
    * HTTP 200 ``{"run_id": ..., "step": ..., "state": {...}}`` — success.
    """
    from vivarium_workbench.lib.cli_runs import find_run

    db, _meta = find_run(ws_root, run_id)
    db = Path(db) if db else _db_file(ws_root)
    if not db.is_file():
        return {"error": "no run database"}, 404
    conn = cr.connect(db)
    try:
        state = cr.query_run_state(conn, run_id=run_id, step=step)
    finally:
        conn.close()
    if state is None:
        return {"error": "state not found for run+step"}, 404
    return {"run_id": run_id, "step": step, "state": state}, 200


def _salient_error_excerpt(text: str) -> str:
    """The meaningful tail of a failed run's log, leading with the real error.

    Issue #1573: a failed composite build prints an early ``UserWarning`` (e.g.
    from ``composite_generator.py``) long before the actual failure, so the naive
    last-2000-chars slice leads with that warning whenever the whole log fits in
    the window — and the UI shows a *warning* as the failure reason. Anchor the
    excerpt at the real error instead: the ``composite build failed`` line the
    runner prints on a build failure, else the final traceback, else the last
    non-empty line. Still capped at 2000 chars; the full log stays at ``log_path``.
    """
    lines = text.splitlines()
    nonempty = [i for i, ln in enumerate(lines) if ln.strip()]
    if not nonempty:
        return text[-2000:]
    start: int | None = None
    for i in reversed(nonempty):
        if "composite build failed" in lines[i].lower():
            start = i
            break
    if start is None:
        for i in reversed(nonempty):
            if lines[i].lstrip().startswith("Traceback (most recent call last)"):
                start = i
                break
    if start is None:
        start = nonempty[-1]
    return "\n".join(lines[start:])[-2000:]


def build_composite_run_status(ws_root: Path, run_id: str) -> tuple[dict, int]:
    """Worker for ``GET /api/composite-run/{run_id}/status``.

    Returns ``(payload_dict, http_status)``:

    * HTTP 404 ``{"error": "no run database"}`` — db absent.
    * HTTP 404 ``{"error": "run not found"}`` — ``run_id`` not in ``runs_meta``.
    * HTTP 200 ``{run_id, status, progress_step, n_steps, heartbeat_at,
      [log_path, error] | [viz_html]}`` — success.

    Terminal-state enrichment (mirrors ``_get_composite_run_status`` lines
    8198–8212):

    * ``failed`` / ``orphaned``: if ``log_path`` is in meta, adds ``log_path``
      to the response and (when the file exists) reads the log's salient tail
      as the ``error`` excerpt.
    * ``cancelled``: the same, when the excerpt is a stopped remote run's line
      (``STOPPED_LOG_MARK``), which says where its landed results are. A run
      stopped locally ends with a faulthandler dump, which is not shown.
    * ``downloadable``: ``completed`` or ``cancelled`` (``/download`` serves a
      cancelled run's directory, e.g. a stopped remote run's landed results).
    * ``completed``: reads ``viz_html`` from
      ``.pbg/runs/<run_id>/viz.json`` when the file exists; skipped on
      ``JSONDecodeError``.
    """
    ws_root = Path(ws_root)
    # A remote composite run (``REMOTE_RUN_PREFIX`` + its id on its backend) has no local run row; its state lives on
    # its backend. The loom (and viva-superpowers' skills, which read ``status``) poll this endpoint with the synthetic
    # run id; map it to the backend's run status so the run bar shows running -> completed. The run itself surfaces
    # in the Runs tab through the backend's listing facet.
    if run_id.startswith(REMOTE_RUN_PREFIX):
        from vivarium_workbench.lib import remote_run_views as _rrv
        from vivarium_workbench.lib.backends.config import deployment_name as remote_deployment_name

        # Opaque run ids: the suffix is the run's id on its backend, whatever its form, passed on as a string;
        # remote_run_status routes it by its record. An integer spelling is normalised as every route's query
        # parameter is (``opaque_run_id``: "+12", "0012" -> "12"). Every spelling of zero ("0", "00", "+0", "-0", which
        # the old ``int()`` read as 0) becomes "" (no id), which the status view answers with the old "required" 400.
        suffix = run_id[len(REMOTE_RUN_PREFIX):].strip()
        if not suffix:  # no id at all (as before); a zero still goes on to the old "required" answer
            return {"error": "run not found"}, 404
        rid = _rrv.opaque_run_id(suffix)
        if rid[:1] == "-" and rid[1:].isascii() and rid[1:].isdigit() and not rid[1:].strip("0"):
            rid = ""  # "-0": opaque_run_id keeps a minus sign (no id has one), but int() read it as 0
        # This process dispatched it, to its own deployment (step 1c-2: an older row of another deployment with
        # the same integer id must not be taken for it).
        st, code = _rrv.remote_run_status({"simulation_id": rid, "deployment": remote_deployment_name()},
                                          ws_root=ws_root)
        if code != 200:
            return st, code
        phase = str(st.get("phase") or "")
        mapped = {"done": "completed", "failed": "failed"}.get(phase, "running")
        return {
            "run_id": run_id,
            "status": mapped,
            "progress_step": None,
            "n_steps": None,
            "heartbeat_at": None,
            "remote": True,
            # The run's id on its backend, as its backend answers it (SMS's status body: the integer), else the suffix.
            "simulation_id": st.get("simulation_id", rid),
            "raw_status": st.get("raw_status"),
        }, 200
    from vivarium_workbench.lib.cli_runs import find_run

    db, _meta = find_run(ws_root, run_id)
    db = Path(db) if db else _db_file(ws_root)
    if not db.is_file():
        return {"error": "no run database"}, 404
    conn = cr.connect(db)
    try:
        meta = cr.query_run_meta(conn, run_id=run_id)
    finally:
        conn.close()
    if meta is None:
        return {"error": "run not found"}, 404

    resp: dict = {
        "run_id": run_id,
        "status": meta["status"],
        "progress_step": meta.get("progress_step") or 0,
        "n_steps": meta.get("n_steps"),
        "heartbeat_at": meta.get("heartbeat_at"),
        # Sub-status while status=='running' (simulate / rendering visualizations
        # / analysis flush) so the UI can announce the current stage.
        "phase": meta.get("phase") if meta["status"] == "running" else None,
    }
    # A deployment (cloud / compose-api) run writes the SAME runs_meta rows as a
    # local run — it dispatches through the detached runner with
    # target="deployment" (``run_runner._execute_remote``), which never advances
    # ``progress_step`` (the compute is on the backend). So a card run lands in
    # THIS DB-meta branch, not the ``REMOTE_RUN_PREFIX`` branch above, and
    # without a signal the loom reads it as a local run and shows a per-step
    # progress bar frozen at "step 0/N" (issue #1817). The run's manifest records
    # where it ran (``ran_on``, stamped by ``composite_test_run_views`` for a
    # deployment target); when present, mark the status ``remote`` so the run bar
    # announces a cloud phase ("Running on cloud…") like the other backend's runs,
    # instead of a frozen per-step counter.
    manifest_json = meta.get("manifest_json")
    if manifest_json:
        try:
            ran_on = (json.loads(manifest_json) or {}).get("ran_on")
        except (json.JSONDecodeError, TypeError):
            ran_on = None
        if ran_on:
            resp["remote"] = True
            resp["ran_on"] = ran_on
    resp["downloadable"] = meta["status"] in ("completed", "cancelled")
    if meta["status"] in ("failed", "orphaned", "cancelled"):
        log_rel = meta.get("log_path")
        if log_rel:
            resp["log_path"] = log_rel
            log_full = ws_root / log_rel
            if log_full.is_file():
                excerpt = _salient_error_excerpt(log_full.read_text(encoding="utf-8"))
                if meta["status"] != "cancelled" or excerpt.lstrip().startswith(STOPPED_LOG_MARK):
                    resp["error"] = excerpt
    elif meta["status"] == "completed":
        wp = WorkspacePaths.load(ws_root)
        run_dir = wp.pbg / "runs" / run_id
        viz_file = run_dir / "viz.json"
        if viz_file.is_file():
            try:
                resp["viz_html"] = json.loads(viz_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        analyses_file = run_dir / "analyses.json"
        has_analyses = False
        if analyses_file.is_file():
            content = analyses_file.read_text(encoding="utf-8").strip()
            has_analyses = content not in ("", "[]")
        resp["has_analyses"] = has_analyses
        resp["has_report"] = (run_dir / "report.html").is_file()
    return resp, 200


def _run_is_terminal(ws_root, run_id: str) -> bool:
    """Return True iff the run's status is terminal (completed/failed/orphaned/cancelled).

    Reuses the same ``connect`` + ``query_run_meta`` path as
    :func:`build_composite_run_status` — no parallel DB read.
    Returns False when the DB is absent or ``run_id`` is unknown.
    """
    db = _db_file(Path(ws_root))
    if not db.is_file():
        return False
    conn = cr.connect(db)
    try:
        meta = cr.query_run_meta(conn, run_id=run_id)
    finally:
        conn.close()
    if meta is None:
        return False
    return meta["status"] in _TERMINAL_STATUSES


def build_composite_run_zip(ws_root, run_id: str) -> tuple[bytes, str, int]:
    """Zip the run directory for ``GET /api/composite-run/{run_id}/download``.

    Mirrors ``lib.analysis_outputs.build_analysis_outputs_zip`` using
    ``io.BytesIO`` + ``zipfile.ZIP_DEFLATED``.

    Returns ``(zip_bytes, filename, http_status)``:

    * HTTP 404 — run directory is absent (run never wrote results).
    * HTTP 409 — run exists but is not in a terminal state; download not yet safe.
    * HTTP 200 — success; ``zip_bytes`` is a valid ZIP archive of every file in
      the run directory except ``request.json`` (implementation detail).
    """
    run_dir = WorkspacePaths.load(ws_root).pbg / "runs" / run_id
    fname = f"run_{run_id}.zip"
    if not run_dir.is_dir():
        return b"", fname, 404
    if not _run_is_terminal(ws_root, run_id):
        return b"", fname, 409
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for src in sorted(run_dir.rglob("*")):
            if src.is_file() and src.name != "request.json":
                zf.write(src, str(src.relative_to(run_dir)))
    return buf.getvalue(), fname, 200


# Per-run retrievable artifacts (Runs-tab "Visualizations / Analyses / Report
# cards / Results" buttons). Each run dir under .pbg/runs/<run_id>/ writes these
# on completion; this serves them by name — including for the ad-hoc
# composite-test-runs (ecoli_colony, ecoli_baseline), which have no study.
#
#   name    → source file            served as
#   ------    -------------------      ----------------------------------------
#   viz     → viz.json               a rendered HTML page (GIF + plots inline)
#   report  → report.html            HTML (view)
#   analyses→ analyses.json          JSON (download)
#   verdict → verdict.json           JSON (view/download)
_RUN_ARTIFACTS = {
    "viz":         ("viz.json",         "text/html"),
    "report":      ("report.html",      "text/html"),
    "analyses":    ("analyses.json",    "application/json"),
    "verdict":     ("verdict.json",     "application/json"),
    # The emitted per-store observables at the run's final step — i.e. the
    # composite's actual LOADED state once the processes have run (lattice
    # dims/fields, cell positions/types, immune agents, …), which the declared
    # document / composite-resolve shows empty at rest. Used by the Model tab's
    # "Load initial state" action to populate the JSON viewer with real values.
    "observables": ("observables.json", "application/json"),
}


def _zarr_fallback_viz(ws_root, run_id: str, name: str, *, row: "dict | None" = None) -> "str | None":
    """Best-effort zarr-native render for a run with no local viz.json/report.html.

    Returns the rendered HTML, or ``None`` when the run isn't found, its store
    doesn't resolve at all, or it resolves to something other than zarr
    (parquet/sqlite runs already have viz.json written by a local execution —
    this fallback only exists for the never-executed-locally, zarr-only case).
    Never raises.

    ``row`` is the run's ``list_simulations`` row; pass it when the caller
    already has it (the publish loop iterates those rows) to avoid re-scanning
    every run per call — ``list_simulations`` is O(n) over all runs, so a
    per-run rescan is O(n²) and makes publishing a run-heavy workspace hang.
    """
    from vivarium_workbench.lib import emitters
    from vivarium_workbench.lib import simulations_index
    from vivarium_workbench.lib import zarr_default_viz

    ws_root = Path(ws_root)
    if row is None:
        row = next(
            (r for r in simulations_index.list_simulations(ws_root) if r.get("run_id") == run_id),
            None,
        )
    if row is None:
        return None

    store, tmp = simulations_index.resolve_or_fetch_store(ws_root, row)
    if store is None:
        return None
    try:
        kind, resolved = emitters.read_source(str(store))
        if kind != "zarr" or resolved is None:
            return None
        import html as _html
        body = zarr_default_viz.render_default_viz(resolved, run_id)
        if name == "report":
            title, heading = "Run report", "Report"
            note = (
                f'<p style="color:#6b7280;font-size:13px"><code>{_html.escape(run_id)}</code> — '
                f'no formal report card was generated (this run was never executed locally); '
                f'showing the default observables rendered directly from its native store.</p>'
            )
        else:
            title, heading = "Run visualizations", "Visualizations"
            note = f'<p style="color:#6b7280;font-size:13px"><code>{_html.escape(run_id)}</code></p>'
        return (
            f'<!doctype html><meta charset="utf-8"><title>{title} — {_html.escape(run_id)}</title>'
            f'<body style="max-width:1100px;margin:24px auto;padding:0 16px;font-family:system-ui">'
            f'<h2 style="color:#111827">{heading}</h2>{note}{body}</body>'
        )
    finally:
        if tmp is not None:
            tmp.cleanup()


def build_run_artifact(ws_root, run_id: str, name: str, *, row: "dict | None" = None) -> tuple[bytes, str, "str | None", int]:
    """Serve one named run artifact. Returns ``(content, media_type, download_name, status)``.

    ``viz`` is rendered into a standalone HTML page embedding each declared
    visualization's html (so the colony GIF / plots open directly in a tab);
    ``report`` is the run's report.html; ``analyses``/``verdict`` are the raw
    JSON (downloadable). 400 on an unknown name, 404 when the file is absent.

    ``viz``/``report`` fall back to a zarr-native default render
    (:mod:`lib.zarr_default_viz`) when the local file is absent AND the run's
    native store resolves (locally, or fetched from sms-api via
    :func:`lib.simulations_index.resolve_or_fetch_store`) to a zarr/XArray
    store — the shape every GovCloud/Ray-dispatched run actually uses, for
    which no local composite execution ever wrote a viz.json/report.html.

    ``row`` is the run's ``list_simulations`` row; pass it when already known
    (the publish per-run loop) so the zarr fallback does not re-scan all runs
    per call (O(n²) — see :func:`_zarr_fallback_viz`).
    """
    spec = _RUN_ARTIFACTS.get(name)
    if spec is None:
        return b"", "application/json", None, 400
    filename, media_type = spec
    run_dir = WorkspacePaths.load(ws_root).pbg / "runs" / run_id
    path = run_dir / filename
    if not path.is_file():
        if name in ("viz", "report"):
            rendered = _zarr_fallback_viz(ws_root, run_id, name, row=row)
            if rendered is not None:
                return rendered.encode("utf-8"), "text/html", None, 200
        return b"", media_type, None, 404
    raw = path.read_bytes()
    if name == "viz":
        try:
            viz = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            viz = {}
        items = list(viz.items()) if isinstance(viz, dict) else []

        # When every visualization is a standalone image (an SVG document or a
        # PNG data-URI — the paper-figure / bigraph-loom case), serve the file(s)
        # as a FILE DOWNLOAD rather than an inline HTML viewer page: a single file
        # directly, or a .zip when the run has several (e.g. an SVG + PNG of each
        # panel). Detected by content, so plot/GIF/HTML viz (the normal
        # simulation case) still open inline via the page below.
        def _is_svg(s: object) -> bool:
            return isinstance(s, str) and s.lstrip()[:200].lstrip().startswith(("<?xml", "<svg"))

        def _is_png(s: object) -> bool:
            return isinstance(s, str) and s.startswith("data:image/png")

        def _as_file(vn: str, vh: str):
            """(filename, bytes) for one image viz entry."""
            vn = str(vn)
            if _is_png(vh):
                fn = vn if vn.lower().endswith(".png") else f"{vn}.png"
                return fn, base64.b64decode(vh[vh.index(",") + 1:])
            fn = vn if vn.lower().endswith(".svg") else f"{vn}.svg"
            return fn, vh.encode("utf-8")

        images = [(vn, vh) for vn, vh in items if _is_svg(vh) or _is_png(vh)]
        if images and len(images) == len(items):
            if len(images) == 1:
                fn, data = _as_file(*images[0])
                media = "image/png" if fn.lower().endswith(".png") else "image/svg+xml"
                return data, media, fn, 200
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for vn, vh in images:
                    fn, data = _as_file(vn, vh)
                    zf.writestr(fn, data)
            # Clean zip name: drop the "<pkg>.composites." prefix and the
            # "__<ts>__<hash>" run-id suffix, leaving e.g. "fig07-…_viz.zip".
            base = str(run_id).rsplit(".", 1)[-1].split("__", 1)[0] or "run"
            safe = base.replace("/", "_")
            return buf.getvalue(), "application/zip", f"{safe}_viz.zip", 200

        # Otherwise: viz.json is {viz_name: html_string}; wrap into a viewable page.
        # Inline Visualization steps are rendered by ``render_results`` as
        # {path: {"html": ...}} and run_runner stores them as-is, so a viz.json can hold
        # that shape next to plain strings (see also study_native_gallery._panel_html).
        # Unwrap it (interpolating the dict would print its Python repr onto the page),
        # and say so when a panel has no html.
        import html as _html
        sections = []
        for vname, vhtml in items:
            if isinstance(vhtml, dict) and "html" in vhtml:
                vhtml = vhtml["html"]
            if not str(vhtml or "").strip():
                vhtml = '<p style="color:#6b7280">No output was rendered for this panel.</p>'
            sections.append(
                f'<section style="margin:18px 0"><h3 style="font-family:system-ui;'
                f'color:#111827">{_html.escape(str(vname))}</h3>{vhtml}</section>'
            )
        body = "".join(sections) or '<p style="color:#6b7280">No visualizations were rendered for this run.</p>'
        page = (
            f'<!doctype html><meta charset="utf-8"><title>Run visualizations — {_html.escape(run_id)}</title>'
            f'<body style="max-width:1100px;margin:24px auto;padding:0 16px;font-family:system-ui">'
            f'<h2 style="color:#111827">Visualizations</h2>'
            f'<p style="color:#6b7280;font-size:13px"><code>{_html.escape(run_id)}</code></p>{body}</body>'
        )
        return page.encode("utf-8"), "text/html", None, 200
    if name in ("analyses", "verdict"):
        return raw, media_type, f"{name}_{run_id}.json", 200
    return raw, media_type, None, 200
