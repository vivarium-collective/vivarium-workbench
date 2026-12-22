"""vivarium-workbench CLI - serve a workspace via the workbench."""
from __future__ import annotations
import argparse
import json
import os
import socket
import subprocess
import sys
import time
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

import yaml
import psutil

if TYPE_CHECKING:
    from vivarium_workbench.lib.backends.provider import Command


def _pick_free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _workspace_name(workspace: Path) -> str:
    """Read `name` from <workspace>/workspace.yaml, falling back to dir name."""
    try:
        data = yaml.safe_load((workspace / "workspace.yaml").read_text(encoding="utf-8")) or {}
        return data.get("name") or workspace.name
    except (OSError, yaml.YAMLError):
        return workspace.name


def _warn_if_loom_dist_stale() -> None:
    """Ensure the loom viewer bundle is available before serving, building or
    resolving a fallback when needed.

    `vivarium_workbench/loom/_dist` is a gitignored build artifact (built by
    `scripts/build_loom.sh`, baked into wheels by hatch_build.py). A source
    checkout or git worktree may not have it locally — which showed as the
    "viewer bundle is missing" card. `loom_assets.ensure_built()` now heals that
    at startup: it reuses a fresh vendored build, inherits a git worktree's MAIN
    checkout bundle, rebuilds a stale one, or builds a standalone source checkout
    (when Node is present) — degrading gracefully (a warning, not a crash) only
    when genuinely impossible. Best-effort; a wheel install ships `_dist`.
    """
    try:
        from vivarium_workbench import loom_assets
        loom_assets.ensure_built(require=False)
    except Exception:
        pass


def cmd_serve(args: argparse.Namespace) -> int:
    """Render the workspace dashboard once and start the HTTP server."""
    workspace = Path(args.workspace).resolve()
    if not (workspace / "workspace.yaml").is_file():
        print(f"ERROR: not a workspace (no workspace.yaml): {workspace}", file=sys.stderr)
        return 2

    backend_url = getattr(args, "backend_base_url", None)
    if backend_url:
        from vivarium_workbench.lib.backend_config import normalize_backend_base_url
        try:
            args.backend_base_url = normalize_backend_base_url(backend_url)
        except ValueError as e:
            print(f"ERROR: --backend-base-url: {e}", file=sys.stderr)
            return 2

    from vivarium_workbench.lib.backend_config import BackendConfigError
    from vivarium_workbench.lib.backends import config as backend_cfg
    from vivarium_workbench.lib.env_worker_launcher import check_worker_config
    try:
        backend_cfg.check_config(getattr(args, "backend_base_url", None))
        # A provider alias set while no provider is installed to read it (step P4b2): refuse before detaching too.
        # Only here and in the other server entries: run children inherit the aliases on a workspace interpreter.
        backend_cfg.check_unclaimed_backend_env()
        # Hosted env workers asked for but no provider supplies them: refuse BEFORE the render, the server-info
        # write and detaching, so the operator sees why and nothing is left behind. serve_fastapi checks again
        # (direct callers; the "env workers: PROXY ..." log line once logging is configured). No network call.
        check_worker_config()
    except BackendConfigError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except ImportError as e:  # an installed but broken backend plugin: say so, never a bare traceback
        print(f"ERROR: the backend plugin failed to load: {type(e).__name__}: {e}", file=sys.stderr)
        return 2

    if getattr(args, "detach", False):
        return _serve_detached(workspace, args)

    # Make the workspace's own package importable for the render step
    # (e.g. pbg_chromosome_rep1.core.build_core), and register the workspace
    # root for lib helpers.
    ws_str = str(workspace)
    if ws_str not in sys.path:
        sys.path.insert(0, ws_str)
    from viva_core._root import set_workspace_root
    set_workspace_root(workspace)

    from vivarium_workbench.publish import _normalize_base_path
    base_path = _normalize_base_path(getattr(args, "base_path", "") or "")

    if getattr(args, "trust_proxy", False):
        os.environ["VIVARIUM_WORKBENCH_TRUST_PROXY"] = "1"

    if getattr(args, "enable_run_command", False):
        os.environ["VIVARIUM_WORKBENCH_ENABLE_RUN_COMMAND"] = "1"

    if backend_url:
        os.environ["VIVARIUM_WORKBENCH_BACKEND_BASE_URL"] = args.backend_base_url

    allowed = getattr(args, "allowed_origin", None) or []
    if allowed:
        os.environ["VIVARIUM_WORKBENCH_ALLOWED_ORIGINS"] = ",".join(allowed)

    if getattr(args, "no_chat", False):
        os.environ["VIVARIUM_WORKBENCH_CHAT"] = "0"

    allowed_hosts = getattr(args, "allowed_host", None) or []
    if allowed_hosts:
        os.environ["VIVARIUM_WORKBENCH_ALLOWED_HOSTS"] = ",".join(allowed_hosts)

    hub_origins = getattr(args, "hub_origin", None) or []
    if hub_origins:
        os.environ["VIVARIUM_WORKBENCH_HUB_ORIGINS"] = ",".join(hub_origins)

    # Render the dashboard HTML once before serving.
    try:
        from vivarium_workbench.lib.report import render_dashboard
        render_dashboard(workspace, write_all=True, base_path=base_path)
    except Exception as e:
        print(f"warning: dashboard render failed: {e}", file=sys.stderr)

    # Loud, early heads-up if the built loom bundle is stale/missing (editable
    # checkouts that pulled loom changes without rebuilding serve the old renderer).
    _warn_if_loom_dist_stale()

    # Pick port + write server-info ahead of boot (server.serve() also writes
    # one, but writing it here ensures the URL is printed below correctly).
    port = args.port or _pick_free_port()
    server_dir = workspace / ".pbg" / "server"
    server_dir.mkdir(parents=True, exist_ok=True)
    info = {
        "port": port,
        "host": "127.0.0.1",
        "url": f"http://127.0.0.1:{port}",
        "pid": os.getpid(),
        "screen_dir": str(server_dir / "content"),
        "state_dir": str(server_dir / "state"),
    }
    (server_dir / "server-info").write_text(json.dumps(info))

    # Write PID file (consumed by /pbg-server stop and the switcher's
    # cleanup-stale endpoint).
    pid_file = server_dir / "server.pid"
    pid_file.write_text(str(os.getpid()))

    def _unregister():
        try:
            from discovery_engine.integration import workspace_catalog
            workspace_catalog.unregister_server(workspace)
        except Exception:
            pass
        try:
            pid_file.unlink()
        except FileNotFoundError:
            pass

    # Register the cleanup hook FIRST so pid_file is always removed, even
    # if registration in the global running registry fails below.
    import atexit
    atexit.register(_unregister)

    # Register the running dashboard in ~/.pbg/servers/<name>.json so the
    # workspace switcher in other dashboards can see it. Failure here is
    # non-fatal — the dashboard still works, it just won't appear in other
    # dashboards' switchers.
    try:
        from discovery_engine.integration import workspace_catalog
        ws_name = _workspace_name(workspace)
        # Ensure this workspace appears in OTHER dashboards' switchers.
        # add() is idempotent; safe to call on every boot.
        workspace_catalog.add(workspace)
        workspace_catalog.register_server(
            name=ws_name, path=workspace,
            pid=os.getpid(), port=port,
            url=f"http://127.0.0.1:{port}",
        )
        import signal as _signal

        def _sig_handler(signum, frame):
            _unregister()
            sys.exit(0)

        _signal.signal(_signal.SIGTERM, _sig_handler)
    except Exception as e:
        print(f"warning: workspace switcher registration failed: {e}", file=sys.stderr)

    host = getattr(args, "host", None) or "127.0.0.1"
    advertise_host = "127.0.0.1" if host == "0.0.0.0" else host
    print(f"\nWorkspace dashboard: http://{advertise_host}:{port}")
    if host == "0.0.0.0":
        print("   (bound on all interfaces — reachable from outside this host)")
    print("   (Ctrl-C to stop)\n")

    # Nudge if the editable framework clones (from `local init --dev`) are behind
    # their upstream — authors stay on the newest workbench with `vwb update`.
    # Best-effort: local git refs only, no network, never blocks the boot.
    try:
        from vivarium_workbench.lib import self_update
        nudges = self_update.staleness_lines()
        if nudges:
            print("A newer workbench is available:")
            for line in nudges:
                print(line)
            print()
    except Exception:
        pass

    # Boot the FastAPI app under uvicorn (the migration's typed seam is now the
    # served entrypoint; the legacy stdlib server.serve path is retired).
    from vivarium_workbench.lib.startup import serve_fastapi
    return serve_fastapi(workspace=workspace, port=port, host=host, base_path=base_path,
                         idle_timeout_minutes=getattr(args, "idle_timeout", None))


def migrate_investigations_to_studies(ws_root: Path, dry_run: bool = False) -> dict:
    """One-shot: walk investigations/, rename → studies/, migrate spec v2→v3.

    Returns {migrated|would_migrate: N, errors: [{name, error}], warnings: [...]}.
    Idempotent: if investigations/ does not exist, returns migrated=0 immediately.
    """
    from viva_core.spec_migration import migrate_v2_to_v3

    inv_root = ws_root / "investigations"
    studies_root = ws_root / "studies"

    if not inv_root.is_dir():
        return {"migrated": 0, "errors": [], "warnings": ["no investigations/ to migrate"]}

    count_key = "would_migrate" if dry_run else "migrated"
    result: dict = {count_key: 0, "errors": [], "warnings": []}

    for inv in sorted(inv_root.iterdir()):
        if not inv.is_dir():
            continue
        spec_path = inv / "spec.yaml"
        if not spec_path.is_file():
            continue
        try:
            spec = yaml.safe_load(spec_path.read_text(encoding="utf-8")) or {}
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                v3 = migrate_v2_to_v3(spec)
            for w in caught:
                result["warnings"].append(f"{inv.name}: {w.message}")

            if dry_run:
                result["would_migrate"] += 1
                continue

            studies_root.mkdir(parents=True, exist_ok=True)
            dst = studies_root / inv.name
            if dst.exists():
                result["errors"].append({"name": inv.name,
                                         "error": "destination already exists"})
                continue

            inv.rename(dst)
            # Rename spec.yaml → study.yaml and write v3 content
            (dst / "spec.yaml").rename(dst / "study.yaml")
            (dst / "study.yaml").write_text(yaml.safe_dump(v3, sort_keys=False))
            result["migrated"] += 1
        except Exception as e:
            result["errors"].append({"name": inv.name, "error": str(e)})

    # If investigations/ is now empty, remove it.
    if not dry_run and inv_root.is_dir() and not any(inv_root.iterdir()):
        inv_root.rmdir()

    return result


def cmd_migrate_investigations(args: argparse.Namespace) -> int:
    """CLI handler for the migrate-investigations subcommand."""
    ws = Path(args.workspace).resolve()
    result = migrate_investigations_to_studies(ws, dry_run=args.dry_run)
    print(json.dumps(result, indent=2))
    return 0


def cmd_migrate_studies(args: argparse.Namespace) -> int:
    """CLI handler for the migrate-studies subcommand."""
    from viva_core.study_migrate import migrate_studies
    ws = Path(args.workspace).resolve()
    result = migrate_studies(ws, dry_run=args.dry_run)
    print(json.dumps(result, indent=2))
    return 0


def cmd_migrate_fields(args: argparse.Namespace) -> int:
    """CLI handler for the migrate-fields subcommand."""
    from viva_core.field_migrate import migrate_fields
    ws = Path(args.workspace).resolve()
    result = migrate_fields(ws, dry_run=args.dry_run)
    print(json.dumps(result, indent=2))
    return 1 if result["errors"] else 0


def cmd_migrate_artifacts(args: argparse.Namespace) -> int:
    """CLI handler for the migrate-artifacts subcommand."""
    from vivarium_workbench.lib.artifacts.migrate import migrate_artifacts
    ws = Path(args.workspace).resolve()
    report = migrate_artifacts(ws, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        if args.dry_run:
            print("DRY RUN — nothing was moved\n")
        print(report.summary())
    return 0


def cmd_run_composite_worker(args: argparse.Namespace) -> int:
    """CLI handler for the run-composite subcommand — runs one detached composite."""
    # Diagnostics for issue #754: when the Runs-tab Stop button signals a frozen
    # run (SIGTERM, via run_registry.stop_run), dump every thread's stack into
    # this worker's run.log (stdout/stderr are redirected there) before exiting,
    # then chain to the default handler so the process still terminates. This
    # turns an opaque "stuck run, force-quit" into an actionable traceback of
    # exactly what the job was blocked on.
    import faulthandler
    import signal
    faulthandler.enable()
    try:
        faulthandler.register(signal.SIGTERM, all_threads=True, chain=True)
    except (AttributeError, ValueError):
        pass  # SIGTERM unavailable on this platform (e.g. Windows) — skip
    from vivarium_workbench.lib.run_runner import execute
    return execute(Path(args.request))


# ---------------------------------------------------------------------------
# User-facing run/rerun/runs/status/logs helpers
# ---------------------------------------------------------------------------

def _emit(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, indent=2, default=str))
    else:
        for k, v in result.items():
            print(f"{k}: {v}")


def _parse_params(pairs) -> dict:
    out = {}
    for p in (pairs or []):
        if "=" not in p:
            raise SystemExit(f"--param must be key=value, got: {p!r}")
        k, v = p.split("=", 1)
        try:
            out[k] = json.loads(v)
        except Exception:
            out[k] = v
    return out


