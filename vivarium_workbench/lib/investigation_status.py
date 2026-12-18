"""Investigation status derivation + iset-summary, as library code.

Extracted from ``server.py`` so the FastAPI app (and tests) can build the
``/api/investigation-summaries`` payload without reaching into the stdlib server.
Everything here is parameterized by ``ws_root`` (no module-level WORKSPACE
global) and the one workspace-coupled dependency — "does this study have any
runs?" — is *injected* as ``study_has_runs`` so the runs.db reader stays where
it is.

The FastAPI app calls the builders here directly; ``lib.iset_test_shims``
(re-exported from ``server.py`` for external repos) also delegates here.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Callable, Iterator

import yaml

from vivarium_workbench.lib.membership_visibility import visible_member_slugs
from viva_core.workspace_paths import WorkspacePaths

# Sets used by compute_investigation_status. Module scope so the derivation
# rules are inspectable / overridable from tests.
_STUDY_STATUS_FAILED = frozenset({"failed", "invalid"})
# "passed" = the study's acceptance gate PASSED (auto-derived from the gate
# evaluator) — the strongest "done" signal, so it counts as complete everywhere.
_STUDY_STATUS_COMPLETE = frozenset({"complete", "ran", "passed"})
# Terminal "done" states for the INVESTIGATION roll-up only (Simulate ->
# Evaluate -> Decide): an all-evaluated/passed investigation reads "complete".
_STUDY_STATUS_DONE_ROLLUP = _STUDY_STATUS_COMPLETE | frozenset({"evaluated", "decided"})
_STUDY_STATUS_RUNNING = frozenset({"running", "implementing", "runnable", "analyzing"})
_STUDY_STATUS_PLANNED = frozenset({"planned", "planning"})
# `gate_status` is an evaluation VERDICT axis, not an execution axis. These values
# mean the study RAN and was EVALUATED and its pre-registered gate was NOT met —
# i.e. the hypothesis was refuted. That is a valid negative result, NOT a run
# failure, so it must not roll a study (or its investigation) up to "failed".
_GATE_VERDICT_REFUTED = frozenset({"failed", "failed_evaluation", "refuted"})

# Multi-axis status truth, most-downstream first. The legacy top-level ``status``
# field is deprecated (and often stale — e.g. a leftover ``status: running`` from
# a run launched long ago), so it is only consulted as a last resort.
_MULTI_AXIS_PRECEDENCE = (
    "gate_status", "evaluation_status", "simulation_status",
    "implementation_status", "design_status", "expert_review_status",
)


def _study_has_active_run(
    ws_root: Path, slug: str, spec: dict, *, freshness_s: float = 300.0
) -> bool:
    """True only if a run for this study is *actually executing right now* — a
    ``running`` row with a fresh heartbeat, in study.yaml ``runs[]`` or in
    ``studies/<slug>/runs.db``. This is the sole authority for a live status;
    a stale authored ``status: running`` is NOT evidence of a live run.
    """
    import time
    now = time.time()

    def _fresh(hb: object) -> bool:
        if hb is None:
            return False
        try:
            return (now - float(hb)) <= freshness_s  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False

    for r in (spec.get("runs") or []):
        if isinstance(r, dict) and str(r.get("status") or "").strip().lower() == "running" \
                and _fresh(r.get("heartbeat_at")):
            return True
    try:
        from vivarium_workbench.lib.study_spec import read_runs_db_for_study
        for r in read_runs_db_for_study(ws_root, slug):
            if str((r or {}).get("status") or "").strip().lower() == "running" \
                    and _fresh((r or {}).get("heartbeat_at")):
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def study_run_rows(ws_root: Path, slug: str, spec: dict, wp=None) -> list[dict]:
    """Lightweight run rows (``[{"status": ...}]``) for run-derived status.

    One ``SELECT status FROM runs_meta`` against the study's runs.db plus the
    ``runs[]`` recorded in study.yaml. Deliberately NOT ``read_runs_db_for_study``
    (which joins tables and parses params) -- the index calls this per study.
    Never raises.
    """
    rows: list[dict] = [
        {"status": r.get("status")} for r in (spec.get("runs") or [])
        if isinstance(r, dict)
    ]
    try:
        import sqlite3
        from vivarium_workbench.lib.investigations_index import _study_runs_db
        db = _study_runs_db(ws_root, slug, wp)
        if db is not None:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                rows += [{"status": r[0]} for r in
                         conn.execute("SELECT status FROM runs_meta")]
            finally:
                conn.close()
    except Exception:  # noqa: BLE001 -- missing table / locked db => no evidence
        pass
    return rows


_WEAK_DISPLAY = frozenset({
    "", "none", "not_run", "not_evaluated", "pending", "planned", "planning",
})


def _study_display_status(ws_root: Path, slug: str, spec: dict, runs=None) -> str:
    """A study's headline status for investigation roll-ups.

    ``running`` is a LIVE claim, so it is decided ONLY by an actual active run
    (a running row with a fresh heartbeat): with a live run the study reads
    "running"; without one it can never read "running", no matter what an old
    ``status: running`` says. Absent a live run, the headline comes from the
    multi-axis truth (gate > evaluation > simulation > implementation > design >
    expert_review), falling back to the deprecated legacy ``status`` field only
    when no axis is set, with any stale running-ish value demoted to the study's
    real non-running state.
    """
    if _study_has_active_run(ws_root, slug, spec):
        return "running"

    # Run-aware: fill absent/weak simulation/evaluation axes from runs.db so a
    # study with completed runs never reads "planning". Authored values win.
    if runs is None:
        runs = study_run_rows(ws_root, slug, spec)
    run_ran = False
    if runs:
        from viva_core.study_ontology import with_run_derived_axes
        merged = with_run_derived_axes(spec, runs)
        run_ran = merged.get("simulation_status") == "ran"
        spec = merged

    status = None
    chosen_axis = None
    for axis in _MULTI_AXIS_PRECEDENCE:
        v = spec.get(axis)
        if v:
            status = str(v).strip()
            chosen_axis = axis
            break
    if not status:
        status = str(spec.get("status") or "planning").strip()

    # A refuted/failed GATE verdict is an evaluation outcome, not an execution
    # failure: the study ran and was evaluated. Report it as "evaluated" (a done
    # state) so a refuted hypothesis never makes the study — or, via the roll-up,
    # its whole investigation — read "failed". The refutation is still surfaced
    # separately as the study's verdict (the two-axis execution × verdict model).
    # Genuine failures come from the execution axes (e.g. simulation_status) or an
    # explicit invalid/error status, which are left untouched.
    if chosen_axis == "gate_status" and status.lower() in _GATE_VERDICT_REFUTED:
        status = "evaluated"

    # A weak headline ("planned"/"not_evaluated"/...) is contradicted by a
    # completed run: report the study as having run.
    if run_ran and status.lower() in _WEAK_DISPLAY:
        status = "ran"

    if status.lower() in _STUDY_STATUS_RUNNING:
        # No live run → a running-ish headline is stale. Demote to the first
        # non-running axis value (its real design/impl/gate state), else "planning".
        alt = None
        for axis in _MULTI_AXIS_PRECEDENCE:
            v = spec.get(axis)
            if v and str(v).strip().lower() not in _STUDY_STATUS_RUNNING:
                alt = str(v).strip()
                break
        status = alt or "planning"

    # Synthesis-complete (parked ontology, rule 2): a ``kind: synthesis`` study is a
    # claim-only roll-up that by design produces no runs of its own, so a run-driven
    # headline leaves it reading "pending" forever (the "Completed · pending" render).
    # Once it carries a claim/conclusion it IS concluded -> promote a weak headline to
    # "complete"; never override a real done/failed axis.
    if (str(spec.get("kind") or "").strip().lower() == "synthesis"
            and (spec.get("claim") or spec.get("conclusion"))
            and status.lower() in _WEAK_DISPLAY):
        status = "complete"

    # Parked (parked ontology, rule 1): a study flagged ``parked: true`` is a
    # deliberately-deferred future direction, DISTINCT from in-flight pending work — it
    # must not read "pending evidence" and must not count toward completeness. It reads
    # "parked" unless it has already reached a terminal state (terminal wins over parked).
    if (spec.get("parked")
            and status.lower() not in _STUDY_STATUS_DONE_ROLLUP
            and status.lower() not in _STUDY_STATUS_FAILED):
        return "parked"
    return status


def compute_investigation_status(
    study_statuses: list[str],
    has_runs: list[bool] | None = None,
    *,
    authored_status: str | None = None,
    closed: bool = False,
    parked: list[bool] | None = None,
) -> str:
    """Derive an investigation's effective status.

    An **authoritative terminal lifecycle wins over the member aggregate**: an investigation that
    is authoritatively closed/complete (``authored_status`` in {closed, complete, archived}, or the
    engine's ``closed`` closure) reads ``"complete"``, and an authored ``failed`` reads ``"failed"``
    — even if parked ``Planned`` follow-ups remain. Otherwise the member-aggregate would mislabel a
    settled investigation ``"in_progress"`` off its non-blocking follow-ups (sbml-cycle finding:
    a closed investigation read ``in_progress`` in the dashboard header).

    Member-aggregate rules (when not terminal), first match wins:

    1. Any child in ``{failed, invalid}`` -> ``"failed"``.
    2. All children in the done roll-up (non-empty) -> ``"complete"``.
    3. Any child in ``{running, implementing, runnable, analyzing}`` -> ``"running"``.
    4. At least one child done OR with accumulated runs, but not all -> ``"in_progress"``.
    5. Otherwise (empty, or all planned/planning/unknown) -> ``"planning"``.

    ``has_runs`` is an optional parallel list of bools (one per study). ``parked`` is an
    optional parallel list of bools: a parked member is a deliberately-deferred future
    direction, so it is **excluded from the aggregate** — all NON-parked members done
    reads ``"complete"`` even while parked follow-ups remain (the parked count is a render
    concern, surfaced separately). An all-parked (or empty) investigation reads
    ``"planning"``.
    """
    _st = str(authored_status or "").strip().lower()
    if _st == "failed":
        return "failed"
    if closed or _st in ("closed", "complete", "archived"):
        return "complete"
    statuses = list(study_statuses or [])
    has_runs = list(has_runs or [False] * len(statuses))
    parked = list(parked or [False] * len(statuses))
    # A parked member is deferred future work, not incomplete current work — drop it
    # from the aggregate (with its paired has_runs) so it neither blocks completeness
    # nor counts as pending. Pad/truncate defensively if the lists are mismatched.
    if any(parked):
        kept = [(s, (has_runs[i] if i < len(has_runs) else False))
                for i, s in enumerate(statuses) if not (i < len(parked) and parked[i])]
        statuses = [s for s, _ in kept]
        has_runs = [r for _, r in kept]

    if any(s in _STUDY_STATUS_FAILED for s in statuses):
        return "failed"
    if statuses and all(s in _STUDY_STATUS_DONE_ROLLUP for s in statuses):
        return "complete"
    if any(s in _STUDY_STATUS_RUNNING for s in statuses):
        return "running"
    if any(s in _STUDY_STATUS_DONE_ROLLUP for s in statuses) or any(has_runs):
        return "in_progress"
    return "planning"


def iter_iset_dirs(ws_root: Path) -> Iterator[Path]:
    """Yield ``investigations/<name>/`` dirs that contain an investigation.yaml."""
    root = WorkspacePaths.load(ws_root).dir("investigations")
    if not root.is_dir():
        return
    for d in sorted(root.iterdir()):
        if d.is_dir() and (d / "investigation.yaml").is_file():
            yield d


def investigation_yaml_path(ws_root: Path, inv: str) -> "Path | None":
    """Resolve investigations/<inv>/investigation.yaml, or None if missing."""
    for d in iter_iset_dirs(ws_root):
        if d.name == inv:
            p = d / "investigation.yaml"
            return p if p.is_file() else None
    return None


def iset_lifecycle(ws_root: Path, slug: str) -> str:
    """Git lifecycle of an investigation: 'merged' if its dir exists in the
    merge-base with main (already on main), else 'wip'. Any git error -> 'wip'."""
    rel = WorkspacePaths.load(ws_root).rel("investigations") + f"/{slug}/investigation.yaml"
    try:
        base = subprocess.run(["git", "merge-base", "HEAD", "main"], cwd=str(ws_root),
                              capture_output=True, text=True)
        ref = base.stdout.strip() if base.returncode == 0 else "main"
        r = subprocess.run(["git", "cat-file", "-e", f"{ref}:{rel}"], cwd=str(ws_root),
                           capture_output=True, text=True)
        return "merged" if r.returncode == 0 else "wip"
    except Exception:
        return "wip"


def current_branch_slug(ws_root: Path) -> str | None:
    """The investigation slug matching the workspace's current git branch, or None."""
    try:
        br = subprocess.run(["git", "-C", str(ws_root), "branch", "--show-current"],
                            capture_output=True, text=True, timeout=2).stdout.strip()
    except Exception:
        return None
    if not br:
        return None
    slugs = [d.name for d in iter_iset_dirs(ws_root)]
    if br in slugs:
        return br
    for s in slugs:
        if br == f"investigation/{s}" or br.endswith("/" + s):
            return s
    brtok = set(t for t in re.split(r"[/_\-.]+", br.lower()) if t)
    best, best_n = None, 0
    for s in slugs:
        stok = set(t for t in re.split(r"[/_\-.]+", s.lower()) if t)
        n = len(brtok & stok)
        if n > best_n:
            best, best_n = s, n
    return best if best_n > 0 else None


# Callable injected for "does study <slug> (with parsed spec) have any runs?".
StudyHasRuns = Callable[[str, dict], bool]


def read_study_status(
    ws_root: Path, slug: str, *, study_has_runs: StudyHasRuns,
    specs_out: "dict | None" = None,
) -> tuple[str, bool]:
    """Read (status, has_runs) for a member study referenced by an iset.

    Returns ``("planning", False)`` if the study can't be located or parsed.
    ``study_has_runs(slug, spec)`` supplies the runs-presence signal (injected so
    the workspace-coupled runs.db reader stays in the caller). ``specs_out``, when
    given, collects the parsed spec by slug so callers can reuse it (no re-read).
    """
    try:
        sp = WorkspacePaths.load(ws_root).study_dir(slug, must_exist=True) / "study.yaml"
    except FileNotFoundError:
        sp = ws_root / "investigations" / slug / "spec.yaml"
    if sp.is_file():
        from vivarium_workbench.lib.study_spec import read_spec_yaml_cached
        spec = read_spec_yaml_cached(sp)
        status = _study_display_status(ws_root, slug, spec)
        if specs_out is not None:
            specs_out[slug] = spec
        return status, study_has_runs(slug, spec)
    return "planning", False


def _card_description(spec: dict) -> str:
    """The one-line blurb for an investigation card. The authored top-level
    ``description`` wins; otherwise fall back to the narrative an investigation actually
    authors — ``executive.what_is_this``, then the ``lead``'s first paragraph, then
    ``scientific_argument.main_claim`` — so a card is never blank when the spine is filled.
    Whitespace/newlines are collapsed to a single line."""
    spec = spec or {}
    authored = (spec.get("description") or "").strip()
    if authored:
        return authored
    ex = spec.get("executive")
    ex = ex if isinstance(ex, dict) else {}
    sa = spec.get("scientific_argument")
    sa = sa if isinstance(sa, dict) else {}
    lead = spec.get("lead") or ""
    for cand in (ex.get("what_is_this"),
                 lead.split("\n\n")[0] if lead else None,
                 sa.get("main_claim")):
        cand = (cand or "").strip()
        if cand:
            return " ".join(cand.split())
    return ""


def build_iset_summary(
    ws_root: Path, *, study_has_runs: StudyHasRuns
) -> list[dict]:
    """Build the ``/api/investigation-summaries`` payload: one summary dict per investigation,
    each carrying an ``effective_status`` derived from its member studies."""
    from viva_core.run_commands import investigation_run_command
    out: list[dict] = []
    current_slug = current_branch_slug(ws_root)
    for d in iter_iset_dirs(ws_root):
        try:
            spec = yaml.safe_load((d / "investigation.yaml").read_text(encoding="utf-8")) or {}
        except Exception as e:
            out.append({"name": d.name, "error": f"parse failed: {e}"})
            continue
        # `study-registry-migration` moved an investigation's member-study list
        # from the `studies:` key to `members:` (nested studies -> top-level
        # registry + investigations-as-members). Accept either so both the
        # pre- and post-migration schema render (safe superset: `members` is
        # only consulted when `studies` is absent/empty).
        # visible_member_slugs normalizes entries (via member_slug, so a dict
        # descriptor never reaches the study-dir resolver) AND drops archived
        # members — the single source of truth for the active member list.
        study_slugs = visible_member_slugs(spec)
        member_specs: dict = {}
        statuses_and_runs = [
            read_study_status(ws_root, s, study_has_runs=study_has_runs,
                              specs_out=member_specs)
            for s in study_slugs
        ]
        # Run-aware closure / verdict_status (authored wins; derived is flagged).
        from vivarium_workbench.lib.run_aware_investigation import derive_markings
        marks = derive_markings(spec, member_specs)
        statuses = [s for s, _ in statuses_and_runs]
        has_runs = [r for _, r in statuses_and_runs]
        # Parked members (deferred future directions) don't block the investigation's
        # completeness aggregate (parked ontology, rule 3).
        parked = [bool((member_specs.get(s) or {}).get("parked")) for s in study_slugs]
        # Number of downloadable figures — gates the card's ↓ figures action.
        # Count ALL figure files (study panels + post-study composites), i.e.
        # exactly what the figures.zip contains — not just the stitched
        # composites. An investigation with panel figures but no stitched
        # "final figures" (e.g. the test suite) still has a working figures.zip,
        # so it must show the link. Guarded; a resolver hiccup never breaks the
        # summaries.
        try:
            from vivarium_workbench.lib.investigation_figures import build_investigation_figures
            _figs = build_investigation_figures(ws_root, spec.get("name", d.name))
            n_figures = (len(_figs.get("files") or []) or _figs.get("n_composites", 0)
                         or _figs.get("n_output_studies", 0))
        except Exception:
            n_figures = 0
        out.append({
            "name":             spec.get("name", d.name),
            "title":            spec.get("title", spec.get("name", d.name)),
            "status":           spec.get("status", "planning"),
            # The authored verdict rollup a reviewer lands on first (from the
            # executive block, falling back to the lifecycle status). Surfaced
            # here so the investigations list can badge each card without
            # fetching the full detail.
            "verdict_status":   marks["verdict_status"],
            # "authored" | "derived" (roll-up of member run-aware verdicts)
            "verdict_status_source": marks["verdict_status_source"],
            # Open/Closed: authored status closed/archived, else the engine's closure.
            "closed":           marks["closure"]["closed"],
            "closure_source":   marks["closure"]["source"],
            "effective_status": compute_investigation_status(
                statuses, has_runs=has_runs,
                authored_status=spec.get("status"), closed=marks["closure"]["closed"],
                parked=parked),
            "description":      _card_description(spec),
            "question":         spec.get("question", ""),
            "hypothesis":       spec.get("hypothesis", ""),
            "n_studies":        len(study_slugs),
            "n_figures":        n_figures,
            "studies":          study_slugs,
            "lifecycle":        iset_lifecycle(ws_root, spec.get("name", d.name)),
            "current":          (d.name == current_slug),
            # Single-line "run this investigation" command for the card (runs
            # every member study; add `--steps N` to force a length).
            "run_command":      investigation_run_command(spec.get("name", d.name)),
            "origin_repo":      None,
            "read_only":        False,
        })

    from viva_core import federation as _fed

    for fi in _fed.federated_investigation_sets(ws_root):
        fspec = fi.get("spec") or {}
        fex = fspec.get("executive")
        fex = fex if isinstance(fex, dict) else {}
        out.append({
            "name":             fi["name"],
            "title":            fspec.get("title", fi["name"]),
            "status":           fspec.get("status", "planning"),
            "verdict_status":   fex.get("verdict_status")
                                or fspec.get("status") or "planning",
            "effective_status": "federated",
            "description":      _card_description(fspec),
            "question":         fspec.get("question", ""),
            "hypothesis":       fspec.get("hypothesis", ""),
            "n_studies":        len(fi.get("member_studies", [])),
            "studies":          [m.split("::", 1)[-1] for m in fi.get("member_studies", [])],
            "lifecycle":        "",
            "current":          False,
            "run_command":      investigation_run_command(fi["name"]),
            "origin_repo":      fi["origin_repo"],
            "read_only":        True,
        })
    return out


def study_run_slugs(ws_root: Path) -> set[str]:
    """Study slugs with at least one recorded run, via the simulations index.

    The library-native runs-presence signal for the FastAPI ``/api/investigation-summaries``
    route, so it need not import the stdlib server's runs.db reader.
    """
    from vivarium_workbench.lib.simulations_index import list_simulations

    slugs: set[str] = set()
    # slugs_only: this open-path scan only needs each run's study_slug, so skip
    # the full index build (per-hive parquet history counts + a whole-tree
    # `git status`) that dominates first-open on a big workspace (v2ecoli).
    for row in list_simulations(ws_root, slugs_only=True):
        s = row.get("study_slug")
        if s:
            slugs.add(s)
    return slugs
