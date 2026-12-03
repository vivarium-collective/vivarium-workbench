"""Idle self-shutdown for a locally-served workbench.

A detached ``vivarium-workbench serve`` is designed to outlive the shell that
launched it, so the browser dashboard keeps working after the skill/session that
started it returns. The cost is that nothing ever reaps it: across many sessions
these detached servers accumulate and leak gigabytes of RAM (and occasionally
spin a core at 100%).

This module lets a server reap *itself* once nobody is using it. Two strategies:

**Tab-presence gating (the loopback default).** The browser SPA registers each
open tab (``tab_ping``) and deregisters it on close (``tab_close`` via a
``navigator.sendBeacon`` on ``pagehide``). A server with ANY open tab stays up —
*including a backgrounded or frozen tab*, because presence is tracked by an
explicit open/close signal, not by whether a throttled background timer happens
to fire. This fixes the long-standing failure where a dashboard the user was
still viewing got reaped after 90 min because a backgrounded tab stopped polling.
A tab that crashed without sending ``tab_close`` is caught by a heartbeat-gap
fallback: if no tab has pinged for ``TAB_HEARTBEAT_GAP_MINUTES``, the server is
treated as abandoned regardless of the stale open-set. When every tab has closed
cleanly, the server reaps after a short ``TAB_CLOSED_GRACE_MINUTES`` (so a reload
or a quick reopen keeps the same server).

**Fixed idle window (opt-in, back-compat).** An explicit ``--idle-timeout`` /
``VIVARIUM_WORKBENCH_IDLE_TIMEOUT`` still arms the original time-based watchdog:
any HTTP request stamps a "last activity" time and the server exits after that
many minutes with no requests. ``0`` disables all self-shutdown.

**Loopback-only by default.** A server bound to ``0.0.0.0`` or served behind a
base path is a long-lived deployment (container / ALB), not an ephemeral local
session, so neither strategy applies there unless asked for explicitly.

The decision logic (:func:`should_shutdown`, :func:`should_shutdown_tabs`,
:func:`resolve_idle_seconds`, :func:`resolve_idle_mode`) is pure and unit-tested;
the threads and signal plumbing are thin wrappers over it.
"""
from __future__ import annotations

import os
import signal
import threading
import time
from typing import Callable, Mapping, NamedTuple, Optional, Set

# ── Fixed-window idle (opt-in via --idle-timeout / env) ──────────────────────
# The local default idle window, in minutes. Only used when a fixed window is
# explicitly requested; the zero-config loopback default is now tab-presence
# gated (see below), not this timer.
DEFAULT_IDLE_MINUTES = 90.0

# ── Tab-presence gating (the zero-config loopback default) ───────────────────
# After the last tab closes cleanly, wait this long before reaping — long enough
# that a page reload or a quick reopen keeps the same server, short enough that a
# genuinely-closed dashboard is cleaned up promptly.
TAB_CLOSED_GRACE_MINUTES = 3.0

# If NO open tab has pinged for this long, treat the server as abandoned even if
# the open-set is non-empty (a tab that crashed/was killed without sending its
# close beacon leaves a ghost entry). Generous enough that a lightly-throttled
# background tab — which still pings on the order of once a minute — never trips
# it; only a fully-frozen or dead tab does.
TAB_HEARTBEAT_GAP_MINUTES = 15.0

# How often the watchdog wakes to check (seconds). Coarse on purpose — this is a
# janitor, not a deadline.
_CHECK_INTERVAL_S = 30.0

_ENV_VAR = "VIVARIUM_WORKBENCH_IDLE_TIMEOUT"  # minutes; "0" disables

_lock = threading.Lock()
_last_activity = time.monotonic()

# Tab-presence state (process-global; all sessions of this server share it).
_tabs_lock = threading.Lock()
_open_tabs: Set[str] = set()
_last_tab_ping = time.monotonic()


# ── Fixed-window idle API (unchanged; back-compat) ───────────────────────────

def touch() -> None:
    """Record that a request just arrived (called from the request middleware)."""
    global _last_activity
    with _lock:
        _last_activity = time.monotonic()


def seconds_idle(now: Optional[float] = None) -> float:
    """Seconds since the last :func:`touch` (monotonic clock)."""
    with _lock:
        last = _last_activity
    return (time.monotonic() if now is None else now) - last


