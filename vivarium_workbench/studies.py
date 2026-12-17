"""In-process Python API for the study -> investigation -> discovery workflow.

Thin, documented wrappers over the same library orchestration the dashboard
server uses, so a coder can drive a study from plain Python -- no running
server, no notebook host, and (for everything but the live generative loop) no
LLM. Every function takes a workspace path and returns a plain dict or value;
none of them start a web server.

    from vivarium_workbench import studies

    ws = studies.scaffold_workspace("/tmp/demo")           # a runnable workspace
    studies.run_study(ws, "lotka-volterra-persists", steps=20)   # run + auto-grade
    studies.grade_study(ws, "lotka-volterra-persists")     # {'PASS': 2, 'FAIL': 0, ...}

The study verbs (``scaffold_workspace``, ``run_study``, ``grade_study``,
``load_study``) need only vivarium-workbench. The investigation/discovery verbs
(``make_investigation``, ``cycle_status``, ``investigate``) use the discovery
engine, which ships as a base dependency of vivarium-workbench, so they work out
of the box too; only the *generative* fill step of ``investigate`` calls a model
(you pass that in as ``fill``).

Each wrapper delegates to one library call and raises a ``RuntimeError`` carrying
the server-style ``(dict, status)`` body on a >=400 status, so a notebook cell
fails loudly instead of returning a silent error payload.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

__all__ = [
    "scaffold_workspace",
    "run_study",
    "grade_study",
    "load_study",
    "make_investigation",
    "cycle_status",
    "investigate",
]


# --- study verbs (vivarium-workbench only) ---------------------------------

def scaffold_workspace(
    dest: str | Path,
    name: str = "tutorial",
    *,
    with_example_study: bool = True,
) -> Path:
    """Write a complete, runnable workspace under ``dest`` and return its root.

    The workspace ships two pure-Python composites (an increase demo and a
    Lotka-Volterra predator-prey model) and -- when ``with_example_study`` is
    True -- a gradeable ``lotka-volterra-persists`` study. No external simulator
    is required to run it.
    """
    from vivarium_workbench.lib import smoke

    return smoke.scaffold_workspace(
        Path(dest), name=name, with_example_study=with_example_study
    )


def run_study(
    ws_root: str | Path,
    slug: str,
    *,
    steps: int | None = None,
    variant: str | None = None,
    **params: Any,
) -> dict:
    """Run a study's baseline in-process and return the simulation result.

    Runs top-to-bottom with no server (pass nothing like ``server=``), writes a
    run under ``.pbg/runs/`` and the trajectory to the sqlite emitter, and
    auto-grades the study's behavior tests into ``study.yaml``. The returned
    dict carries ``simulation_id``, ``results`` (per-step observables), ``steps``
    and ``viz_html`` (a default time-series chart). Read verdicts with
    :func:`grade_study`. Raises ``RuntimeError`` on a >=400 status.
    """
    from vivarium_workbench.lib import cli_runs

    resp, code = cli_runs.run_study(
        Path(ws_root), slug, steps=steps, variant=variant, params=params or None
    )
    if code >= 400:
        raise RuntimeError(f"run_study({slug!r}) failed [{code}]: {resp}")
    return resp


def grade_study(ws_root: str | Path, slug: str) -> dict:
    """Re-grade the study's behavior tests against its canonical run.

    Returns the grading body, whose ``outcome_rollup`` counts verdicts, e.g.
    ``{'PASS': 2, 'FAIL': 0, 'SKIP': 0, 'total': 2}``. Store-less test kinds
    (``derived_scalar``, ``config_value``) grade with no run store. Raises
    ``RuntimeError`` on a >=400 status.
    """
    from vivarium_workbench.lib import study_grade

    body, code = study_grade.grade_study(Path(ws_root), slug)
    if code >= 400:
        raise RuntimeError(f"grade_study({slug!r}) failed [{code}]: {body}")
    return body


def load_study(ws_root: str | Path, slug: str) -> dict:
    """Load a study's ``study.yaml`` as a dict (baseline, behavior_tests, runs)."""
    import yaml

    path = Path(ws_root) / "studies" / slug / "study.yaml"
    return yaml.safe_load(path.read_text())


# --- investigation / discovery verbs ---------------------------------------

def make_investigation(
    ws_root: str | Path, name: str, *composite_ids: str
) -> dict:
    """Group one or more composites into an investigation and return the result.

    Writes ``investigations/<slug>/investigation.yaml`` plus one wrapper study
    per composite id. To attach an *existing* study instead of a freshly
    scaffolded one, add its slug to that investigation.yaml's ``studies:`` list
    (investigation membership is that list).
    """
    from discovery_engine.integration import scaffold

    return scaffold.scaffold_investigation_from_wrapper(
        Path(ws_root), name, list(composite_ids)
    )


def cycle_status(ws_root: str | Path, inv_slug: str) -> str:
    """Return the discovery engine's deterministic cycle readout as text.

    This is the same projection the ``discover status`` CLI prints -- verdicts,
    claims, edges, open calls and gates -- computed with no LLM and no network.
    """
    from discovery_engine.discover import load_cycle_inputs, summarize
    from discovery_engine.discover.cycle import _cycle_with_evidence

    ws = Path(ws_root)
    _inv_path, inv_spec, studies_by_slug = load_cycle_inputs(ws, inv_slug)
    result = _cycle_with_evidence(ws, inv_slug, inv_spec, studies_by_slug)
    return summarize(result)


def investigate(
    ws_root: str | Path,
    inv_slug: str,
    *,
    fill: Callable[[Any], Any],
    goal: str | None = None,
    max_iterations: int = 3,
    **kwargs: Any,
) -> dict:
    """Run the discovery engine's bounded investigation loop in-process.

    The engine's frontier, gating, budget and closure state machine are all
    deterministic; the only place a model runs is the generation step, which the
    engine delegates to ``fill`` -- a ``callable(GenerationRequest) ->
    GenerationResult | None``. Pass a stub that returns a fixed
    ``GenerationResult`` to run the loop deterministically (for CI or a demo), or
    a real model-backed callable for live generation. Returns the loop summary
    (``iterations``, ``stop_reason``, ``applied``, ...).
    """
    from discovery_engine.discover.investigate import investigate as _investigate

    return _investigate(
        Path(ws_root),
        inv_slug,
        fill=fill,
        goal=goal,
        max_iterations=max_iterations,
        **kwargs,
    )
