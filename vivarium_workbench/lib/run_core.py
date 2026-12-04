"""Unified run core: the shared prelude every dashboard run goes through —
generate the run_id and resolve WHERE it executes (local subprocess vs the
deployment). Callers keep their own launch + persistence policy; this owns the
id + the routing seam SP-D's deployment execution plugs into."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from vivarium_workbench.lib import composite_runs


class RunTargetUnavailable(RuntimeError):
    """The resolved execution target can't run this here yet (e.g. a remote
    build needs deployment-side execution — SP-D)."""


def run_target_for(workspace: Path) -> str:
    """A session build (a provider's checkout of one of its builds,
    ``backends.session_build``) runs on the deployment; a plain local workspace
    runs locally -- and so does every workspace with providers off or the plugin
    absent."""
    from vivarium_workbench.lib import backends  # lazy: backends sits above run_core

    return "deployment" if backends.session_build(Path(workspace)) is not None else "local"


@dataclass
class RunPlan:
    run_id: str
    spec_id: str
    db_path: Path
    config: dict
    label: str | None
    n_steps: int | None
    target: str
    # reproducible-rerun-spine Task 4: the run's first-class replay seed,
    # threaded through so a caller building a manifest off this plan (e.g.
    # ``study_runs.launch_into_study``) has it without re-deriving it from
    # ``config``. Optional/best-effort — a caller that doesn't pass one
    # simply gets ``None`` here (unchanged behavior).
    seed: "int | str | None" = None


def invoke_run(workspace, *, spec_id, config, db_path,
               label=None, n_steps=None, target=None, seed=None, environment=None) -> RunPlan:
    """Resolve the run id + execution target for a composite run.

    SP-D2: the ``deployment`` target is now BUILT — it dispatches to
    ``remote_run.run_remote`` (the selected backend's ``runs.run_composite``: run →
    poll → land) through the same detached-runner model the local target uses. The
    caller writes a run-request carrying ``plan.target``; ``run_runner.execute``
    branches on it. (``RunTargetUnavailable`` is retained for callers that still
    want to reject a target explicitly, but ``invoke_run`` no longer raises it.)

    ``seed`` (reproducible-rerun-spine Task 4) is purely carried through onto
    the returned ``RunPlan`` — it does not affect ``run_id`` generation or
    target resolution; a caller threads it here so it flows uniformly
    alongside the run's other launch-time facts.
    """
    target = target or run_target_for(Path(workspace))
    # A run's settings (lib.run_environment) are part of its id, so launches within one second that differ only in
    # them (a sweep) do not collide on one run directory.
    run_id = composite_runs.generate_run_id(spec_id, config, **({"environment": environment} if environment else {}))
    return RunPlan(run_id=run_id, spec_id=spec_id, db_path=Path(db_path),
                   config=dict(config or {}), label=label, n_steps=n_steps, target=target,
                   seed=seed)