def should_shutdown(last_activity: float, now: float, limit_s: float) -> bool:
    """Pure decision: has the server been idle for at least ``limit_s`` seconds?

    ``limit_s <= 0`` disables idle shutdown (always ``False``).
    """
    if limit_s <= 0:
        return False
    return (now - last_activity) >= limit_s


def resolve_idle_seconds(
    arg_minutes: Optional[float],
    *,
    host: str,
    base_path: str,
    env: Optional[Mapping[str, str]] = None,
) -> float:
    """Resolve the fixed idle window in **seconds** from arg > env > zero-config.

    - An explicit ``arg_minutes`` (CLI ``--idle-timeout``) always wins; ``0``
      disables.
    - Else the ``VIVARIUM_WORKBENCH_IDLE_TIMEOUT`` env var (minutes; ``0``
      disables) applies.
    - Else the zero-config default (:data:`DEFAULT_IDLE_MINUTES`) applies **only**
      to an ephemeral loopback server; a non-loopback bind or a base path
      (container / proxied deployment) stays up forever (``0.0``).

    Kept for the explicit opt-in path and back-compat. The zero-config loopback
    default now uses tab-presence gating — see :func:`resolve_idle_mode`.
    """
    env = os.environ if env is None else env

    if arg_minutes is not None:
        return max(0.0, float(arg_minutes) * 60.0)

    raw = env.get(_ENV_VAR)
    if raw is not None and raw.strip() != "":
        try:
            return max(0.0, float(raw) * 60.0)
        except ValueError:
            pass  # malformed env → fall through to the default

    if _is_loopback(host) and not base_path:
        return DEFAULT_IDLE_MINUTES * 60.0
    return 0.0


# ── Idle-mode resolution (routes default → tab gating, explicit → time) ──────

class IdleMode(NamedTuple):
    """How a server should self-reap. ``kind`` ∈ {"tab", "time", "off"}.

    - ``"tab"``  — tab-presence gating (the zero-config loopback default).
    - ``"time"`` — fixed idle window; ``seconds`` is the window.
    - ``"off"``  — never self-reap (deployments, or an explicit ``0``).
    """
    kind: str
    seconds: float


def resolve_idle_mode(
    arg_minutes: Optional[float],
    *,
    host: str,
    base_path: str,
    env: Optional[Mapping[str, str]] = None,
) -> IdleMode:
    """Pick the self-shutdown strategy.

    An explicit ``--idle-timeout`` / env opt-in keeps the original fixed-window
    timer (``time``), so existing deployments that set it are unchanged; ``0``
    there means ``off``. With neither set, an ephemeral loopback server uses
    tab-presence gating (``tab``); a non-loopback / base-path deployment stays
    up (``off``).
    """
    env = os.environ if env is None else env

    if arg_minutes is not None:
        secs = max(0.0, float(arg_minutes) * 60.0)
        return IdleMode("time", secs) if secs > 0 else IdleMode("off", 0.0)

    raw = env.get(_ENV_VAR)
    if raw is not None and raw.strip() != "":
        try:
            secs = max(0.0, float(raw) * 60.0)
            return IdleMode("time", secs) if secs > 0 else IdleMode("off", 0.0)
        except ValueError:
            pass  # malformed env → fall through to the zero-config default

    if _is_loopback(host) and not base_path:
        return IdleMode("tab", 0.0)
    return IdleMode("off", 0.0)


