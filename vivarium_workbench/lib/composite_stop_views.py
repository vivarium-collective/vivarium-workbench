"""Pure builder for ``POST /api/composite-run/{run_id}/stop`` (issue #754).

Stops an in-flight detached composite run: signals the run's process group
(SIGTERM, so the worker's faulthandler dumps a traceback into its run.log) and
marks it ``cancelled``. A run its worker sent to compose-api is cancelled there
instead and its worker is left to land the rows (:func:`_compose_hand_off`).
Returns ``(body, status)`` so the FastAPI route wraps
every path in ``JSONResponse`` with the status the outcome maps to.

Kept as a thin, importable-standalone builder mirroring
``composite_test_run_views`` so the route stays a one-liner and the mapping from
``run_registry.stop_run`` outcomes to HTTP codes is unit-testable without a live
server.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from vivarium_workbench.lib import run_registry
from vivarium_workbench.lib.backends.ids import REMOTE_RUN_PREFIX
from vivarium_workbench.lib.workspace_paths import WorkspacePaths

# outcome from run_registry.stop_run → HTTP status
_OUTCOME_STATUS = {
    "not_found": 404,
    "already_terminal": 200,
    "no_pid": 200,
    "dead": 200,
    "signalled": 200,
    "cancel-requested": 200,
}


def stop_composite_run(ws_root: Path, run_id: str) -> tuple[dict, int]:
    """Stop the detached run ``run_id``. Returns ``(response_dict, status_code)``.

      * unknown run          → ``404`` ``{"outcome": "not_found", ...}``
      * already finished      → ``200`` ``{"outcome": "already_terminal", ...}``
      * running (signalled / no-pid / dead) → ``200`` with the terminal state

    Idempotent: stopping an already-terminal run is a 200 no-op.
    """
    run_id = (run_id or "").strip()
    if not run_id:
        return {"error": "missing run_id"}, 400
    # A remote composite run (``REMOTE_RUN_PREFIX`` + its id on its backend)
    # executes on its backend and has no local process to signal. Return a
    # graceful, honest outcome — the loom's Stop detaches from a remote run
    # rather than pretending to cancel it, and the run continues on its backend.
    if run_id.startswith(REMOTE_RUN_PREFIX):
        return {"run_id": run_id, "outcome": "remote-uncancellable",
                "note": "Remote runs continue on their backend — track it in the Runs tab."}, 200
    db_file = WorkspacePaths.load(ws_root).pbg / "composite-runs.db"
    run_dir = WorkspacePaths.load(ws_root).pbg / "runs" / run_id
    result = run_registry.stop_run(db_file, run_id, workspace=ws_root, hand_off=_compose_hand_off(run_dir))
    status = _OUTCOME_STATUS.get(result.get("outcome"), 200)
    return result, status


def _compose_hand_off(run_dir: Path) -> "Callable[[], tuple[bool, dict]] | None":
    """For a run whose runner sent it to compose-api (:func:`remote_run_compose.submitted_run_id`): cancel it there.

    The runner is then left alive: it sees the run stop, waits for the results compose-api kept and lands them, then
    ends the run itself (as it does when the run is cancelled from the CLI or the Runs tab), so the card shows the
    rows. Signalling the runner instead ended it before it landed anything and left the run going on compose-api.
    None when no run was sent yet: the runner is ended as for any local run.
    """
    from vivarium_workbench.lib import remote_run_compose as rc

    sent = rc.submitted_run_id(run_dir)
    if sent is None:
        return None

    def refused(why: object) -> tuple[bool, dict]:
        return False, {"note": f"compose-api did not cancel {sent} ({why}): the workbench's runner was stopped, but "
                               f"{sent} may still be running there; cancel it in the Runs tab"}

    def hand_off() -> tuple[bool, dict]:
        # Stop must always end the run: whatever goes wrong asking compose-api, the runner is ended as for a local run.
        try:
            state, state_code = rc.status(sent)
            body, status = rc.cancel(sent)
        except Exception as e:  # noqa: BLE001
            return refused(f"{type(e).__name__}: {e}")
        if status != 200:  # 401 not signed in, 409 refused (being submitted, already finished, ...), 502 unreachable
            return refused(body.get("error", status))
        if body.get("withdrawn") or (state_code == 200 and state.get("phase") == "queued"):
            # It never started, so it wrote nothing and kept nothing: there are no results for the runner to wait for.
            return False, {}
        return True, {"compose_api_run": sent}

    return hand_off