def _print_reproduce_summary(report: dict) -> None:
    marks = {
        "reproduced": "PASS",
        "regressed": "FAIL",
        "error": "ERR ",
        "changed": "CHG ",
        "no-baseline": "NEW ",
    }
    for r in report.get("results", []):
        print(f"{marks.get(r['reconcile'], '?   ')}  {r['slug']}: {r['detail']}")
    b = report.get("badge", {})
    s = report.get("summary", {})
    print(f"\nreproduces: {b.get('message', '')} [{b.get('color', '')}]  ({report.get('date', '')})")
    if s.get("regressed"):
        print(f"REGRESSED: {', '.join(s['regressed'])}")
    if s.get("errored"):
        print(f"ERRORED:   {', '.join(s['errored'])}")
    if s.get("env_drifted"):
        print(f"ENV DRIFT (warning, not a gate): {', '.join(s['env_drifted'])}")


def cmd_reproduce(args) -> int:
    from vivarium_workbench.lib import reproduce as _repro
    report = _repro.reproduce_workspace(
        Path(args.workspace).resolve(),
        slugs=(args.slug or None),
        investigation=args.investigation,
        steps=args.steps,
        strict=args.strict,
    )
    if args.out:
        Path(args.out).write_text(
            json.dumps(report, indent=2, default=str), encoding="utf-8")
    if args.badge:
        Path(args.badge).write_text(
            json.dumps(report["badge"], indent=2), encoding="utf-8")
    if args.json:
        _emit(report, True)
    else:
        _print_reproduce_summary(report)
    return 0 if report["summary"]["ok"] else 1


def cmd_run_study(args) -> int:
    from vivarium_workbench.lib import cli_runs
    params = _parse_params(args.param)
    if args.seed is not None:
        params["seed"] = args.seed
    resp, code = cli_runs.run_study(
        Path(args.workspace).resolve(), args.slug,
        variant=args.variant, steps=args.steps,
        params=params, dry_run=args.dry_run,
        detach=args.detach, server=args.server)
    _emit(resp, args.json)
    if code < 400 and not args.dry_run and resp.get("run_id"):
        # Hints go to stderr so `--json` leaves stdout as pure JSON (parsers choke
        # on trailing prose).
        print(f"\nFollow:  vwb status {resp['run_id']}", file=sys.stderr)
        print(f"Rerun:   vwb rerun {resp['run_id']}", file=sys.stderr)
    return 0 if code < 400 else 1


def cmd_run_investigation(args) -> int:
    from vivarium_workbench.lib import cli_runs
    studies = args.studies.split(",") if args.studies else None
    resp, code = cli_runs.run_investigation(
        Path(args.workspace).resolve(), args.slug,
        studies=studies, steps=args.steps, server=args.server)
    _emit(resp, args.json)
    return 0 if code < 400 else 1


def cmd_run_composite(args) -> int:
    from vivarium_workbench.lib import cli_runs
    emit = args.emit.split(",") if args.emit else None
    resp, code = cli_runs.run_composite(
        Path(args.workspace).resolve(), args.spec_id,
        steps=args.steps, emit_paths=emit,
        dry_run=args.dry_run, detach=args.detach)
    _emit(resp, args.json)
    if code < 400 and not args.dry_run and resp.get("run_id"):
        # Hints go to stderr so `--json` leaves stdout as pure JSON (parsers choke
        # on trailing prose).
        print(f"\nFollow:  vwb status {resp['run_id']}", file=sys.stderr)
        print(f"Rerun:   vwb rerun {resp['run_id']}", file=sys.stderr)
    return 0 if code < 400 else 1


def cmd_run_process(args) -> int:
    from vivarium_workbench.lib import cli_runs
    config = _parse_params(args.config) if args.config else None
    resp, code = cli_runs.run_process(
        Path(args.workspace).resolve(), args.address, config=config)
    _emit(resp, args.json)
    return 0 if code < 400 else 1


def cmd_rerun(args) -> int:
    # Single canonical rerun path (reproducible-rerun-spine Task 1):
    # lib.rerun.run_rerun replays the recorded manifest verbatim (exact
    # reproduction, routed to the study or composite launcher by origin).
    # The legacy `cli_runs.rerun` path (composite-only, delta params, no
    # manifest) is retired here; --steps/--detach no longer override an
    # exact replay, so warn rather than silently ignoring them.
    from vivarium_workbench.lib import rerun as rerun_lib
    if args.steps is not None or args.detach:
        print("warning: --steps/--detach are deprecated on `rerun` and have "
              "no effect — rerun always replays the recorded manifest "
              "exactly. Use `run study`/`run composite` for a fresh run "
              "with different parameters.", file=sys.stderr)
    resp, code = rerun_lib.run_rerun(Path(args.workspace).resolve(), args.run_id)
    _emit(resp, args.json)
    return 0 if code < 400 else 1


def cmd_runs(args) -> int:
    from vivarium_workbench.lib import cli_runs
    rows = cli_runs.list_study_runs(Path(args.workspace).resolve(), args.slug)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
    else:
        for r in rows:
            print(f"{r['run_id']:50}  {r.get('status',''):10}  "
                  f"steps={r.get('n_steps','')}")
    return 0


def cmd_render_viz(args) -> int:
    from vivarium_workbench.lib.viz_build import render_one
    res = render_one(Path(args.workspace).resolve(), args.slug, args.viz)
    if args.json:
        print(json.dumps(res, indent=2, default=str))
    else:
        print(("rendered " if res["ok"] else "FAILED: ") + str(res.get("chart") or "")
              + ("" if res["ok"] else " - " + str(res.get("detail"))))
    return 0 if res["ok"] else 1


def cmd_status(args) -> int:
    from vivarium_workbench.lib import cli_runs
    _db, row = cli_runs.find_run(Path(args.workspace).resolve(), args.run_id)
    if row is None:
        print(f"run not found: {args.run_id}")
        return 1
    _emit(row, args.json)
    return 0


_TERMINAL_STATUSES = {"completed", "failed", "cancelled", "error", "complete", "orphaned"}


def cmd_logs(args) -> int:
    from vivarium_workbench.lib import cli_runs
    ws = Path(args.workspace).resolve()
    text = cli_runs.read_run_log(ws, args.run_id)
    if text is None:
        print(f"no log for run: {args.run_id}")
        return 1
    print(text)
    if not args.follow:
        return 0

    # Check if already terminal — if so, nothing to follow.
    _db, row = cli_runs.find_run(ws, args.run_id)
    if row is None or row.get("status") in _TERMINAL_STATUSES:
        return 0

    # Poll for appended content until terminal status or timeout.
    printed = len(text)
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        time.sleep(1)
        new_text = cli_runs.read_run_log(ws, args.run_id)
        if new_text and len(new_text) > printed:
            sys.stdout.write(new_text[printed:])
            sys.stdout.flush()
            printed = len(new_text)
        _db, row = cli_runs.find_run(ws, args.run_id)
        if row is None or row.get("status") in _TERMINAL_STATUSES:
            break
    return 0


def _normalize_repo_url(repo: str) -> str:
    """Turn a repo reference into a git-cloneable URL. Accepts full URLs
    (http/https/ssh) as-is, `host/org/repo` shorthands, and `org/repo`
    (assumed GitHub)."""
    import re
    repo = repo.strip()
    if repo.startswith(("http://", "https://", "git@", "ssh://")):
        return repo
    if re.match(r"^(github\.com|gitlab\.com|bitbucket\.org)/", repo):
        return "https://" + repo
    if re.match(r"^[\w.\-]+/[\w.\-]+$", repo):   # bare org/repo → GitHub
        return "https://github.com/" + repo
    return repo


def _parse_repo_at_commit(source: str):
    """Detect a ``<repo>@<ref>`` sync spec and return ``(repo_url, ref)``, or
    None if ``source`` isn't one (a manifest file path or a published-dashboard
    URL — neither of which carries a trailing ``@<ref>``).

    Splits on the LAST ``@`` and requires the ref to be a single path-less git
    ref, so an ssh URL (``git@host:org/repo@sha``) keeps its user@host while a
    plain manifest URL (no trailing ``@ref``) falls through.
    """
    import re
    repo_spec, sep, ref = source.rpartition("@")
    if not sep or not repo_spec or not ref:
        return None
    if "/" in ref or ":" in ref or not re.match(r"^[\w.\-]+$", ref):
        return None
    if "/" not in repo_spec and ":" not in repo_spec:   # need org/repo or ssh host:path
        return None
    return _normalize_repo_url(repo_spec), ref


def _synthesize_manifest(repo_url: str, ref: str) -> dict:
    """Build a minimal sync manifest for an arbitrary ``repo@commit``. The
    commit IS the source of truth here (there's no published bundle to verify
    against), so ``lockfile`` is left unset — the fidelity gate is skipped and
    ``uv sync`` materializes whatever that commit pins."""
    base = repo_url.rstrip("/")
    if base.endswith(".git"):
        base = base[:-4]
    workspace = base.split("/")[-1].split(":")[-1]
    return {"repo": repo_url, "commit": ref, "lockfile": None, "workspace": workspace}


def _load_manifest(source: str) -> dict:
    """Resolve a sync source into a manifest dict. Accepts, in order:
      - ``<repo>@<ref>``      — synthesize a manifest to reproduce ANY commit
                                (e.g. ``github.com/org/repo@1a2b3c4`` or
                                ``org/repo@main``), published or not;
      - ``http(s)://…``       — a JSON manifest, or a dashboard base URL whose
                                ``/api/source/manifest`` is fetched;
      - a file path / file:// — a manifest JSON on disk.
    """
    import json
    import urllib.request

    repo_at = _parse_repo_at_commit(source)
    if repo_at:
        return _synthesize_manifest(*repo_at)

    if source.startswith(("http://", "https://")):
        url = source.rstrip("/")
        # A direct manifest DOCUMENT (the static read-only bundle serves one at
        # ``<base>/manifest.json``) is fetched verbatim; a dashboard BASE url has
        # the live ``/api/source/manifest`` route appended. Without the ``.json``
        # check, ``vwb sync https://org.github.io/ws/manifest.json`` would wrongly
        # become ``…/manifest.json/api/source/manifest`` and 404 on gh-pages.
        if not url.endswith(".json") and not url.endswith("/api/source/manifest"):
            url = url + "/api/source/manifest"
        with urllib.request.urlopen(url, timeout=30) as resp:
            return json.loads(resp.read().decode())
    if source.startswith("file://"):
        source = source[len("file://"):]
    return json.loads(Path(source).read_text())


def cmd_sync(args) -> int:
    from vivarium_workbench.lib.sync_workspace import sync_from_manifest

    manifest = _load_manifest(args.manifest)
    dest = Path(args.dest) if args.dest else Path.cwd() / (manifest.get("workspace") or "workspace")
    body, status = sync_from_manifest(manifest, dest, run_post_sync=args.run_post_sync)
    if status == 200:
        print(f"synced {manifest.get('repo')}@{manifest.get('commit', '')[:7]} -> {body['path']}")
        print(f"registered as workspace '{manifest.get('workspace')}'. Open it from the switcher.")
        return 0
    print(f"sync failed ({status}): {body.get('error', body)}")
    return 1