def _is_loopback(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1", "")


# ── Tab-presence API ─────────────────────────────────────────────────────────

def tab_ping(tab_id: str, now: Optional[float] = None) -> None:
    """Register (or refresh) an open browser tab. Idempotent.

    Called when a tab loads and on every heartbeat from the SPA. Records the tab
    in the open-set and stamps the last-ping time (the heartbeat-gap clock).
    """
    global _last_tab_ping
    t = time.monotonic() if now is None else now
    with _tabs_lock:
        _open_tabs.add(tab_id)
        _last_tab_ping = t


def tab_close(tab_id: str, now: Optional[float] = None) -> None:
    """Deregister a tab (its ``pagehide`` beacon). Idempotent.

    Removing the tab may drop the open count to zero, which starts the
    closed-grace countdown; the last-ping time is advanced so the grace is timed
    from the close, not from the tab's final heartbeat.
    """
    global _last_tab_ping
    t = time.monotonic() if now is None else now
    with _tabs_lock:
        _open_tabs.discard(tab_id)
        _last_tab_ping = t


def open_tab_count() -> int:
    """Number of tabs currently registered as open."""
    with _tabs_lock:
        return len(_open_tabs)


def seconds_since_tab_ping(now: Optional[float] = None) -> float:
    """Seconds since any tab last pinged (monotonic clock)."""
    with _tabs_lock:
        last = _last_tab_ping
    return (time.monotonic() if now is None else now) - last


def should_shutdown_tabs(
    open_count: int,
    seconds_since_ping: float,
    *,
    closed_grace_s: float,
    heartbeat_gap_s: float,
) -> bool:
    """Pure decision for tab-presence gating.

    Reap when either:
    - every tab has closed (``open_count == 0``) and the closed-grace has
      elapsed since the last close/ping, OR
    - no tab has pinged for ``heartbeat_gap_s`` (a ghost open-set left by a tab
      that crashed without sending its close beacon).

    A server with an open, still-pinging tab (``open_count > 0`` and a recent
    ping) always stays up. ``heartbeat_gap_s <= 0`` disables (always ``False``).
    """
    if heartbeat_gap_s <= 0:
        return False
    if seconds_since_ping >= heartbeat_gap_s:
        return True
    if open_count <= 0:
        return seconds_since_ping >= closed_grace_s
    return False


# ── Watchdog plumbing ────────────────────────────────────────────────────────

def _default_on_idle() -> None:
    """Graceful shutdown: SIGTERM ourselves so uvicorn drains and ``atexit``
    unregisters the server from the running-server registry + pid file."""
    os.kill(os.getpid(), signal.SIGTERM)


def start_idle_watchdog(
    limit_s: float,
    *,
    on_idle: Optional[Callable[[], None]] = None,
    check_interval_s: float = _CHECK_INTERVAL_S,
) -> Optional[threading.Thread]:
    """Start a daemon thread that fires ``on_idle`` once the server has been idle
    for ``limit_s`` seconds (fixed-window strategy). No-op (returns ``None``)
    when ``limit_s <= 0``.

    The default ``on_idle`` sends ``SIGTERM`` to this process, which uvicorn
    turns into a graceful shutdown.
    """
    if limit_s <= 0:
        return None

    touch()  # arm from "now" so a freshly booted, as-yet-unvisited server gets a full window
    action = on_idle or _default_on_idle

    def _run() -> None:
        while True:
            time.sleep(check_interval_s)
            if should_shutdown(_last_activity_ts(), time.monotonic(), limit_s):
                action()
                return

    thread = threading.Thread(target=_run, name="workbench-idle-watchdog", daemon=True)
    thread.start()
    return thread


def start_tab_watchdog(
    *,
    on_idle: Optional[Callable[[], None]] = None,
    closed_grace_s: float = TAB_CLOSED_GRACE_MINUTES * 60.0,
    heartbeat_gap_s: float = TAB_HEARTBEAT_GAP_MINUTES * 60.0,
    check_interval_s: float = _CHECK_INTERVAL_S,
) -> Optional[threading.Thread]:
    """Start a daemon thread that reaps the server once no tab is present
    (tab-presence strategy). No-op (returns ``None``) when ``heartbeat_gap_s <= 0``.

    Arms the heartbeat clock from "now" so a freshly booted server that is never
    visited still reaps after the window (via the heartbeat gap), rather than
    living forever.
    """
    if heartbeat_gap_s <= 0:
        return None

    global _last_tab_ping
    with _tabs_lock:
        _last_tab_ping = time.monotonic()  # arm from boot
    action = on_idle or _default_on_idle

    def _run() -> None:
        while True:
            time.sleep(check_interval_s)
            now = time.monotonic()
            if should_shutdown_tabs(
                open_tab_count(),
                seconds_since_tab_ping(now),
                closed_grace_s=closed_grace_s,
                heartbeat_gap_s=heartbeat_gap_s,
            ):
                action()
                return

    thread = threading.Thread(target=_run, name="workbench-tab-watchdog", daemon=True)
    thread.start()
    return thread


def _last_activity_ts() -> float:
    """Internal: the raw last-activity timestamp (monotonic), lock-guarded."""
    with _lock:
        return _last_activity
