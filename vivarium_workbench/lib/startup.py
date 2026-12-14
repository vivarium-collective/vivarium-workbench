"""Uvicorn boot path for ``dashboard serve`` — the FastAPI entrypoint.

This replaces the retired stdlib HTTP server (``server.serve``). It reproduces
the side effects ``server.serve`` performed before accepting requests, then runs
the FastAPI app (``api.app:app``) under uvicorn:

* (no ``os.chdir`` and no ``sys.path.insert(workspace)`` — both are single-
  workspace process globals that would corrupt concurrent different-workspace
  sessions; per-session compute + every in-process workspace import now runs in
  the env worker, on the workspace's own ``sys.path``/cwd, and HTTP-process file
  access resolves through an explicit per-request ``ws_root``);
* register the active workspace root (the FastAPI ``get_workspace`` dependency
  reads it via ``active_workspace`` → ``_root``) and mirror it into the
  ``VIVARIUM_WORKBENCH_WORKSPACE`` env var;
* reconcile composite runs left ``running`` by a previous crash/restart;
* write ``.pbg/server/server-info`` so tests/tools can detect readiness.

No dependency on ``vivarium_workbench.server``.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional


class _BasePathStripMiddleware:
    """Serve the app under a URL prefix when the upstream proxy forwards the
    FULL path (does NOT strip it) — e.g. an AWS ALB path rule ``/workbench/*``.

    Strips ``base_path`` from the front of the request path for route matching
    and records it as ``root_path`` (for URL generation). Requests that do NOT
    carry the prefix pass through unchanged — the ``/health`` target-group check
    and ``/bigraph-loom/*`` (which the ALB routes to this service *unprefixed*).
    Lifespan and other non-HTTP scopes pass straight through.
    """

    def __init__(self, app, base_path: str):
        self.app = app
        self.base_path = base_path

    async def __call__(self, scope, receive, send):
        bp = self.base_path
        if bp and scope.get("type") in ("http", "websocket"):
            path = scope.get("path", "")
            if path == bp or path.startswith(bp + "/"):
                scope = dict(scope)
                scope["path"] = path[len(bp):] or "/"
                scope["root_path"] = bp
        await self.app(scope, receive, send)


# A stop waits this long for open requests before cancelling them. Without a limit uvicorn waits for ever, and an
# open Claude Code approval (a request held open for the user, lib/claude_mcp.py) would keep a Ctrl-C from ever finishing.
GRACEFUL_SHUTDOWN_S = 10


def serve_fastapi(workspace: Path, port: int, host: str = "127.0.0.1", base_path: str = "",
                  idle_timeout_minutes: Optional[float] = None) -> int:
    """Boot the FastAPI dashboard app under uvicorn against ``workspace``.

    ``host`` defaults to loopback; pass ``0.0.0.0`` to bind every interface
    (required inside a container whose published port must be reachable).
    Blocks until the server stops; returns 0 on clean shutdown.
    """
    workspace = Path(workspace).resolve()

    # One remote backend per process (docs/backend-adapters.md step 1c). cli.main and cmd_serve check first; this
    # covers a caller that set the environment directly and boots the app without them.
    from vivarium_workbench.lib.backend_config import BackendConfigError
    from vivarium_workbench.lib.backends import config as backend_cfg

    try:
        backend_cfg.check_config()
        # A provider alias (or the pinned-run switch) set while no provider is installed to read it: refuse, an
        # install built without the plugin (step P4b2). Server start-up only: run children and env workers inherit it.
        backend_cfg.check_unclaimed_backend_env()
    except BackendConfigError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except ImportError as e:  # an installed but broken backend plugin: say so, never a bare traceback
        print(f"ERROR: the backend plugin failed to load: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    # With providers turned off (VIVARIUM_WORKBENCH_BACKEND_PROVIDERS=none) a set alias is ignored; say so (step P3
    # C1; P4b2 keeps the warning for this explicit choice).
    for var in backend_cfg.stray_backend_env():
        print(f"warning: {var} is set but no backend provider is active; it is ignored", file=sys.stderr)
    note = backend_cfg.no_providers_note()
    if note:
        print(note)

    # Configure structured logging so the access-log middleware actually emits.
    # basicConfig is a no-op if the root logger is already configured.
    import logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    # Hosted env workers asked for (ENV_WORKER_PROXY_BASE / _ADVERTISE_HOST) but no backend provider supplies them:
    # refuse to start rather than run them as local subprocesses (docs/backend-adapters.md step P2). After
    # basicConfig, so the launcher's "env workers: PROXY ..." line is logged. No network call.
    from vivarium_workbench.lib.env_worker_launcher import check_worker_config

    try:
        check_worker_config()
    except BackendConfigError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    except ImportError as e:  # an installed but broken backend plugin: say so, never a bare traceback
        print(f"ERROR: the backend plugin failed to load: {type(e).__name__}: {e}", file=sys.stderr)
        return 2

    # Surface stale framework deps at startup. A stale process-bigraph (no
    # `artifacts`) or viva-superpowers (no test_audit/loop_state) otherwise fails
    # opaquely — the server subprocess crashes on boot, or the Assurance
    # Audit/Build tabs render blank "unavailable" — with no hint the fix is a
    # dependency refresh. Best-effort: never blocks or raises.
    # dep_doctor now includes the bigraph-loom bundle check, so a missing loom
    # bundle surfaces here too (one source of truth for both `doctor` and the
    # startup warnings).
    try:
        from vivarium_workbench.lib import dep_doctor
        for _w in dep_doctor.warn_lines():
            logging.getLogger("vivarium_workbench").warning(_w)
    except Exception:  # noqa: BLE001
        pass

    # Surface the remote backend config at startup so a fresh operator (or Chris
    # trying "switch to remote") sees immediately whether the endpoint is reachable.
    # Only probe when a backend is configured (named, or an active provider's own
    # setting: backends.config.backend_configured) — a local-only user hasn't opted
    # into remote and shouldn't pay a probe delay. Best-effort: never blocks/raises.
    if backend_cfg.backend_configured():
        # A backend named with --backend-base-url: say which dispatch route its
        # capabilities give this workspace (best-effort; never blocks or raises).
        try:
            from vivarium_workbench.lib.server_capabilities import explicit_backend_profile
            _p = explicit_backend_profile()
            if _p is not None and _p["reachable"]:
                if _p["dispatch"] == "compose-api":
                    print(f"backend dispatch: compose-api (server v{_p['version']})")
                else:
                    print(f"backend dispatch: {_p['dispatch']} (server v{_p['version']}; "
                          f"capabilities: {', '.join(_p['capabilities']) or 'none advertised'})")
            elif _p is not None:
                print(f"backend dispatch: UNREACHABLE ({_p['error']}); a run is refused, never started locally, "
                      "until it answers", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            print(f"warning: backend capability check failed: {e}", file=sys.stderr)

        try:
            from vivarium_workbench.lib.workspace_deps_views import remote_health
            _h = remote_health()
            if _h["reachable"]:
                print(f"remote backend: {_h['base_url']} — reachable ✓ (v{_h['version']})")
            else:
                print(
                    f"remote backend: {_h['base_url']} — UNREACHABLE ✗ "
                    f'("switch to remote" unavailable until the endpoint is up)',
                    file=sys.stderr,
                )
        except Exception as e:  # noqa: BLE001
            print(f"warning: remote backend health check failed: {e}", file=sys.stderr)

        # Start the RemoteLink circuit-breaker probe so a wedged tunnel is
        # detected in the background (~3s probe every 30s) and every remote-backend
        # call site fails fast instead of burning its 91.5s timeout budget. Opt-in:
        # only when the remote endpoint is configured (this branch), so tests and
        # the CLI never spawn the thread. Best-effort; never blocks/raises.
        # The breaker and its target are core config (step P2): the configured URL, the one it always probed.
        try:
            from vivarium_workbench.lib import backend_config
            _base = backend_cfg.configured_base_url()
            if _base:
                backend_config.start_probe(_base)
        except Exception as e:  # noqa: BLE001
            print(f"warning: remote-link probe failed to start: {e}", file=sys.stderr)

    # No `os.chdir(workspace)` and no `sys.path.insert(workspace)`: both are
    # single-workspace process globals that would corrupt concurrent different-
    # workspace sessions (audit risk #5). Neither is needed anymore:
    #   * cwd — every subprocess sets its own (composite_subprocess, the env worker)
    #     or targets the repo cwd-independently (`git -C`, global gh); all
    #     HTTP-process file access resolves through an explicit ws_root (the
    #     per-request ContextVar in `_root`).
    #   * sys.path — no `/api/*` request path imports the workspace's own package
    #     into this process anymore. Every read path that used to (registry/report
    #     snapshot, re-export grids, viz preview, data-source providers, analysis
    #     viewers) now runs in the per-session env worker, on the workspace's own
    #     sys.path. The remaining in-process *compute* paths (composite state/
    #     resolve/mutations) self-insert ws_root right before their import, so they
    #     do not depend on a boot-time global — a follow-on can move them to the
    #     worker too for full sys.modules isolation.

    from vivarium_workbench.lib._root import set_workspace_root
    set_workspace_root(workspace)
    from vivarium_workbench.lib.local_executor import bind_local_executor
    bind_local_executor()
    os.environ["VIVARIUM_WORKBENCH_WORKSPACE"] = str(workspace)

    from vivarium_workbench.lib.workspace_paths import WorkspacePaths
    pbg = WorkspacePaths.load(workspace).pbg

    # Populate the workspace's import-time registries (analyses, composite
    # generators) in THIS server process by importing its build_core and building
    # a core once. The run subprocess already does this via <pkg>.core.build_core;
    # without it here, an analysis that only registers on import of the workspace
    # package (e.g. a Simularium analysis' ANALYSIS_REGISTRY entry) shows up as
    # "not in registry" in the Analyses tab even though the run writes its output.
    # Best-effort — never blocks boot.
    try:
        from vivarium_workbench.lib.workspace_paths import add_ws_to_sys_path as _add_ws
        _add_ws(workspace)
        _pkg = WorkspacePaths.load(workspace).package
        _pkg_name = _pkg.name if _pkg else ""
        if _pkg_name:
            import importlib
            _core_mod = importlib.import_module(f"{_pkg_name}.core")
            if hasattr(_core_mod, "build_core"):
                _core_mod.build_core()
    except Exception as e:  # noqa: BLE001
        print("warning: workspace build_core import failed at startup "
              f"(analyses may show 'not in registry'): {e}", file=sys.stderr)

    # Repair runs left 'running' by a previous crash/restart — never block boot.
    try:
        from vivarium_workbench.lib.run_registry import reconcile_stale_runs
        n = reconcile_stale_runs(pbg / "composite-runs.db", workspace=workspace)
        if n:
            print(f"reconciled {n} stale composite run(s) on startup")
    except Exception as e:  # noqa: BLE001
        print(f"warning: run reconcile failed: {e}", file=sys.stderr)

    # Backfill source provenance (repo + commit) onto legacy manifest-less run
    # rows so the Runs table's Source column is populated for existing runs —
    # idempotent, best-effort, never blocks boot.
    try:
        from vivarium_workbench.lib.simulations_index import backfill_source_provenance
        n = backfill_source_provenance(workspace)
        if n:
            print(f"backfilled source provenance on {n} run row(s)")
    except Exception as e:  # noqa: BLE001
        print(f"warning: source-provenance backfill failed: {e}", file=sys.stderr)

    # Pre-warm AND keep warm the heavy catalog caches OFF the request path.
    #
    # On a large venv (RENCI: ~99 installed process packages) the first
    # registry_catalog / composites_full call in a fresh env-worker forces the
    # full process-module import walk — minutes, not the ~8s of a small workspace.
    # Paid inline on a request that a 180s ingress fronts, that is a guaranteed 504
    # (the Processes/Composites tabs come back empty). Two things fix it here:
    #   1. Pre-warm: the first pass below pays that cold build in THIS daemon
    #      thread, so the first real request hits an already-warm worker (~ms).
    #   2. Keep warm: looping at an interval below the pool's idle-TTL keeps the
    #      pooled worker alive, so a later request never finds a cold worker and
    #      re-pays the walk. (The pool now gives catalog-class methods a long
    #      socket timeout — env_worker_routing.is_catalog_class — so the cold build
    #      completes instead of being killed at 60s and respawned cold.)
    # Best-effort; daemon thread, never blocks boot.
    try:
        import threading
        import time as _time

        def _keep_warm():
            try:
                interval = int(os.environ.get("VIVARIUM_WORKBENCH_KEEP_WARM_INTERVAL", "600"))
            except (TypeError, ValueError):
                interval = 600
            while True:
                # bypass_cache=True forces a real worker call each cycle so the
                # pooled worker is kept alive (not just the HTTP cache refreshed).
                try:
                    from vivarium_workbench.lib.registry import build_registry
                    build_registry(workspace, bypass_cache=True)
                except Exception:
                    pass
                try:
                    from vivarium_workbench.lib.composites_query import composites_via_subprocess
                    composites_via_subprocess(workspace, bypass_cache=True)
                except Exception:
                    pass
                if interval <= 0:
                    return  # single pre-warm, no keep-alive loop
                _time.sleep(interval)

        threading.Thread(target=_keep_warm, daemon=True, name="cache-warmer").start()
    except Exception as e:  # noqa: BLE001
        print(f"warning: cache warm failed to start: {e}", file=sys.stderr)

    # Readiness file (parity with the retired stdlib server).
    advertise_host = "127.0.0.1" if host == "0.0.0.0" else host
    try:
        info_dir = pbg / "server"
        info_dir.mkdir(parents=True, exist_ok=True)
        (info_dir / "server-info").write_text(json.dumps({
            "port": port,
            "host": advertise_host,
            "bind_host": host,
            "url": f"http://{advertise_host}:{port}",
            "pid": os.getpid(),
            "screen_dir": str(info_dir / "content"),
            "state_dir": str(info_dir / "state"),
        }), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print(f"warning: writing server-info failed: {e}", file=sys.stderr)

    import uvicorn
    from vivarium_workbench.api.app import app

    # Record the CONFIGURED prefix on the app so routes reached *unprefixed* can
    # still resolve it. The middleware only sets a per-request ``root_path`` when
    # it actually strips the prefix — but the ALB routes ``/bigraph-loom/*`` to
    # this service unprefixed, so that path has no ``root_path``. The loom asset
    # route needs the prefix there to inject its base-path shim (its bundle calls
    # a root-absolute ``/api/...`` that would otherwise be routed to sms-api).
    app.state.base_path = base_path
    # Where the server is bound decides where LLM keys may live (lib/ai_auth.storage_mode).
    app.state.bind_host = host
    app.state.bind_port = port        # Claude Code reaches the app's own MCP endpoint here (lib/claude_mcp.py)
    # The chat is on by default only when the server is private to this machine (VIVARIUM_WORKBENCH_CHAT overrides).
    from vivarium_workbench.lib import ai_auth, csrf
    ai_auth.configure_default(ai_auth.default_enabled_for_bind(
        host, proxied=bool(base_path or csrf.is_trust_proxy_via_env(os.environ) or csrf.allowed_origins_via_env(os.environ))))

    # Under a base path the ALB forwards the FULL /workbench/... path (no strip),
    # so wrap the app to strip the prefix for route matching AND record it as the
    # per-request root_path (which index_shell reads to base-path the render).
    # The middleware is the SOLE source of root_path — do NOT also set it on
    # uvicorn, or the access log double-counts the prefix. No-op when empty.
    served = _BasePathStripMiddleware(app, base_path) if base_path else app

    # Run the app object (not an import string) so it shares this process's
    # already-registered workspace root; disables reload, which is correct for
    # the served entrypoint.
    #
    # proxy_headers/forwarded_allow_ips: honor X-Forwarded-* when present so the
    # ASGI scope reflects the real client scheme/host behind the ALB/SSM tunnel.
    # (Not the CSRF fix — an AWS ALB omits X-Forwarded-Host, so the allowlist is
    # what actually admits the browser origin; this just keeps request metadata
    # honest for logging and any forwarded-aware code.)
    # Self-shutdown: an ephemeral loopback server reaps itself once nobody is
    # using it, so detached servers stop piling up across sessions. A
    # non-loopback / base-path (container/ALB) bind stays up unless asked for
    # explicitly.
    #   - default (loopback): TAB-PRESENCE gating — stays up while any browser
    #     tab is open (even backgrounded/frozen), reaps when all tabs close or a
    #     crashed tab stops pinging. The SPA drives it via /api/tab/{ping,close};
    #     a backgrounded tab is no longer falsely reaped for not polling.
    #   - explicit --idle-timeout / VIVARIUM_WORKBENCH_IDLE_TIMEOUT: the original
    #     fixed-window timer, reset by the request middleware (_idle_activity_mw).
    #   - 0, or a deployment bind: never self-reap.
    from vivarium_workbench.lib import idle_shutdown
    _log = logging.getLogger("vivarium_workbench")
    idle_mode = idle_shutdown.resolve_idle_mode(idle_timeout_minutes, host=host, base_path=base_path)
    if idle_mode.kind == "tab":
        _log.info(
            "idle self-shutdown armed: tab-presence gated — stays up while a "
            "dashboard tab is open; reaps ~%.0f min after the last tab closes "
            "(--idle-timeout 0 or VIVARIUM_WORKBENCH_IDLE_TIMEOUT=0 to disable)",
            idle_shutdown.TAB_CLOSED_GRACE_MINUTES,
        )
        idle_shutdown.start_tab_watchdog()
    elif idle_mode.kind == "time":
        _log.info(
            "idle self-shutdown armed: graceful exit after %.0f min with no requests "
            "(--idle-timeout 0 or VIVARIUM_WORKBENCH_IDLE_TIMEOUT=0 to disable)",
            idle_mode.seconds / 60.0,
        )
        idle_shutdown.start_idle_watchdog(idle_mode.seconds)

    uvicorn.run(
        served, host=host, port=port, log_level="info",
        proxy_headers=True, forwarded_allow_ips="*",
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
    )
    return 0