def cmd_warm_catalog(args: argparse.Namespace) -> int:
    """Pre-build the persistent on-disk Registry + Composites catalog cache
    for a workspace (``lib.catalog_disk_cache``) so a cold worker/pod never
    pays the multi-minute "import every installed process package" walk on
    its first request — run this as a Dockerfile ``RUN`` step at image-build
    time.
    """
    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"error: not a workspace (no workspace.yaml): {ws}", file=sys.stderr)
        return 2

    # Make the workspace's own package importable, same as `serve` does, so
    # build_registry/composites_via_subprocess (and the framework's own
    # source-signature walk) see the real workspace package.
    ws_str = str(ws)
    if ws_str not in sys.path:
        sys.path.insert(0, ws_str)
    from viva_core._root import set_workspace_root
    set_workspace_root(ws)

    from vivarium_workbench.lib import catalog_disk_cache
    from vivarium_workbench.lib.composites_query import composites_via_subprocess
    from vivarium_workbench.lib.registry import build_registry

    reg = build_registry(ws, bypass_cache=True)
    comps = composites_via_subprocess(ws, bypass_cache=True)

    n_processes = len((reg or {}).get("processes") or []) if isinstance(reg, dict) else 0
    n_composites = len((comps or {}).get("composites") or []) if isinstance(comps, dict) else 0
    cache_files = sorted(p.name for p in catalog_disk_cache.cache_dir(ws).glob("*.json"))

    if isinstance(reg, dict) and reg.get("error"):
        print(f"warning: registry build reported an error: {reg['error']}", file=sys.stderr)
    if comps is None:
        print("warning: composites build returned no result", file=sys.stderr)
    elif isinstance(comps, dict) and comps.get("error"):
        print(f"warning: composites build reported an error: {comps['error']}", file=sys.stderr)

    print(f"warmed catalog: {n_processes} process(es), {n_composites} composite(s), "
          f"{len(cache_files)} cache file(s) written -> {catalog_disk_cache.cache_dir(ws)}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    """Report on framework-dependency health; exit non-zero if any are stale.

    With --workspace, also check that every composite package the workspace
    references actually imports here — catches a stale venv after a sim-split,
    where the registry silently resolves no composites."""
    from vivarium_workbench.lib import dep_doctor

    findings = dep_doctor.check_framework_deps()
    ws = getattr(args, "workspace", None)
    if ws:
        findings += dep_doctor.check_workspace_composites(ws)
    print(dep_doctor.format_report(findings))
    return 1 if dep_doctor.problems(findings) else 0


def cmd_test_contracts(args: argparse.Namespace) -> int:
    """Run the Process contract test across every process in a workspace and exit
    non-zero if any fails — the workspace CI gate. A process passes when its typed
    interface is type-conformant (every declared port carries a projectable type)
    and its typed-port fraction is at least ``--min-completeness``."""
    from vivarium_workbench.lib import mcp_process

    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"error: not a workspace (no workspace.yaml): {ws}", file=sys.stderr)
        return 2
    rep = mcp_process.contract_report(ws, min_completeness=args.min_completeness)
    for p in rep["processes"]:
        mark = "PASS" if p["ok"] else "FAIL"
        print(f"  [{mark}] {p['name']}  (completeness {p['completeness']})")
        for issue in p["issues"]:
            print(f"         - {issue}")
    passed = rep["n_total"] - rep["n_failing"]
    print(f"\n{passed}/{rep['n_total']} process(es) honor their typed contract "
          f"(min completeness {rep['min_completeness']}).")
    if args.json:
        Path(args.json).write_text(json.dumps(rep, indent=2), encoding="utf-8")
        print(f"report -> {args.json}")
    return 0 if rep["ok"] else 1


def cmd_update(args: argparse.Namespace) -> int:
    """Advance the editable framework clones (``vwb local init --dev``) to the
    newest ``@main`` — a git pull per clone, a loom rebuild if it changed, and an
    editable reinstall only when a clone's deps changed. The no-reinstall "Author"
    path for always-latest local authoring (docs/claude-science.md)."""
    from vivarium_workbench.lib import self_update
    return self_update.run_update(dry_run=getattr(args, "dry_run", False))


def cmd_workspace_trust(args: argparse.Namespace) -> int:
    """List the workspaces trusted to run chat commands, or revoke one (docs/ai-chat.md, "Running commands")."""
    import os as _os

    from viva_core import user_state

    if args.revoke:
        real = _os.path.realpath(args.revoke)
        if user_state.revoke_trust(real):
            print(f"revoked: {real}")
            return 0
        print(f"not trusted (nothing to revoke): {real}", file=sys.stderr)
        return 1
    trusted = user_state.list_trusted()
    if not trusted:
        print(f"No workspace is trusted to run commands ({user_state.config_dir()}).")
        return 0
    for e in trusted:
        print(f"{e['path']}\t(trusted {e['at']})")
    return 0


def cmd_smoke(args: argparse.Namespace) -> int:
    """Local spine smoke check (docs/dual-engine-comparison.md §5.4)."""
    from pathlib import Path as _Path

    from vivarium_workbench.lib import smoke

    ws = _Path(args.workspace) if getattr(args, "workspace", None) else None
    return smoke.run_smoke(ws)


def _parse_kv_params(items: "list[str]") -> dict:
    """``["steps=20", "composite_id=lv", 'params={"alpha":1.5}']`` → a kwargs dict.
    Each value is JSON-parsed when it parses, else kept as a bare string."""
    out: dict = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError(f"expected key=value, got {item!r}")
        k, v = item.split("=", 1)
        try:
            out[k] = json.loads(v)
        except (ValueError, TypeError):
            out[k] = v
    return out


def cmd_mcp(args: argparse.Namespace) -> int:
    """Serve a local MCP over a workspace, or 'mcp call <tool> k=v' in-process."""
    from pathlib import Path as _Path

    from vivarium_workbench.lib import mcp_server

    ws = _Path(args.workspace).expanduser().resolve()
    action = getattr(args, "action", "serve")
    if action == "serve" and not (ws / "workspace.yaml").is_file():
        # A client may start us anywhere (the Claude desktop app uses /). Fall back to
        # $VIVA_WORKSPACE or the local-init starter, else serve setup mode instead of
        # exiting, so the client shows a working connector that explains what is missing.
        found, source, searched = mcp_server.resolve_workspace(ws)
        if found is None:
            print(f"viva-local: no workspace.yaml found (looked at: {'; '.join(searched)}); "
                  "serving setup mode.", file=sys.stderr)
            try:
                return mcp_server.serve_setup(searched)
            except ModuleNotFoundError as e:
                print(f"ERROR: {e}", file=sys.stderr)
                return 2
        print(f"viva-local: no workspace.yaml in {ws}; using {found} (from {source}).",
              file=sys.stderr)
        ws = found
    if not (ws / "workspace.yaml").is_file():
        print(
            f"ERROR: no workspace.yaml in {ws}.\n"
            f"Create one with:\n"
            f"  vivarium-workbench scaffold-workspace --name my-lab --target {ws}\n"
            f"then rerun (or pass --workspace <dir> pointing at an existing workspace).",
            file=sys.stderr,
        )
        return 2

    if action == "call":
        if not args.tool:  # no tool → list what's callable
            for name in mcp_server.tool_names():
                print(f"{name}\t{mcp_server.TOOLS[name][1]}")
            return 0
        if args.tool not in mcp_server.TOOLS:
            print(f"ERROR: unknown tool {args.tool!r}. Try 'vwb mcp call' to list tools.",
                  file=sys.stderr)
            return 2
        try:
            params = _parse_kv_params(args.params)
        except ValueError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 2
        try:
            result = mcp_server.call_tool(ws, args.tool, params)
        except TypeError as e:  # wrong/missing args for this tool
            print(f"ERROR: {args.tool}: {e}", file=sys.stderr)
            return 2
        indent = None if getattr(args, "json_only", False) else 2
        print(json.dumps(result, indent=indent, default=str))
        return 0

    try:
        return mcp_server.serve(ws)
    except ModuleNotFoundError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


def cmd_local_init(args: argparse.Namespace) -> int:
    """One-command local bootstrap: venv + install + starter workspace + smoke."""
    from vivarium_workbench.lib import local_init
    from viva_core import curated_modules

    if getattr(args, "list_modules", False):
        print("Curated simulator modules (install with --with <key>[,<key>...] or --with all):")
        for m in curated_modules.as_dicts():
            heavy = "  [heavy]" if m["heavy"] else ""
            print(f"  {m['key']:<12} {m['dist']:<16} {m['summary']}{heavy}")
        return 0

    with_modules = [s for s in (args.with_modules or "").replace(" ", ",").split(",") if s]
    try:
        plan = local_init.build_plan(
            args.dir,
            dev=args.dev,
            pypi=args.pypi,
            python=args.python,
            ref=args.ref,
            extras="[vivaapi]" if args.vivaapi else "",
            with_modules=with_modules,
            run_smoke=args.smoke,
        )
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return local_init.execute(plan, dry_run=args.dry_run)


def cmd_prepare_investigation(args: argparse.Namespace) -> int:
    """CLI handler: prepare an investigation's coordinated generation."""
    from vivarium_workbench.lib.prepare_investigation import prepare_investigation
    workspace = Path(args.workspace).resolve()
    if not (workspace / "workspace.yaml").is_file():
        print(f"ERROR: not a workspace (no workspace.yaml): {workspace}", file=sys.stderr)
        return 2
    prepare_investigation(
        workspace,
        investigation=args.investigation,
        study=args.study,
        steps=args.steps,
        render_only=args.render_only,
        dashboard_url=args.dashboard_url,
        param_set=args.param_set,
    )
    return 0


def cmd_gen_readme(args: argparse.Namespace) -> int:
    """Regenerate (or --check) a workspace README's generated composite +
    investigation tables from the workspace itself."""
    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"error: not a workspace (no workspace.yaml): {ws}", file=sys.stderr)
        return 2
    from vivarium_workbench.gen_readme import generate

    return generate(ws, check=args.check, readme=args.readme)


def cmd_freeze(args: argparse.Namespace) -> int:
    """Write (or --check) the frozen enumeration/resolve JSON that makes publish import-free."""
    from vivarium_workbench.lib import freeze_build

    ws = Path(args.workspace).resolve()
    if args.check:
        ok, reason = freeze_build.check_drift(ws)
        print(reason)
        return 0 if ok else 1
    result = freeze_build.freeze_workspace(ws)
    if isinstance(result, dict):
        summary = ", ".join(
            f"{k}={len(v) if isinstance(v, (list, dict, tuple, set)) else v}"
            for k, v in result.items()
        )
    else:
        summary = str(result)
    print(f"frozen {ws}: {summary}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    """Print a provenance digest of recent workspace activity.

    ``--session`` selects the session-report mode (the only mode today; the flag
    reserves ``report`` for other modes later). Local-only: reads the workspace's
    study runs.db files + study.yaml runs[], no backend.
    """
    if not getattr(args, "session", False):
        print("error: report needs a mode flag; pass --session", file=sys.stderr)
        return 2
    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"error: not a workspace (no workspace.yaml): {ws}", file=sys.stderr)
        return 2
    from vivarium_workbench.lib import report_session

    report = report_session.build_session_report(ws, since=args.since, limit=args.limit)
    if args.format == "json":
        import json

        print(json.dumps(report, indent=2, default=str))
    else:
        print(report_session.render_markdown(report))
    return 0


def cmd_compose_entry(args: argparse.Namespace) -> int:
    """The compose-api registry entry for this workspace (stdout, to paste under ``entries:`` in compose-api's
    manifest.yaml, indented to fit), derived from the workspace; what stands in its way or needs a person goes to stderr. With
    ``--check`` it reports how the registry's existing entry differs from the workspace instead. Exits 1 on an
    error finding, 2 when the arguments cannot be used."""
    import json
    import textwrap

    import yaml

    from vivarium_workbench.lib import compose_entry as ce

    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"error: not a workspace (no workspace.yaml): {ws}", file=sys.stderr)
        return 2
    if args.check and not args.registry:
        print("error: --check needs --registry (a compose-api base URL, a JSON list of entries, or manifest.yaml)",
              file=sys.stderr)
        return 2
    try:
        registry = ce.load_registry(args.registry) if args.registry else None
    except (OSError, ValueError, KeyError) as e:
        print(f"error: cannot read the registry {args.registry!r}: {e}", file=sys.stderr)
        return 2
    derived = ce.derive(ws, level=args.level, registry=registry, evidence=args.evidence or (), check_only=args.check)
    findings = list(derived.findings)
    if args.check and registry is not None:
        findings += ce.check(derived, registry)
    if args.json:
        print(json.dumps({"entry": derived.entry, "module_roots": derived.roots,
                          "findings": [vars(f) for f in findings]}, indent=2))
    else:
        if derived.entry is not None and not args.check:
            print(textwrap.indent(yaml.safe_dump([derived.entry], sort_keys=False, width=118), "  "), end="")
        for f in findings:
            print(f"{f.severity}: {f.code}: {f.message}", file=sys.stderr)
    return 1 if any(f.severity == "error" for f in findings) else 0


def cmd_audit(args: argparse.Namespace) -> int:
    """Run the L0-L5 reproducibility audit and print / export the result."""
    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"ERROR: not a workspace (no workspace.yaml): {ws}", file=sys.stderr)
        return 2
    from vivarium_workbench.lib.audit_views import build_audit
    report, _ = build_audit(ws)

    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0
    if args.html:
        from datetime import datetime, timezone
        from vivarium_workbench.lib.audit_report import render_audit_html
        out = Path(args.html)
        out.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
        out.write_text(render_audit_html(ws, generated_at=now), encoding="utf-8")
        print(f"wrote audit report -> {out}")
        return 0

    summ = report.get("summary", {})
    print(f"Reproducibility audit — {summ.get('n_studies', 0)} studies, "
          f"{summ.get('n_investigations', 0)} investigations")
    dist = summ.get("grade_distribution", {})
    if dist:
        print("  grade: " + "   ".join(f"{k} {dist[k]}"
              for k in ["L5", "L4", "L3", "L2", "L1", "L0", "—"] if dist.get(k)))
    if report.get("error"):
        print(f"  (degraded: {report['error']})")
    print()

    def _rows(items):
        for it in items:
            g = it.get("grade") or {}
            b = g.get("blocked_by")
            tail = f"blocked: {b['level']} {b['name']}" if b else "full L5"
            print(f"  {g.get('label', '—'):>3}  {it.get('slug', ''):42} {tail}")

    _rows(report.get("studies", []))
    if report.get("investigations"):
        print()
        _rows(report.get("investigations", []))
    return 0


# ----------------------------------------------------------------------------
# add-dashboard: scaffold a robust read-only-dashboard publish for any workspace
# ----------------------------------------------------------------------------
# The workflow is deliberately ROBUST: the static dashboard build needs only
# vivarium-workbench + the workspace's OWN package importable for composite
# specs, NOT the sibling process-packages a workspace may declare by relative
# path (those don't resolve on a clean CI runner). So it installs the workbench
# from main and the workspace with --no-deps, and creates the gh-pages branch if
# it doesn't exist yet — so `add-dashboard` works on a fresh repo.
_DASHBOARD_WORKFLOW = r"""name: Publish read-only workbench

# Thin caller of the reusable publish workflow in vivarium-workbench. On push to
# main (or manual dispatch) it builds this workspace's read-only workbench and
# publishes it to this repo's gh-pages. Scaffolded by `vivarium-workbench
# add-dashboard`. All build + gh-pages logic lives in the reusable workflow,
# which builds from vivarium-workbench's own lockfile (no fragile @main re-resolve).
#
# Three shapes, set by the scaffolded inputs:
#   - subpath (default): publish_dir=workbench, domain="" -> /<repo>/workbench/
#   - custom domain:      publish_dir=site, domain=<ws>.vivaworkbench.org -> root + CNAME
#   - hub:                domain=<repo>.vivaworkbench.org, hub=<repo> -> root + CNAME,
#                         index.html redirects into vivaworkbench.org/?ws=<repo>

on:
  push:
    branches: [main]
    paths:
      - 'workspace/**'
      - 'investigations/**'
      - 'studies/**'
      - 'workspace.yaml'
      - 'reports/figures/**'
      - 'scripts/publish_dashboard.sh'
      - '.github/workflows/publish-dashboard.yml'
  workflow_dispatch:

permissions:
  contents: write   # the reusable workflow pushes to gh-pages

jobs:
  publish:
    uses: vivarium-collective/vivarium-workbench/.github/workflows/publish-workbench.yml@{WORKBENCH_REF}
    with:
      publish_dir: "{PUBLISH_DIR}"
      domain: "{DOMAIN}"
      workbench_ref: "{WORKBENCH_REF}"
      hub: "{HUB}"
"""

_DASHBOARD_SCRIPT = r"""#!/usr/bin/env bash
# Build the read-only dashboard SPA for this workspace (see the companion
# .github/workflows/publish-dashboard.yml). Scaffolded by
# `vivarium-workbench add-dashboard`; run it locally to preview the bundle.
set -euo pipefail
WS_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$WS_ROOT/reports/published/{PUBLISH_DIR}}"
BASE_PATH="{BASE_PATH}"
INTERACTIVE_URL="{INTERACTIVE_URL}"
rm -rf "$OUT"
PYTHONPATH="$WS_ROOT${PYTHONPATH:+:$PYTHONPATH}" \
  vivarium-workbench-publish \
    --workspace "$WS_ROOT" \
    --out "$OUT" \
    --base-path "$BASE_PATH" \
    --interactive-url "$INTERACTIVE_URL"
find "$OUT" -name '*.map' -delete
touch "$OUT/.nojekyll"
echo "built read-only dashboard bundle at $OUT ($(du -sh "$OUT" | cut -f1))"
"""


def cmd_add_dashboard(args: argparse.Namespace) -> int:
    import re
    import stat
    import subprocess

    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"error: {ws} is not a workbench workspace (no workspace.yaml)", file=sys.stderr)
        return 2

    org, repo = args.org, args.repo
    if not (org and repo):
        try:
            url = subprocess.check_output(
                ["git", "-C", str(ws), "remote", "get-url", "origin"], text=True
            ).strip()
            m = re.search(r"github\.com[:/]+([^/]+)/([^/]+?)(?:\.git)?$", url)
            if m:
                org = org or m.group(1)
                repo = repo or m.group(2)
        except Exception:
            pass
    if not repo:
        print("error: could not infer the repo name from git remote; pass --repo (and --org)",
              file=sys.stderr)
        return 2
    org = org or "vivarium-collective"
    interactive_url = args.interactive_url or f"https://github.com/{org}/{repo}"

    # Three publish shapes:
    #  - hub (--hub): the per-workspace subdomain publishes the data bundle at its
    #    root (CNAME), but its index.html redirects into the single always-latest
    #    frontend at vivaworkbench.org/?ws=<repo>. Stops the repo serving a frozen
    #    baked frontend; auto-derives domain=<repo>.vivaworkbench.org.
    #  - custom domain (--domain <ws>.vivaworkbench.org): the bundle IS the
    #    gh-pages root (base-path ""), served at https://<domain>/ via a CNAME —
    #    the per-workspace subdomain model (serves its own frozen frontend).
    #  - subpath (default): publish under /<repo>/workbench on
    #    <org>.github.io, with a /dashboard → /workbench redirect for old links.
    workbench_ref = getattr(args, "workbench_ref", None) or "main"
    domain = (getattr(args, "domain", None) or "").strip().rstrip("/")
    hub = repo if getattr(args, "hub", False) else ""
    if hub and not domain:
        domain = f"{repo}.vivaworkbench.org"
    if domain:
        base_path = ""
        publish_dir = "site"  # local build-output dir; copied to the gh-pages root
        served_url = f"https://vivaworkbench.org/?ws={repo}" if hub else f"https://{domain}/"
    else:
        # New read-only workbenches publish under /<repo>/workbench (renamed from the
        # legacy /dashboard). The gh-pages subdir is the base-path's leaf, and the
        # reusable workflow leaves a /dashboard → /workbench redirect so old links survive.
        base_path = args.base_path or f"/{repo}/workbench"
        publish_dir = base_path.rstrip("/").split("/")[-1] or "workbench"
        served_url = f"https://{org}.github.io{base_path}/"
    # The workflow is a thin caller of the reusable publish-workbench.yml; the
    # build/push logic lives there (built from vivarium-workbench's lockfile).
    workflow_src = (
        _DASHBOARD_WORKFLOW
        .replace("{PUBLISH_DIR}", publish_dir)
        .replace("{DOMAIN}", domain)
        .replace("{WORKBENCH_REF}", workbench_ref)
        .replace("{HUB}", hub)
    )

    wf_path = ws / ".github" / "workflows" / "publish-dashboard.yml"
    sh_path = ws / "scripts" / "publish_dashboard.sh"
    for p in (wf_path, sh_path):
        if p.exists() and not args.force:
            print(f"error: {p.relative_to(ws)} already exists (use --force to overwrite)",
                  file=sys.stderr)
            return 2
    wf_path.parent.mkdir(parents=True, exist_ok=True)
    sh_path.parent.mkdir(parents=True, exist_ok=True)

    wf_path.write_text(workflow_src)
    sh_path.write_text(
        _DASHBOARD_SCRIPT.replace("{BASE_PATH}", base_path)
        .replace("{PUBLISH_DIR}", publish_dir).replace("{INTERACTIVE_URL}", interactive_url)
    )
    sh_path.chmod(sh_path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    print(f"✓ wrote {wf_path.relative_to(ws)}")
    print(f"✓ wrote {sh_path.relative_to(ws)}")
    print(f"  base-path={base_path!r}  interactive-url={interactive_url}")
    print("\nNext:")
    print("  1. commit + push to main (or: gh workflow run publish-dashboard.yml)")
    print("  2. enable GitHub Pages for the repo with source = gh-pages branch")
    if domain:
        print(f"  3. point DNS at GitHub Pages: a wildcard CNAME *.{domain.split('.', 1)[-1]}"
              f" → {org}.github.io covers every workspace subdomain (DNS-only / grey cloud)")
        print(f"  4. read-only workbench lands at {served_url}")
    else:
        print(f"  3. dashboard lands at {served_url}")
    return 0


def cmd_scaffold_workspace(args: argparse.Namespace) -> int:
    """Scaffold a new process-bigraph workspace (bootstrap — runs before any
    server exists). Wraps ``discovery_engine.integration.scaffold`` (Phase 2.1i rewire-
    first: the plugin still owns the scaffold payload; only the caller — the
    ``/viva-workspace`` skill — moves from ``python -m discovery_engine.integration.scaffold``
    to this ``vwb`` verb. The module move is 2.1k)."""
    try:
        from discovery_engine.integration import scaffold
    except ImportError as e:  # noqa: BLE001
        print(f"error: workspace scaffolding requires viva_superpowers: {e}", file=sys.stderr)
        return 1

    target = Path(args.target).resolve()
    try:
        if args.in_place:
            ws = scaffold.scaffold_workspace_in_place(
                workspace_root=target,
                workspace_name=args.name,
                template_source=args.source,
                branch=args.branch,
                package_path=args.package,
            )
        else:
            ws = scaffold.scaffold_workspace(target, args.name, source=args.source)
    except Exception as e:  # noqa: BLE001
        print(f"error: scaffold failed: {e}", file=sys.stderr)
        return 1
    print(str(ws))
    return 0


def cmd_publish_runner(args: argparse.Namespace) -> int:
    """Emit a workspace-agnostic live-runner artifact bundle for a workspace.

    Writes ``index.html`` (the generalised runner page), ``capabilities.json``,
    ``db-schema.md`` and ``catalog.json`` (the seed catalog derived from the
    workspace) into ``--out``. The page is backed by the artifact database:
    visitors queue runs, a connected Claude session drains the queue through the
    viva-local connector. Generalises the LV-specific Claude-Science prototype."""
    workspace = Path(args.workspace).resolve()
    if not (workspace / "workspace.yaml").is_file():
        print(f"ERROR: not a workspace (no workspace.yaml): {workspace}", file=sys.stderr)
        return 2
    from vivarium_workbench.lib.publish_runner import build_runner_bundle

    try:
        summary = build_runner_bundle(workspace, Path(args.out))
    except Exception as e:  # noqa: BLE001
        print(f"error: publish-runner failed: {e}", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


def cmd_new_plugin(args: argparse.Namespace) -> int:
    """Scaffold a runnable workbench-plugin skeleton (a new repo's worth of files)."""
    from vivarium_workbench.plugins.scaffold import scaffold_plugin

    dest = Path(args.dest) if args.dest else Path.cwd() / f"viva-{args.name}"
    try:
        root = scaffold_plugin(dest, args.name)
    except (ValueError, FileExistsError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    pkg = "viva_" + args.name.replace("-", "_")
    print(f"scaffolded plugin {args.name!r} at {root}")
    print(f"  cd {root} && pip install -e \".[dev]\" && pytest")
    print(f"  then add `plugins: [{args.name}]` to a workspace's workspace.yaml")
    print(f"  edit {pkg}/api.py (routes) and {pkg}/static/panel.js (panel); see docs/plugins.md")
    return 0


def cmd_plugins(args: argparse.Namespace) -> int:
    """List discovered (installed) plugins and whether each is enabled for a workspace."""
    from vivarium_workbench.plugins import plugin_status

    ws = Path(args.workspace).resolve() if args.workspace else None
    rows = plugin_status(ws)
    if getattr(args, "json", False):
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("no plugins discovered. Scaffold one with `vwb new-plugin <name>` (see docs/plugins.md).")
        return 0
    for r in rows:
        if not r["installed"]:
            note = "enabled but NOT installed"
        elif r["enabled"]:
            note = "enabled"
        else:
            note = "installed (off)"
        api = f"api v{r['api_version']}" if r["api_version"] is not None else "api v?"
        print(f"  {r['name']:<24} {note:<26} {api}")
    return 0


def cmd_catalog_add(args: argparse.Namespace) -> int:
    """Register a workspace in ``~/.pbg/workspaces.json`` so it appears in the
    dashboard's workspace switcher (idempotent). Wraps
    ``discovery_engine.integration.workspace_catalog.add`` — the same call ``vwb serve``
    already makes on boot (Phase 2.1i rewire-first)."""
    try:
        from discovery_engine.integration import workspace_catalog
    except ImportError as e:  # noqa: BLE001
        print(f"error: catalog registration requires viva_superpowers: {e}", file=sys.stderr)
        return 1

    try:
        entry = workspace_catalog.add(args.path, name=args.name, package=args.package)
    except ValueError as e:  # not a workspace (no workspace.yaml)
        print(f"error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001
        print(f"error: catalog add failed: {e}", file=sys.stderr)
        return 1
    print(json.dumps(entry, indent=2, default=str))
    return 0


def cmd_scaffold_investigation(args: argparse.Namespace) -> int:
    """Scaffold an investigation + one skeleton study per composite generator
    (the ``investigation-from-wrapper`` bootstrap). Wraps
    ``discovery_engine.integration.scaffold.scaffold_investigation_from_wrapper`` (Phase
    2.1k step 0 — completes the ``/viva:model`` rewire; the plugin still owns
    the scaffold payload, only the caller moves)."""
    try:
        from discovery_engine.integration import scaffold
    except ImportError as e:  # noqa: BLE001
        print(f"error: investigation scaffolding requires viva_superpowers: {e}", file=sys.stderr)
        return 1

    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"error: not a workspace (no workspace.yaml): {ws}", file=sys.stderr)
        return 2
    generators = [s.strip() for s in (args.studies or "").split(",") if s.strip()]
    if not generators:
        print("error: --studies requires at least one composite generator id", file=sys.stderr)
        return 2
    try:
        # viva-superpowers' scaffold_investigation_from_wrapper prints `wrote: <path>`
        # progress lines to stdout. This verb's stdout is a machine-readable JSON
        # contract (the /viva:model skill parses it), so route the scaffold's own
        # chatter to stderr — keep it visible to humans, off the JSON channel.
        import contextlib
        with contextlib.redirect_stdout(sys.stderr):
            result = scaffold.scaffold_investigation_from_wrapper(
                ws, args.name, generators,
                investigation_slug=args.investigation_slug, force=args.force,
            )
    except Exception as e:  # noqa: BLE001
        print(f"error: investigation scaffold failed: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, default=str))
    return 0


def cmd_scaffold_module(args: argparse.Namespace) -> int:
    """Scaffold a minimal GRADEABLE study for one composite generator — resolves
    the composite's emitted observables and writes behavior_tests that grade them
    (``derived_scalar`` + ``min_gt 0``), never the ``field: TBD`` placeholder.
    Wraps ``discovery_engine.integration.scaffold.scaffold_module``; the
    single-module counterpart to ``scaffold-investigation``'s sweep."""
    try:
        from discovery_engine.integration import scaffold
    except ImportError as e:  # noqa: BLE001
        print(f"error: module scaffolding requires discovery_engine: {e}", file=sys.stderr)
        return 1

    ws = Path(args.workspace).resolve()
    if not (ws / "workspace.yaml").is_file():
        print(f"error: not a workspace (no workspace.yaml): {ws}", file=sys.stderr)
        return 2
    try:
        import contextlib
        with contextlib.redirect_stdout(sys.stderr):
            result = scaffold.scaffold_module(
                ws, args.composite, slug=args.slug, force=args.force,
            )
    except Exception as e:  # noqa: BLE001
        print(f"error: module scaffold failed: {e}", file=sys.stderr)
        return 1
    if not result.get("gradeable"):
        print(
            f"warning: no observables resolved for {args.composite!r}; "
            "the study carries the field:TBD placeholder (fill it in).",
            file=sys.stderr,
        )
    print(json.dumps(result, indent=2, default=str))
    return 0


# ---------------------------------------------------------------------------
# Dashboard server lifecycle (Phase 2.1j) — the detached-serve + status/stop/
# open/restart verbs that replace viva_superpowers.workbench (the plugin's
# server manager). All state lives at <ws>/.pbg/server/{server-info,server.pid}
# — exactly what foreground ``vwb serve`` already writes, and what every skill
# reads for the dashboard URL.
# ---------------------------------------------------------------------------

def _server_dir(ws: Path) -> Path:
    return ws / ".pbg" / "server"


def _read_server_info(ws: Path) -> dict | None:
    try:
        return json.loads((_server_dir(ws) / "server-info").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _server_pid(ws: Path) -> int | None:
    info = _read_server_info(ws)
    if info and info.get("pid"):
        try:
            return int(info["pid"])
        except (TypeError, ValueError):
            pass
    try:
        return int((_server_dir(ws) / "server.pid").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None

# C.M. 261014: Process checking updated to use psutil so that it will
# work on Windows as well as Unix type systems.
def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        return psutil.pid_exists(int(pid))
    except (OSError, ValueError):
        return False


def _http_ok(url: str, timeout: float = 1.0) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 (loopback)
            return 200 <= getattr(r, "status", 200) < 500
    except Exception:  # noqa: BLE001
        return False


def _open_browser(url: str) -> None:
    import webbrowser
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass


def cmd_preview(args: argparse.Namespace) -> int:
    """Build a read-only bundle of the workspace and serve it locally, so the
    PUBLISHED read-only experience can be eyeballed with no publish → PR → hub
    rebuild round-trip. It's the exact static snapshot a visitor to
    vivaworkbench.org sees (no live backend). With ``--hub`` it also builds the
    hub shell and opens the workspace THROUGH it (``/app/?data=…``), to preview
    the real vivaworkbench.org/app rendering (where provenance loads from
    ``snapshot.json``). ``--no-serve`` just builds and prints the output dir."""
    import http.server
    import socketserver
    import tempfile
    import urllib.parse
    from vivarium_workbench import publish

    workspace = Path(args.workspace).resolve()
    if not (workspace / "workspace.yaml").is_file():
        print(f"ERROR: not a workspace (no workspace.yaml): {workspace}", file=sys.stderr)
        return 2

    out = Path(args.out).resolve() if getattr(args, "out", None) else Path(
        tempfile.mkdtemp(prefix="vwb-preview-"))
    bundle = out / "bundle"
    print(f"Building read-only bundle → {bundle} …", file=sys.stderr)
    publish.build_bundle(workspace, bundle, base_path="/bundle")
    if getattr(args, "hub", False):
        print(f"Building hub shell → {out / 'app'} …", file=sys.stderr)
        publish.build_shell(out / "app", base_path="/app")

    if getattr(args, "no_serve", False):
        print(str(out))
        return 0

    host = args.host
    port = args.port or _pick_free_port()
    out_str = str(out)

    class _Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=out_str, **kw)

        def log_message(self, *a):  # keep the console quiet
            pass

    class _Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    if getattr(args, "hub", False):
        data_url = f"http://{host}:{port}/bundle"
        open_path = "/app/?data=" + urllib.parse.quote(data_url, safe="")
    else:
        open_path = "/bundle/"
    url = f"http://{host}:{port}{open_path}"

    httpd = _Server((host, port), _Handler)
    print(f"\nPreviewing the published workbench (read-only snapshot) at:\n  {url}\n"
          "Ctrl-C to stop.", file=sys.stderr)
    if not getattr(args, "no_open", False):
        _open_browser(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    finally:
        httpd.server_close()
    return 0


def _clear_server_state(ws: Path) -> None:
    for name in ("server-info", "server.pid"):
        try:
            (_server_dir(ws) / name).unlink()
        except FileNotFoundError:
            pass


def _serve_detached(workspace: Path, args: argparse.Namespace) -> int:
    """Launch ``vwb serve`` in the background, wait until it reports ready, and
    print the URL. Adopts an already-running server for the workspace."""
    server_dir = _server_dir(workspace)
    server_dir.mkdir(parents=True, exist_ok=True)

    existing = _read_server_info(workspace)
    if existing and existing.get("url") and _pid_alive(_server_pid(workspace)) \
            and _http_ok(existing["url"]):
        print(f"Dashboard already running: {existing['url']}")
        if getattr(args, "open", False):
            _open_browser(_investigation_url(existing["url"], getattr(args, "investigation", None)))
        return 0

    _clear_server_state(workspace)
    port = args.port or _pick_free_port()
    log_file = server_dir / "server.log"

    cmd = [sys.executable, "-m", "vivarium_workbench.cli", "serve",
           "--workspace", str(workspace), "--port", str(port)]
    if getattr(args, "host", None):
        cmd += ["--host", args.host]
    if getattr(args, "base_path", ""):
        cmd += ["--base-path", args.base_path]
    for h in getattr(args, "allowed_host", None) or []:
        cmd += ["--allowed-host", h]
    for o in getattr(args, "hub_origin", None) or []:
        cmd += ["--hub-origin", o]
    if getattr(args, "backend_base_url", None):
        cmd += ["--backend-base-url", args.backend_base_url]
    if getattr(args, "no_chat", False):
        cmd += ["--no-chat"]
    if getattr(args, "idle_timeout", None) is not None:
        cmd += ["--idle-timeout", str(args.idle_timeout)]

    with open(log_file, "wb") as log:
        proc = subprocess.Popen(  # noqa: S603
            cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True, cwd=str(workspace),
        )

    url = None
    for _ in range(400):  # ~40s (a cold workspace render + uvicorn boot is slow)
        if not _pid_alive(proc.pid):
            print(f"error: dashboard exited during startup — see {log_file}", file=sys.stderr)
            return 1
        info = _read_server_info(workspace)
        if info and info.get("url") and _http_ok(info["url"]):
            url = info["url"]
            break
        time.sleep(0.1)

    if not url:
        info = _read_server_info(workspace)
        url = (info or {}).get("url") or f"http://127.0.0.1:{port}"
        print(f"warning: dashboard did not report ready in time — check {log_file}",
              file=sys.stderr)

    print(f"Dashboard: {url}  (detached, pid {proc.pid})")
    if getattr(args, "open", False):
        _open_browser(_investigation_url(url, getattr(args, "investigation", None)))
    return 0


def _investigation_url(base_url: str, investigation: str | None) -> str:
    """Deep-link URL that opens the dashboard focused on an investigation.

    The SPA routes to an investigation via a ``?investigation=<slug>`` query
    param (read client-side with ``URLSearchParams.get('investigation')``), NOT
    a ``/investigations/<slug>`` path. There is no such server route, so a path
    URL 404s and the browser shows a blank page.
    """
    if not investigation:
        return base_url
    from urllib.parse import quote

    return base_url.rstrip("/") + "/?investigation=" + quote(investigation, safe="")


def cmd_server_status(args: argparse.Namespace) -> int:
    """Report the dashboard server's state for a workspace."""
    ws = Path(args.workspace).resolve()
    info = _read_server_info(ws)
    if not info:
        print(json.dumps({"state": "stopped"}))
        return 0
    pid = _server_pid(ws)
    url = info.get("url", "")
    alive = _pid_alive(pid)
    reachable = _http_ok(url) if url else False
    state = "running" if (alive and reachable) else "stale"
    print(json.dumps({"state": state, "url": url, "pid": pid, "reachable": reachable}, indent=2))
    return 0


def cmd_server_stop(args: argparse.Namespace) -> int:
    """Stop the dashboard server for a workspace + clear its state."""
    ws = Path(args.workspace).resolve()
    pid = _server_pid(ws)
    if not pid or not _pid_alive(pid):
        _clear_server_state(ws)
        print("not running")
        return 0
    import signal as _signal
    try:
        os.kill(int(pid), _signal.SIGTERM)
    except OSError as e:
        print(f"error: could not stop pid {pid}: {e}", file=sys.stderr)
        return 1
    for _ in range(50):  # ~5s
        if not _pid_alive(pid):
            break
        time.sleep(0.1)
    _clear_server_state(ws)
    print(f"stopped (pid {pid})")
    return 0


def cmd_server_open(args: argparse.Namespace) -> int:
    """Open the running dashboard in a browser (optionally at an investigation)."""
    ws = Path(args.workspace).resolve()
    info = _read_server_info(ws)
    if not info or not info.get("url"):
        print("error: dashboard not running (no server-info). Run `vwb serve --detach` first.",
              file=sys.stderr)
        return 1
    _open_browser(_investigation_url(info["url"], getattr(args, "investigation", None)))
    print(info["url"])
    return 0


def cmd_server_restart(args: argparse.Namespace) -> int:
    """Stop the dashboard server (if running) then start it detached."""
    # Refuse an unclaimed provider alias BEFORE stopping the running server (step P4b2): cmd_serve would refuse it
    # anyway, and the operator would be left with no server at all.
    from vivarium_workbench.lib.backend_config import BackendConfigError
    from vivarium_workbench.lib.backends import config as backend_cfg
    try:
        backend_cfg.check_unclaimed_backend_env()
    except BackendConfigError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except ImportError as e:  # an installed but broken backend plugin: say so, never a bare traceback
        print(f"ERROR: the backend plugin failed to load: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    cmd_server_stop(args)
    args.detach = True
    return cmd_serve(args)


def _shrink_loom_png(raw: bytes, max_width: int, colors: int) -> bytes:
    """Downscale + palette-quantize a captured loom PNG so the saved image (and the
    self-contained report that inlines it as base64) stays small. Loom diagrams are
    line art with few colours, so a max-width cap + palette quantise cuts the PNG
    ~10x with no visible loss. Best-effort: returns the original bytes if Pillow is
    unavailable or anything fails. ``max_width`` <= 0 disables the downscale;
    ``colors`` <= 0 keeps full colour."""
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        if max_width and im.width > max_width:
            h = round(im.height * max_width / im.width)
            im = im.resize((max_width, h), Image.LANCZOS)
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        if colors and colors > 0:
            im = im.quantize(colors=colors, method=Image.FASTOCTREE)
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        return buf.getvalue() or raw
    except Exception:  # noqa: BLE001 — never let image-shrinking break the bake
        return raw


def cmd_render_loom(args: argparse.Namespace) -> int:
    """Render each study's baseline composite bigraph-loom to a PNG.

    Drives the running dashboard's loom (its ``__loomExportPng`` export hook) with
    a headless browser and saves ``studies/<slug>/viz/model-loom.png`` — the
    self-contained investigation report then shows it in the Model section offline
    (no live server), rasterised so a heavy composite's loom stays ~0.3 MB instead
    of a multi-MB vector SVG.
    """
    import base64
    from urllib.parse import quote

    from viva_core.workspace_paths import WorkspacePaths

    ws = Path(args.workspace).resolve()
    info = _read_server_info(ws)
    url = (info or {}).get("url", "").rstrip("/")
    if not url or not _http_ok(url):
        print("render-loom needs a running dashboard. Start one first:\n"
              "  vivarium-workbench serve --workspace . --detach", file=sys.stderr)
        return 1

    wp = WorkspacePaths.load(ws)
    jobs: list[tuple[str, str, str | None]] = []
    for sd in sorted(wp.studies.iterdir()):
        sf = sd / "study.yaml"
        if not sf.is_file():
            continue
        if args.study and sd.name != args.study:
            continue
        spec = yaml.safe_load(sf.read_text(encoding="utf-8")) or {}
        # Read the composite from either schema shape (v4 conditions.baseline or
        # the legacy top-level baseline list) — v4 studies otherwise bake nothing.
        from vivarium_workbench.lib.investigation_report import _baseline_composite_id
        comp = _baseline_composite_id(spec)
        # Per-study render intent, declared under `loom:` in study.yaml, so ONE
        # bare `render-loom` pass (which is exactly what the test suite calls)
        # reproduces each study's intended figure — no CLI flags to remember, and
        # the intent is persisted + version-controlled instead of living in shell
        # history. The matching CLI flag still overrides it for the whole pass.
        #   loom:
        #     style: minimal        # ?style=  (the original mechanism)
        #     layout: hierarchy     # --layout / ?layout=
        #     figure: true          # --figure / ?figure=1
        #     compact: true         # --compact / ?compact=1
        loom_cfg = spec.get("loom") if isinstance(spec.get("loom"), dict) else {}
        loom_cfg = loom_cfg or {}
        opts = {
            "style": getattr(args, "style", None) or loom_cfg.get("style"),
            "layout": getattr(args, "layout", None) or loom_cfg.get("layout"),
            # Semantic-detail floor for the process cards (ports / types / config
            # / contract / full). `contract` surfaces each process's description,
            # governing equation(s) and symbol legend in the saved figure — the
            # rich "model card". Unset = the live ports tier (name + typed ports).
            "detail": getattr(args, "detail", None) or loom_cfg.get("detail"),
            # store_true CLI flags force the option ON for every study; absent,
            # the per-study loom.<key> decides. (There's no CLI way to force OFF
            # a study that opts in — same one-way precedence as --style.)
            "figure": bool(getattr(args, "figure", False)) or bool(loom_cfg.get("figure", False)),
            "compact": bool(getattr(args, "compact", False)) or bool(loom_cfg.get("compact", False)),
        }
        if comp:
            jobs.append((sd.name, comp, opts))
    if not jobs:
        print("no studies with a baseline composite found")
        return 0

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("render-loom needs Playwright:\n"
              "  pip install vivarium-workbench\n"
              "  python -m playwright install chromium", file=sys.stderr)
        return 1

    from vivarium_workbench.lib.investigation_report import (
        _ensure_chromium_installed,
        _is_missing_chromium,
    )

    def _launch(pw):
        try:
            return pw.chromium.launch()
        except Exception as exc:  # noqa: BLE001
            # Chromium is a one-time download separate from the pip package;
            # provision it on first use so the default export self-heals.
            if _is_missing_chromium(exc) and _ensure_chromium_installed():
                return pw.chromium.launch()
            raise

    ok = 0
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_page(
            viewport={"width": int(args.width), "height": int(args.height)},
            device_scale_factor=float(args.device_scale))
        for slug, comp, opts in jobs:
            out = wp.study_dir(slug) / "viz" / "model-loom.png"
            loom_url = (f"{url}/bigraph-loom/?id={quote(comp)}"
                        "&tabs=explore,document&nopersist=1")
            # Render style (--style / loom.style), e.g. ?style=minimal.
            if opts["style"]:
                loom_url += f"&style={quote(str(opts['style']))}"
            # --fresh-layout: ignore any committed default view / saved positions
            # and lay the graph out from scratch with the current layout engine
            # (use after a renderer/layout change so figures aren't pinned to
            # stale saved positions). CLI-only — a re-layout escape hatch, not a
            # persistent per-study intent.
            if getattr(args, "fresh_layout", False):
                loom_url += "&fresh=1"
            # Layout engine (--layout / loom.layout). 'hierarchy' (compact 2-D
            # packing) reads best for a multi-process composite in print — a
            # roughly-square grid instead of one long horizontal strip.
            if opts["layout"]:
                loom_url += f"&layout={quote(str(opts['layout']))}"
            # --hide-address: drop the "local:Foo" registry address from each
            # process card. CLI-only — --figure already implies it.
            if getattr(args, "hide_address", False):
                loom_url += "&address=off"
            # Compact (--compact / loom.compact): print preset for BUSY
            # multi-process composites — narrow cards, drop config/symbols/address
            # so name+equation lead, and pack the grid tight to fit a page.
            if opts["compact"]:
                loom_url += "&compact=1"
            # Figure (--figure / loom.figure): clean print figure — drop the
            # process address, keeping names / types / equation / config / wires.
            if opts["figure"]:
                loom_url += "&figure=1"
            # Detail floor (--detail / loom.detail): pin how much of each process
            # card renders. `contract` is the rich model card (description +
            # governing equations + symbol legend + config). The layout reserves
            # the card's real footprint at this detail, so stores don't overlap.
            if opts["detail"]:
                loom_url += f"&detail={quote(str(opts['detail']))}"
            try:
                page.goto(loom_url, wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_selector(".react-flow__node", timeout=40_000)
                page.wait_for_timeout(int(args.settle_ms))
                data = page.evaluate(
                    "async () => { const f = window.__loomExportPng;"
                    " return f ? await f() : null; }")
                if not data or not data.startswith("data:image/png"):
                    raise RuntimeError("__loomExportPng returned null")
                out.parent.mkdir(parents=True, exist_ok=True)
                raw = base64.b64decode(data.split(",", 1)[1])
                out.write_bytes(_shrink_loom_png(raw, int(args.max_width), int(args.colors)))
                print(f"  OK   {slug}  ({out.stat().st_size // 1024} KB)")
                ok += 1
            except Exception as exc:  # noqa: BLE001
                print(f"  FAIL {slug}: {exc}", file=sys.stderr)
        browser.close()
    print(f"{ok}/{len(jobs)} loom images rendered → studies/<slug>/viz/model-loom.png")
    return 0 if ok == len(jobs) else 1


#: Subcommands that can dispatch to, or look runs up on, a remote backend: they refuse a process configured for two
#: (``backends.config.check_config``) or asking for hosted workers no provider supplies. The others do not
#: dispatch or look up runs (a few may still read the configured URL for a hosted env worker, unchanged), so a stale
#: alias in the shell must not stop them. A provider's subcommands say which they are (``Command.uses_backend``, see
#: :func:`_backend_commands`). ``tests/test_backends_startup.py`` requires every subcommand to be in exactly one set.
BACKEND_COMMANDS = frozenset({"serve", "server-restart", "run", "rerun", "run-composite"})
NO_BACKEND_COMMANDS = frozenset({
    "add-dashboard", "audit", "catalog-add", "compose-entry", "doctor", "freeze", "gen-readme", "logs", "migrate-artifacts",
    "local", "mcp", "migrate-fields", "migrate-investigations", "migrate-studies", "new-plugin", "plugins",
    "prepare-investigation", "preview", "publish-runner", "render-loom", "render-viz", "report", "reproduce", "runs",
    "scaffold-investigation", "scaffold-module", "scaffold-workspace", "server-open", "server-status", "server-stop", "smoke",
    "status", "sync", "test-contracts", "update", "warm-catalog", "workspace-trust",
})


def _provider_commands() -> "tuple[Command, ...]":
    """The active providers' subcommands (step P2 CLI). A provider that fails to load costs only its own subcommands,
    with a warning: it must not take ``doctor``, ``migrate-*`` or ``gen-readme`` down with it. (When the provider
    itself is broken, the backend commands still refuse to start: ``check_worker_config`` asks the providers again.
    A broken ``cli()`` alone costs only the subcommands.)"""
    from vivarium_workbench.lib.backends import provider as _provider

    try:
        return tuple(c for p in _provider.providers() for c in p.cli())
    except Exception as e:  # noqa: BLE001 - see docstring
        print(f"warning: the backend provider's subcommands failed to load ({type(e).__name__}: {e}); they are unavailable",
              file=sys.stderr)
        return ()


def _backend_commands(commands: "Sequence[Command]") -> "frozenset[str]":
    """:data:`BACKEND_COMMANDS` plus the provider subcommands that reach a backend (``Command.uses_backend``)."""
    return BACKEND_COMMANDS | {c.name for c in commands if c.uses_backend}


#: Appended to argparse's "invalid choice" when no provider added subcommands (providers off, the plugin absent, or
#: a provider that failed to load): the command asked for may be a provider's. It names no command (step P3 C1).
NO_PROVIDER_HINT = "provider subcommands are unavailable: no backend provider is active"


class _Parser(argparse.ArgumentParser):
    """``argparse.ArgumentParser`` that adds :data:`NO_PROVIDER_HINT` to an unknown subcommand's error when no
    provider subcommands were added."""

    no_provider_hint = False

    def error(self, message: str):  # type: ignore[override]
        if self.no_provider_hint and "invalid choice" in message:
            message = f"{message}\n({NO_PROVIDER_HINT})"
        super().error(message)


def _build_parser(commands: "Sequence[Command] | None" = None) -> argparse.ArgumentParser:
    """The CLI parser; ``commands`` are the providers' subcommands (default: :func:`_provider_commands`)."""
    if commands is None:
        commands = _provider_commands()
    parser = _Parser(prog="vivarium-workbench")
    parser.no_provider_hint = not commands
    from vivarium_workbench import __version__
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="Serve the dashboard for a workspace")
    p_serve.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_serve.add_argument("--port", type=int, default=0, help="Port (default: pick a free port)")
    p_serve.add_argument(
        "--host", default="127.0.0.1",
        help="Bind host (default 127.0.0.1; pass 0.0.0.0 to expose outside this machine, e.g. when running in a container)",
    )
    p_serve.add_argument(
        "--base-path", default="",
        help="Serve under a URL path prefix (e.g. /workbench) for hosting behind a "
             "shared reverse proxy / ALB. Default empty = serve at root.",
    )
    p_serve.add_argument(
        "--enable-run-command", action="store_true",
        help="Let VivaChat's Claude Code provider ask to run read-only inspection commands (ls, cat, grep, find, "
             "read-only git ...) in a trusted workspace, each after you approve it on a card (sets "
             "VIVARIUM_WORKBENCH_ENABLE_RUN_COMMAND=1). Off by default; local servers only, never on a hosted "
             "deployment. See docs/ai-chat.md.",
    )
    p_serve.add_argument(
        "--trust-proxy", action="store_true",
        help="Trust X-Forwarded-Host for the CSRF same-origin check "
             "(sets VIVARIUM_WORKBENCH_TRUST_PROXY=1). Only enable behind a "
             "reverse proxy you control (e.g. an ALB/SSM tunnel) — do NOT "
             "enable for direct/loopback serving.",
    )
    p_serve.add_argument(
        "--allowed-origin", action="append", metavar="ORIGIN",
        help="Declare a browser-facing Origin (scheme + host[:port], e.g. "
             "http://localhost:8080) that is always allowed for POST/DELETE, "
             "even when the proxy rewrites Host and omits X-Forwarded-Host "
             "(sets VIVARIUM_WORKBENCH_ALLOWED_ORIGINS). Repeatable. Use behind "
             "a proxy you control — an ALB terminating a /workbench subpath.",
    )
    p_serve.add_argument(
        "--no-chat", action="store_true",
        help="Switch the built-in AI chat off (sets VIVARIUM_WORKBENCH_CHAT=0). The chat is on by default only "
             "for a loopback, un-proxied bind; set VIVARIUM_WORKBENCH_CHAT=1 to enable it elsewhere.",
    )
    p_serve.add_argument(
        "--allowed-host", action="append", metavar="HOST",
        help="Add a Host name (no port) that a loopback-bound server accepts besides localhost / "
             "127.0.0.1 / [::1] — for a tunnel or port-forward that keeps its public Host "
             "(sets VIVARIUM_WORKBENCH_ALLOWED_HOSTS). Repeatable. Without it such requests get 400.",
    )
    p_serve.add_argument(
        "--hub-origin", action="append", metavar="ORIGIN",
        help="Allow this absolute origin (e.g. https://vivaworkbench.org) to READ this server "
             "cross-origin, so the hosted hub frontend can render your running workspace "
             "(open vivaworkbench.org/app/?api=http://localhost:<port>). Read-only: writes stay "
             "same-origin. Repeatable; sets VIVARIUM_WORKBENCH_HUB_ORIGINS. Off by default.",
    )
    p_serve.add_argument(
        "--backend-base-url", default=None, metavar="URL",
        help="Base URL of the compute backend that runs, tracks and returns this workspace's "
             "simulations. Sets VIVARIUM_WORKBENCH_BACKEND_BASE_URL; a backend provider "
             "setting that names a different URL is refused at start-up. The UI and chat stay local. "
             "Credentials in the URL are refused.",
    )
    p_serve.add_argument(
        "--detach", action="store_true",
        help="Launch the dashboard in the background (writes .pbg/server/server-info, "
             "prints the URL, and returns) instead of running in the foreground.",
    )
    p_serve.add_argument(
        "--idle-timeout", type=float, default=None, metavar="MINUTES",
        help="Self-shutdown after this many minutes with no HTTP requests, so a detached "
             "server does not linger after everyone stops using it (sets/overrides "
             "VIVARIUM_WORKBENCH_IDLE_TIMEOUT). 0 disables. Default: a loopback local server "
             "reaps itself after ~90 min idle; a 0.0.0.0 / --base-path deployment stays up "
             "unless you set this explicitly.",
    )
    p_serve.add_argument("--open", action="store_true",
                         help="Open the dashboard in a browser after it is ready (with --detach).")
    p_serve.add_argument("--investigation", default=None, metavar="SLUG",
                         help="With --open, open the dashboard at this investigation.")
    p_serve.set_defaults(func=cmd_serve)

    p_preview = sub.add_parser(
        "preview",
        help="Build a read-only bundle of the workspace and serve it locally — eyeball the "
             "PUBLISHED read-only view (or, with --hub, the vivaworkbench.org hub rendering) "
             "without a publish → PR → hub-rebuild round-trip")
    p_preview.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_preview.add_argument("--out", default=None, help="Output dir for the bundle (default: a temp dir)")
    p_preview.add_argument("--port", type=int, default=0, help="Port (default: pick a free port)")
    p_preview.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    p_preview.add_argument(
        "--hub", action="store_true",
        help="Also build the vivaworkbench.org hub shell and open the workspace THROUGH it "
             "(/app/?data=…), to preview the exact hub rendering (provenance via snapshot.json).")
    p_preview.add_argument("--no-open", action="store_true", help="Don't open a browser")
    p_preview.add_argument("--no-serve", action="store_true",
                           help="Build the bundle only; print the output dir and exit (for CI/scripts)")
    p_preview.set_defaults(func=cmd_preview)

    p_doctor = sub.add_parser(
        "doctor", help="Check framework-dependency health (stale process-bigraph / viva-superpowers)")
    p_doctor.add_argument(
        "--workspace", default=None,
        help="also check the workspace's composite packages import (catches a stale venv after a sim-split)")
    p_doctor.set_defaults(func=cmd_doctor)

    p_test_contracts = sub.add_parser(
        "test-contracts",
        help="Contract-test every process in a workspace (CI gate); exit 1 if any fails")
    p_test_contracts.add_argument(
        "--workspace", default=".", help="workspace dir (default: .)")
    p_test_contracts.add_argument(
        "--min-completeness", type=float, default=0.0,
        help="floor on each process's typed-port fraction (default 0.0 — pass on type-conformance)")
    p_test_contracts.add_argument(
        "--json", default=None, help="also write the full report to this JSON path")
    p_test_contracts.set_defaults(func=cmd_test_contracts)

    p_update = sub.add_parser(
        "update",
        help="Pull the editable framework clones (from `local init --dev`) to the newest @main — no reinstall")
    p_update.add_argument(
        "--dry-run", action="store_true", help="Show what would be pulled; do nothing")
    p_update.set_defaults(func=cmd_update)

    p_trust = sub.add_parser(
        "workspace-trust",
        help="List the workspaces trusted to run VivaChat commands, or revoke one (stored in your config folder)")
    trust_what = p_trust.add_mutually_exclusive_group(required=True)
    trust_what.add_argument("--list", action="store_true", help="Show every trusted workspace")
    trust_what.add_argument("--revoke", metavar="PATH", help="Stop trusting the workspace at PATH")
    p_trust.set_defaults(func=cmd_workspace_trust)

    p_warm = sub.add_parser(
        "warm-catalog",
        help="Pre-build the Registry + Composites on-disk catalog cache for a "
             "workspace (run at image-build time so a cold pod never pays the "
             "multi-minute process-package import walk)",
    )
    p_warm.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_warm.set_defaults(func=cmd_warm_catalog)

    p_smoke = sub.add_parser(
        "smoke",
        help="<1-min local sanity check: server + env worker + a tiny run "
             "(hermetic scaffold by default; --workspace = non-mutating subset)")
    p_smoke.add_argument("--workspace", default=None,
                         help="Check a REAL workspace (server + env-worker only; "
                              "no run is written). Default: hermetic temp workspace.")
    p_smoke.set_defaults(func=cmd_smoke)

    # mcp — a local MCP server over a workspace (offline backup to hosted viva-mcp)
    p_mcp = sub.add_parser(
        "mcp",
        help="Serve a local MCP (stdio) over a workspace, or 'mcp call <tool> k=v' "
             "to invoke one tool in-process — the offline backup to the hosted "
             "viva-mcp connector (serving needs the 'mcp' extra; 'call' does not)")
    p_mcp.add_argument("action", nargs="?", choices=["serve", "call"], default="serve",
                       help="serve (default) the stdio MCP, or make a one-shot "
                            "'call <tool> key=value ...'")
    p_mcp.add_argument("tool", nargs="?",
                       help="with 'call': the tool to invoke (omit to list the tools)")
    p_mcp.add_argument("params", nargs="*",
                       help="with 'call': key=value args; each value is parsed as JSON "
                            "when it parses (20→int, 1.5→float, true→bool, "
                            "'{\"a\":1}'→dict), else kept as a string")
    p_mcp.add_argument("--workspace", default=".",
                       help="Path to the workspace root (default: cwd)")
    p_mcp.add_argument("--json", dest="json_only", action="store_true",
                       help="with 'call': print compact one-line JSON")
    p_mcp.set_defaults(func=cmd_mcp)

    # local — Claude-Science local setup (bootstrap a self-contained local Vivarium)
    p_local = sub.add_parser(
        "local",
        help="Local Claude-Science setup (e.g. 'vwb local init' to bootstrap a "
             "self-contained local Vivarium)")
    local_sub = p_local.add_subparsers(dest="local_cmd", required=True)
    p_local_init = local_sub.add_parser(
        "init",
        help="From nothing to a working local run: a self-contained venv + "
             "vivarium-workbench + a starter workspace + a smoke check")
    p_local_init.add_argument(
        "--dir", default="~/claude-science/viva",
        help="Target directory (default: ~/claude-science/viva)")
    install_mode = p_local_init.add_mutually_exclusive_group()
    install_mode.add_argument(
        "--dev", action="store_true",
        help="Editable git clones of the framework trio (vivarium-workbench, "
             "viva-superpowers, discovery-engine) instead of a pinned install")
    install_mode.add_argument(
        "--pypi", action="store_true",
        help="Install the published release from PyPI instead of from git — needs no "
             "git host, so it works in a restricted sandbox (e.g. 'Run code on this "
             "computer'). Pins the version of the CLI you ran.")
    p_local_init.add_argument(
        "--ref", default="main",
        help="git ref/tag the pinned git install resolves (default: main; ignored with --pypi)")
    p_local_init.add_argument(
        "--python", default=None,
        help="Python version for the venv, e.g. 3.12 (default: uv's choice)")
    p_local_init.add_argument(
        "--vivaapi", action="store_true",
        help="Include the viva-api (SMS) backend extra")
    p_local_init.add_argument(
        "--with", dest="with_modules", default="", metavar="MODULES",
        help="Also install curated simulator modules (comma-separated keys or dist "
             "names, or 'all'), e.g. --with cpm,munk. PyPI-only, so works in any "
             "mode including the sandbox. See --list-modules.")
    p_local_init.add_argument(
        "--list-modules", action="store_true",
        help="List the curated simulator modules installable with --with, then exit")
    p_local_init.add_argument(
        "--no-smoke", dest="smoke", action="store_false",
        help="Skip the final smoke check")
    p_local_init.add_argument(
        "--dry-run", action="store_true",
        help="Print the plan without creating or installing anything")
    p_local_init.set_defaults(func=cmd_local_init)

    p_mig = sub.add_parser(
        "migrate-investigations",
        help="One-shot migration: investigations/ → studies/ (v2→v3 spec rewrite)",
    )
    p_mig.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_mig.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would change without writing anything",
    )
    p_mig.set_defaults(func=cmd_migrate_investigations)

    p_migs = sub.add_parser(
        "migrate-studies",
        help="Move nested investigations/<inv>/studies/* into the top-level studies/ registry and rewrite investigations to members: references",
    )
    p_migs.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_migs.add_argument("--dry-run", action="store_true", help="Report what would move without touching disk")
    p_migs.set_defaults(func=cmd_migrate_studies)

    p_migf = sub.add_parser(
        "migrate-fields",
        help="Rename deprecated study fields to their canonical names "
             "(schema-driven, format-preserving, conflict-guarded). "
             "Idempotent — safe to re-run.",
    )
    p_migf.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_migf.add_argument("--dry-run", action="store_true",
                        help="Report what would be renamed without touching disk")
    p_migf.set_defaults(func=cmd_migrate_fields)

    p_miga = sub.add_parser(
        "migrate-artifacts",
        help="Re-key the artifact store onto the current content-address "
             "formula (process-bigraph 1.7.0 whole-float narrowing). "
             "Idempotent — safe to re-run.",
    )
    p_miga.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_miga.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would move, and what would be orphaned, without touching the store",
    )
    p_miga.add_argument("--json", action="store_true", help="Emit the report as JSON")
    p_miga.set_defaults(func=cmd_migrate_artifacts)

    p_run = sub.add_parser(
        "run-composite",
        help="Execute one composite run from a run-request file (internal; "
             "spawned detached by the dashboard)",
    )
    p_run.add_argument("--request", required=True,
                       help="Path to the run-request JSON file")
    p_run.set_defaults(func=cmd_run_composite_worker)

    p_prep = sub.add_parser(
        "prepare-investigation",
        help="Run an investigation's baselines + comparison variants and render "
             "its comparatives as one coordinated generation (requires a running "
             "dashboard for the workspace)",
    )
    p_prep.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_prep.add_argument("--investigation", default=None,
                        help="Investigation slug (default: the only one present)")
    p_prep.add_argument("--study", default=None,
                        help="Prepare only this study (reuses the current generation)")
    p_prep.add_argument("--steps", type=int, default=None,
                        help="Override sim length per run (default: study params)")
    p_prep.add_argument("--render-only", action="store_true",
                        help="Skip sims; re-render comparatives from existing runs.db")
    p_prep.add_argument("--param-set", default=None,
                        help="Optional params file hashed into the generation's param_set_hash")
    p_prep.add_argument("--dashboard-url", default=None,
                        help="Override dashboard URL (default: auto-detect)")
    p_prep.set_defaults(func=cmd_prepare_investigation)

    # The providers' subcommands (step P2 CLI: the SMS provider's ``run-remote``), at the slot ``run-remote`` had.
    for c in commands:
        if c.name in sub.choices or c.name in BACKEND_COMMANDS | NO_BACKEND_COMMANDS:
            raise RuntimeError(f"provider subcommand {c.name!r} collides with a core subcommand")
        p_provided = sub.add_parser(c.name, help=c.help)
        c.configure(p_provided)
        p_provided.set_defaults(func=c.run)

    p_sync = sub.add_parser(
        "sync",
        help="Materialize an exact repo@commit workspace locally (any commit, "
             "a published workbench URL, or a manifest file)",
    )
    p_sync.add_argument(
        "manifest",
        metavar="SOURCE",
        help="one of: <repo>@<ref> (e.g. github.com/org/repo@1a2b3c4 or "
             "org/repo@main) to reproduce any commit; a published workbench URL; "
             "or a manifest JSON path/URL",
    )
    p_sync.add_argument("--dest", default=None, help="destination dir (default: ./<workspace>)")
    p_sync.add_argument("--run-post-sync", action="store_true",
                        help="run manifest-declared cache-rebuild commands (executes remote-authored commands)")
    p_sync.set_defaults(func=cmd_sync)

    # ------------------------------------------------------------------
    # User-facing: run study|investigation|composite, rerun, runs, status, logs
    # ------------------------------------------------------------------
    def _add_common(p):
        p.add_argument("--workspace", default=".")
        p.add_argument("--json", action="store_true")

    p_run_user = sub.add_parser("run", help="Run a study, investigation, or composite")
    run_sub = p_run_user.add_subparsers(dest="run_what", required=True)

    rs = run_sub.add_parser("study", help="Run a study's baseline or a variant")
    rs.add_argument("slug")
    rs.add_argument("--variant", default=None)
    rs.add_argument("--steps", type=int, default=None)
    rs.add_argument("--seed", type=int, default=None)
    rs.add_argument("--param", action="append", help="key=value (repeatable)")
    rs.add_argument("--dry-run", action="store_true")
    rs.add_argument("--detach", action="store_true")
    rs.add_argument("--server", default=None)
    _add_common(rs)
    rs.set_defaults(func=cmd_run_study)

    ri = run_sub.add_parser("investigation", help="Run all studies in an investigation")
    ri.add_argument("slug")
    ri.add_argument("--studies", default=None, help="comma-separated subset")
    ri.add_argument("--steps", type=int, default=None,
                    help="force every study to this many ticks (overrides per-study lengths)")
    ri.add_argument("--server", default=None)
    _add_common(ri)
    ri.set_defaults(func=cmd_run_investigation)

    rc = run_sub.add_parser("composite", help="Run a catalog composite for N steps")
    rc.add_argument("spec_id")
    rc.add_argument("--steps", type=int, default=5)
    rc.add_argument("--emit", default=None, help="comma-separated store paths")
    rc.add_argument("--dry-run", action="store_true")
    rc.add_argument("--detach", action="store_true")
    _add_common(rc)
    rc.set_defaults(func=cmd_run_composite)

    rp = run_sub.add_parser("process", help="Run one registry process/step once (single update)")
    rp.add_argument("address", help="registry address, e.g. pkg.processes.Foo or local:Foo")
    rp.add_argument("--config", action="append", help="config key=value (repeatable)")
    _add_common(rp)
    rp.set_defaults(func=cmd_run_process)

    p_repro = sub.add_parser(
        "reproduce",
        help="Rerun studies, regrade, and check each reproduces its recorded verdict (+ badge)")
    p_repro.add_argument(
        "slug", nargs="*",
        help="studies to reproduce (default: every study in the workspace)")
    p_repro.add_argument(
        "--investigation", default=None,
        help="reproduce an investigation's member studies instead")
    p_repro.add_argument(
        "--steps", type=int, default=None,
        help="force every rerun to this many ticks")
    p_repro.add_argument(
        "--out", default=None, help="write the full JSON report to this path")
    p_repro.add_argument(
        "--badge", default=None,
        help="write a shields.io endpoint-JSON badge to this path")
    p_repro.add_argument(
        "--strict", action="store_true",
        help="fail on any non-reproduction (changed/new), not just regressions/errors")
    _add_common(p_repro)
    p_repro.set_defaults(func=cmd_reproduce)

    pr = sub.add_parser("rerun", help="Re-run a recorded run (replays its composite + recorded params/steps)")
    pr.add_argument("run_id")
    pr.add_argument("--steps", type=int, default=None)
    pr.add_argument("--detach", action="store_true")
    _add_common(pr)
    pr.set_defaults(func=cmd_rerun)

    pl = sub.add_parser("runs", help="List a study's recorded runs")
    pl.add_argument("slug")
    _add_common(pl)
    pl.set_defaults(func=cmd_runs)

    prv = sub.add_parser("render-viz", help="Render one declared figure of a study (stamps provenance)")
    prv.add_argument("slug")
    prv.add_argument("--viz", required=True, help="visualization name")
    _add_common(prv)
    prv.set_defaults(func=cmd_render_viz)

    pst = sub.add_parser("status", help="Show one run's state + progress")
    pst.add_argument("run_id")
    _add_common(pst)
    pst.set_defaults(func=cmd_status)

    plog = sub.add_parser("logs", help="Print a run's log")
    plog.add_argument("run_id")
    plog.add_argument("--follow", action="store_true")
    _add_common(plog)
    plog.set_defaults(func=cmd_logs)

    p_genrdm = sub.add_parser(
        "gen-readme",
        help="Regenerate the workspace README's composite + investigation tables (between "
             "<!-- BEGIN/END --> markers) from the workspace itself",
    )
    p_genrdm.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_genrdm.add_argument("--check", action="store_true",
                          help="exit 1 if the README is stale instead of rewriting it (CI)")
    p_genrdm.add_argument("--readme", default=None, metavar="PATH",
                          help="README path (default: <workspace>/README.md)")
    p_genrdm.set_defaults(func=cmd_gen_readme)

    p_freeze = sub.add_parser(
        "freeze",
        help="Freeze the workspace's enumeration/resolve data into reports/ so publish is import-free",
    )
    p_freeze.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_freeze.add_argument("--check", action="store_true",
                          help="exit 1 if the frozen data is stale instead of rewriting it (CI)")
    p_freeze.set_defaults(func=cmd_freeze)

    p_report = sub.add_parser(
        "report",
        help="Print a provenance digest of recent workspace activity (runs across studies, "
             "with provenance + graded verdicts)",
    )
    p_report.add_argument("--session", action="store_true",
                          help="emit the session report (recent runs across studies); required")
    p_report.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_report.add_argument("--since", default=None, metavar="WHEN",
                          help="only runs at/after this time — an ISO date/datetime or a relative "
                               "span like 7d / 24h / 30m (unparseable values are ignored)")
    p_report.add_argument("--limit", type=int, default=None, metavar="N",
                          help="cap the number of runs reported per study (newest first)")
    p_report.add_argument("--format", choices=["md", "json"], default="md",
                          help="output format (default: md)")
    p_report.set_defaults(func=cmd_report)

    p_centry = sub.add_parser(
        "compose-entry",
        help="Print the compose-api registry entry for this workspace, derived from the workspace itself "
             "(or, with --check, how the registry's existing entry differs from it)",
    )
    p_centry.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_centry.add_argument("--level", default="listed", choices=["listed", "installable", "tested"],
                          help="the level to write (default: listed; raising it needs evidence in the PR)")
    p_centry.add_argument("--evidence", action="append", metavar="TEXT",
                          help="what supports the level, for the entry's `evidence` (repeat for several); a level above "
                               "listed needs it, because compose-api's tests refuse an entry without it")
    p_centry.add_argument("--registry", default=None, metavar="URL|FILE",
                          help="a compose-api base URL, a JSON list of entries, or manifest.yaml: reuses the id the "
                               "registry already gives this repository, and is what --check compares with")
    p_centry.add_argument("--check", action="store_true",
                          help="report how the registry's entry for this repository differs from the workspace "
                               "(needs --registry); exit 1 on an error")
    p_centry.add_argument("--json", action="store_true", help="emit the entry and findings as JSON")
    p_centry.set_defaults(func=cmd_compose_entry)

    p_newplug = sub.add_parser(
        "new-plugin",
        help="Scaffold a runnable workbench-plugin skeleton (router + panel + test + README)",
    )
    p_newplug.add_argument("name", help="url-safe plugin name, e.g. my-feature")
    p_newplug.add_argument("--dest", default=None, metavar="DIR",
                           help="target directory (default: ./viva-<name>)")
    p_newplug.set_defaults(func=cmd_new_plugin)

    p_plugins = sub.add_parser(
        "plugins",
        help="List installed plugins and whether each is enabled for a workspace",
    )
    p_plugins.add_argument("--workspace", default=".", help="workspace root (default: cwd)")
    p_plugins.add_argument("--json", action="store_true", help="emit rows as JSON")
    p_plugins.set_defaults(func=cmd_plugins)

    p_audit = sub.add_parser(
        "audit",
        help="Run the L0-L5 reproducibility audit over the workspace's studies + investigations",
    )
    p_audit.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_audit.add_argument("--json", action="store_true", help="emit the raw audit report as JSON")
    p_audit.add_argument("--html", default=None, metavar="PATH",
                         help="write a self-contained HTML audit report to PATH")
    p_audit.set_defaults(func=cmd_audit)

    p_dash = sub.add_parser(
        "add-dashboard",
        help="Scaffold a robust read-only-dashboard publish workflow into a workspace",
    )
    p_dash.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_dash.add_argument("--org", default=None, help="GitHub org (default: inferred from git remote)")
    p_dash.add_argument("--repo", default=None, help="GitHub repo name (default: inferred from git remote)")
    p_dash.add_argument("--base-path", default=None,
                        help="Pages base path (default: /<repo>/workbench); ignored with --domain")
    p_dash.add_argument("--domain", default=None,
                        help="Publish at a custom domain root served via CNAME, e.g. "
                             "<ws>.vivaworkbench.org (the per-workspace subdomain model). "
                             "Overrides --base-path.")
    p_dash.add_argument("--hub", action="store_true",
                        help="Hub mode: publish the data bundle at <repo>.vivaworkbench.org "
                             "(auto-derived domain) but redirect its index.html into the shared "
                             "always-latest frontend at vivaworkbench.org/?ws=<repo>. Implies --domain.")
    p_dash.add_argument("--interactive-url", default=None,
                        help="Link back to the source repo (default: https://github.com/<org>/<repo>)")
    p_dash.add_argument("--workbench-ref", default="main",
                        help="vivarium-workbench ref the scaffolded workflow calls (default: main)")
    p_dash.add_argument("--force", action="store_true", help="Overwrite existing files")
    p_dash.set_defaults(func=cmd_add_dashboard)

    p_scaffold = sub.add_parser(
        "scaffold-workspace",
        help="Scaffold a new process-bigraph workspace (bootstrap; runs before any server)",
    )
    p_scaffold.add_argument("--name", required=True, help="workspace name")
    p_scaffold.add_argument("--target", default=".", help="target directory (default: cwd)")
    p_scaffold.add_argument("--source", default=None,
                            help="template source (path or URL; default: viva-template)")
    p_scaffold.add_argument("--in-place", action="store_true",
                            help="promote an existing git checkout into a workspace branch")
    p_scaffold.add_argument("--branch", default=None, help="workspace branch name (--in-place)")
    p_scaffold.add_argument("--package", default=None,
                            help="workspace Python package path (--in-place)")
    p_scaffold.set_defaults(func=cmd_scaffold_workspace)

    p_prunner = sub.add_parser(
        "publish-runner",
        help="Emit a workspace-agnostic live-runner artifact page + seed catalog",
    )
    p_prunner.add_argument("--workspace", default=".", help="workspace root (default: cwd)")
    p_prunner.add_argument("--out", required=True, help="output directory for the runner bundle")
    p_prunner.set_defaults(func=cmd_publish_runner)

    p_catadd = sub.add_parser(
        "catalog-add",
        help="Register a workspace in ~/.pbg/workspaces.json (dashboard switcher; idempotent)",
    )
    p_catadd.add_argument("--path", default=".", help="workspace root (default: cwd)")
    p_catadd.add_argument("--name", default=None, help="display name (default: from workspace.yaml)")
    p_catadd.add_argument("--package", default=None, help="workspace package path")
    p_catadd.set_defaults(func=cmd_catalog_add)

    p_scaffinv = sub.add_parser(
        "scaffold-investigation",
        help="Scaffold an investigation + one skeleton study per composite generator",
    )
    p_scaffinv.add_argument("--name", required=True, help="Investigation name (derives slug + title)")
    p_scaffinv.add_argument("--studies", required=True,
                            help="Comma-separated composite generator ids "
                                 "(e.g. 'pkg.composites.a.a_baseline,pkg.composites.b.b_baseline')")
    p_scaffinv.add_argument("--workspace", default=".", help="Workspace root (default: cwd)")
    p_scaffinv.add_argument("--investigation-slug", dest="investigation_slug", default=None,
                            help="Directory slug (default: kebab-cased --name)")
    p_scaffinv.add_argument("--force", action="store_true", help="Overwrite existing files")
    p_scaffinv.set_defaults(func=cmd_scaffold_investigation)

    p_scaffmod = sub.add_parser(
        "scaffold-module",
        help="Scaffold a minimal gradeable study for one composite generator",
    )
    p_scaffmod.add_argument("composite",
                            help="Composite generator id (e.g. pkg.composites.m.my_model)")
    p_scaffmod.add_argument("--workspace", default=".", help="Workspace root (default: cwd)")
    p_scaffmod.add_argument("--slug", default=None,
                            help="Study slug (default: derived from the composite id)")
    p_scaffmod.add_argument("--force", action="store_true", help="Overwrite an existing study.yaml")
    p_scaffmod.set_defaults(func=cmd_scaffold_module)

    p_sstat = sub.add_parser("server-status", help="Report the dashboard server's state for a workspace")
    p_sstat.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_sstat.set_defaults(func=cmd_server_status)

    p_sstop = sub.add_parser("server-stop", help="Stop the dashboard server + clear its state")
    p_sstop.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_sstop.set_defaults(func=cmd_server_stop)

    p_sopen = sub.add_parser("server-open", help="Open the running dashboard in a browser")
    p_sopen.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_sopen.add_argument("--investigation", default=None, metavar="SLUG",
                         help="Open the dashboard at this investigation")
    p_sopen.set_defaults(func=cmd_server_open)

    p_srestart = sub.add_parser("server-restart", help="Stop then start the dashboard server (detached)")
    p_srestart.add_argument("--workspace", default=".", help="Path to workspace root (default: cwd)")
    p_srestart.add_argument("--port", type=int, default=0, help="Port (default: pick a free port)")
    p_srestart.add_argument("--host", default="127.0.0.1", help="Bind host (default 127.0.0.1)")
    p_srestart.add_argument("--base-path", default="", help="URL path prefix (default: root)")
    p_srestart.set_defaults(func=cmd_server_restart)

    p_render_loom = sub.add_parser(
        "render-loom",
        help="Render each study's composite bigraph-loom to studies/<slug>/viz/"
             "model-loom.png for the report Model section (needs a running server)")
    p_render_loom.add_argument("--workspace", default=".", help="Workspace root (default: cwd)")
    p_render_loom.add_argument("--study", default=None, help="Only this study slug")
    p_render_loom.add_argument("--settle-ms", type=int, default=4000,
                               help="Wait after layout before capture (default 4000)")
    p_render_loom.add_argument("--device-scale", type=float, default=2.0,
                               help="Device scale factor for the capture (default 2.0; "
                                    "use 1.0 for a ~4x smaller PNG, 1.5 for ~2x smaller)")
    p_render_loom.add_argument("--width", type=int, default=1600,
                               help="Capture viewport width in CSS px (default 1600)")
    p_render_loom.add_argument("--height", type=int, default=1000,
                               help="Capture viewport height in CSS px (default 1000)")
    p_render_loom.add_argument("--max-width", type=int, default=1600,
                               help="Downscale the saved PNG to at most this width in px "
                                    "(default 1600; 0 = keep the loom's full resolution). "
                                    "Keeps the self-contained report small.")
    p_render_loom.add_argument("--colors", type=int, default=128,
                               help="Palette-quantize the saved PNG to this many colours "
                                    "(default 128; 0 = full colour). Loom diagrams are line "
                                    "art, so this cuts PNG size ~10x with no visible loss.")
    p_render_loom.add_argument("--fresh-layout", action="store_true",
                               help="Ignore any committed default view / saved positions and "
                                    "lay the graph out from scratch with the current layout "
                                    "engine. Use after a renderer/layout change so figures "
                                    "reflect the new layout instead of stale saved positions.")
    p_render_loom.add_argument("--layout", default=None,
                               choices=["hierarchy", "flow-down", "tree-grid", "flow-right"],
                               help="Force a layout engine (with --fresh-layout). 'hierarchy' "
                                    "= compact 2-D packing (a roughly-square grid, best for a "
                                    "multi-process composite in print); 'flow-down' = the tree; "
                                    "'tree-grid' = tree with processes in a grid; 'flow-right' "
                                    "= left→right DAG.")
    p_render_loom.add_argument("--hide-address", action="store_true",
                               help="Hide the 'local:Foo' registry address on each process card "
                                    "(clutter in a print figure).")
    p_render_loom.add_argument("--figure", action="store_true",
                               help="Clean print figure: hide the per-port reads/writes direction "
                                    "words, the store 'N read · M write' counts, and the process "
                                    "address — keeping names, types, equation, config, and wires. "
                                    "Implies --hide-address.")
    p_render_loom.add_argument("--compact", action="store_true",
                               help="Print preset for busy multi-process composites: narrow "
                                    "cards, drop config/symbols/address so name + governing "
                                    "equation lead, and pack the grid tight so the whole figure "
                                    "fits a book page legibly. Best with --layout hierarchy.")
    p_render_loom.add_argument("--detail", default=None,
                               choices=["ports", "types", "config", "contract", "full"],
                               help="Pin the process-card detail floor for ALL studies "
                                    "(overrides each study.yaml `loom.detail`). 'contract' is the "
                                    "rich model card: description + governing equation(s) + symbol "
                                    "legend + config, with the layout reserving the card's real "
                                    "footprint. Normally set per study via `loom: {detail: contract}`.")
    p_render_loom.add_argument("--style", default=None,
                               help="Force a render style for ALL studies (overrides each "
                                    "study.yaml `loom.style`). 'minimal' = a stripped "
                                    "bigraph-grammar figure: store + process NAMES and directed "
                                    "teal-read / gold-write wires only, everything else hidden. "
                                    "Normally set per study via `loom: {style: minimal}`.")
    p_render_loom.set_defaults(func=cmd_render_loom)

    return parser


def main(argv: list[str] | None = None) -> int:
    commands = _provider_commands()
    parser = _build_parser(commands)
    args = parser.parse_args(argv)
    from viva_core.errors import APIError
    from vivarium_workbench.lib.backend_config import BackendConfigError
    from vivarium_workbench.lib.backends import config as backend_cfg

    if args.cmd in _backend_commands(commands):
        try:
            # serve's --backend-base-url replaces the named env var for that process, so it is the one compared
            backend_cfg.check_config(getattr(args, "backend_base_url", None))
            # Hosted env workers asked for but no provider supplies them (step P2): refuse, never run Local. serve
            # checks in cmd_serve / serve_fastapi instead, once per process (after logging is set up).
            if args.cmd != "serve":
                from vivarium_workbench.lib.env_worker_launcher import check_worker_config
                check_worker_config()
        except BackendConfigError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 2
        except ImportError as e:  # an installed but broken backend plugin: say so, never a bare traceback
            print(f"ERROR: the backend plugin failed to load: {type(e).__name__}: {e}", file=sys.stderr)
            return 2

    try:
        return args.func(args)
    except APIError as e:  # a refusal the routes answer with its own status (502: the backend named for this run is down)
        _emit(e.to_body(), getattr(args, "json", False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
