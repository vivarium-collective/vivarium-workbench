"""Per-study pytest runner. Shells out to pytest with --json-report,
parses results, writes a compact summary into study.yaml.tests.last_results.
"""
from __future__ import annotations
import importlib.util
import json, os, subprocess, time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import yaml

from viva_core.atomic_io import atomic_write_text

from viva_core.workspace_paths import WorkspacePaths

# Phase 2b: resolve a computed-grade's freshness SERVER-SIDE so the Tests/Audit view (and the
# published bundle) render a baked fresh|stale flag instead of recomputing. Imported defensively —
# dormant until the workbench's discovery_engine is bumped to the Phase-2 grader_freshness.
try:
    from discovery_engine.reporting.grader_freshness import grade_freshness as _grade_freshness
except ImportError:  # pragma: no cover - pre-Phase-2 discovery_engine
    _grade_freshness = None


def _run_freshness(computed_outcomes: dict | None) -> str | None:
    """``"fresh"`` | ``"stale"`` for a run's ``computed_outcomes`` block (by its ``_grader`` stamp),
    or ``None`` when ungraded or the Phase-2 resolver isn't available. Stale means the stored grade
    was produced by a grader behind the current one — re-derive (sync) before trusting it."""
    if not isinstance(computed_outcomes, dict) or _grade_freshness is None:
        return None
    grader = computed_outcomes.get("_grader")
    return _grade_freshness(grader) if isinstance(grader, dict) and grader else None


class StudyTestsConcurrentError(RuntimeError):
    """Raised when a second test run is requested while one is already running."""


@dataclass
class StudyTestsResult:
    summary: dict        # {passed, failed, skipped, duration_s}
    tests: list[dict]    # [{nodeid, outcome, duration, message?, traceback?}]
    note: str | None = None
    raw_stderr: str = ""


def _json_report_plugin_available() -> bool:
    """Whether the ``pytest-json-report`` plugin is importable in THIS interpreter.

    The runner shells out to ``<run interpreter> -m pytest --json-report`` (the
    workspace's interpreter when it can serve the run, via
    ``env_resolver.resolve_run_interpreter`` — #1604), so the plugin must be
    importable there for pytest to recognise the ``--json-report`` flag. When it
    is absent pytest aborts with a usage error (exit code 4) and writes no report.

    This probes THIS interpreter, which stays correct in practice: the resolver
    only switches to a workspace venv that can import the workbench, and
    ``pytest-json-report`` is a workbench runtime dependency, so such a venv
    carries it too.
    """
    return importlib.util.find_spec("pytest_jsonreport") is not None


def _no_report_note(returncode: int) -> str:
    """Human-readable note for the case where pytest produced no JSON report.

    #1280: the common cause is the ``pytest-json-report`` plugin being missing
    (pytest usage error, exit code 4), which the old opaque "no JSON report"
    message never named. Detect that and point at the missing dependency.
    """
    if not _json_report_plugin_available():
        return (
            "pytest-json-report is not installed, so the Tests tab cannot collect "
            "per-test results (pytest exited with code "
            f"{returncode} — a usage error for the unrecognized --json-report flag). "
            "Install it with `pip install 'pytest-json-report>=1.5'`; it is a runtime "
            "dependency of vivarium-workbench, so a normal install already includes it."
        )
    return f"pytest exited with code {returncode}, no JSON report"


def _study_paths(workspace: Path, slug: str) -> tuple[Path, Path, Path]:
    study_dir = WorkspacePaths.load(workspace).study_dir(slug)
    tests_dir = study_dir / "tests"
    spec_path = study_dir / "study.yaml"
    return study_dir, tests_dir, spec_path


@contextmanager
def _study_lock(workspace: Path, slug: str):
    lockdir = WorkspacePaths.load(workspace).pbg / "study-test-results"
    lockdir.mkdir(parents=True, exist_ok=True)
    lockfile = lockdir / f"{slug}.lock"
    if lockfile.exists():
        raise StudyTestsConcurrentError(f"tests already running for study {slug!r}")
    lockfile.write_text(str(os.getpid()), encoding="utf-8")
    try:
        yield lockfile
    finally:
        try:
            lockfile.unlink()
        except FileNotFoundError:
            pass


def run_study_tests(workspace: Path, slug: str) -> StudyTestsResult:
    """Run pytest against studies/<slug>/tests/. Returns a StudyTestsResult.

    Writes a compact summary to study.yaml.tests.last_results.
    """
    workspace = Path(workspace)
    study_dir, tests_dir, spec_path = _study_paths(workspace, slug)
    if not spec_path.exists():
        raise FileNotFoundError(f"study not found: {spec_path}")

    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8")) or {}
    # `tests:` is the behaviour-test LIST in spine studies (not a {pytest_args:...}
    # config dict) — guard so we never call .get() on a list.
    _tests_cfg = spec.get("tests")
    pytest_args = (_tests_cfg.get("pytest_args", []) if isinstance(_tests_cfg, dict) else []) or []

    has_pytest = tests_dir.is_dir() and any(tests_dir.glob("test_*.py"))
    # Spine studies declare `tests:` as a behaviour-test LIST (measure / pass_if),
    # evaluated by the run/outcome-spine evaluator against the latest run — not by
    # pytest. Route those to the evaluator so "Run tests" actually re-evaluates them.
    if not has_pytest and isinstance(_tests_cfg, list) and _tests_cfg:
        return _run_spine_tests(workspace, slug, study_dir, spec_path)

    if not has_pytest:
        result = StudyTestsResult(
            summary={"passed": 0, "failed": 0, "skipped": 0, "duration_s": 0.0},
            tests=[], note="no tests directory",
        )
        _write_last_results(spec_path, result)
        return result

    with _study_lock(workspace, slug):
        results_dir = WorkspacePaths.load(workspace).pbg / "study-test-results"
        results_dir.mkdir(parents=True, exist_ok=True)
        json_report = results_dir / f"{slug}.json"
        if json_report.exists():
            json_report.unlink()

        # The workspace's study tests import the workspace package, so run pytest
        # on the WORKSPACE's interpreter when it can serve the run (the hosted
        # layout: workbench image + workspace venv) — a venv resolved this way has
        # the workbench and therefore its pytest + pytest-json-report runtime deps.
        # Otherwise keep this interpreter (today's behavior). See #1604.
        from vivarium_workbench.lib import env_resolver as _env_resolver
        _py = _env_resolver.resolve_run_interpreter(workspace)
        cmd = [
            _py, "-m", "pytest", str(tests_dir),
            "--json-report", f"--json-report-file={json_report}",
            "-q", "--no-header", "--tb=short",
            *pytest_args,
        ]
        t0 = time.time()
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(workspace))
        duration = time.time() - t0

        if not json_report.exists():
            # pytest wrote no report — most often the pytest-json-report plugin is
            # missing (usage error, exit code 4); otherwise pytest crashed. #1280.
            result = StudyTestsResult(
                summary={"passed": 0, "failed": 0, "skipped": 0, "duration_s": duration},
                tests=[],
                note=_no_report_note(proc.returncode),
                raw_stderr=proc.stderr,
            )
            _write_last_results(spec_path, result)
            return result

        report = json.loads(json_report.read_text(encoding="utf-8"))
        tests = []
        for t in report.get("tests", []):
            entry = {
                "nodeid": t["nodeid"],
                "outcome": t["outcome"],
                "duration": t.get("duration", 0.0),
            }
            call = t.get("call") or {}
            if call.get("longrepr"):
                entry["traceback"] = call["longrepr"]
            if call.get("crash"):
                entry["message"] = call["crash"].get("message", "")
            tests.append(entry)
        summary = report.get("summary", {})
        result = StudyTestsResult(
            summary={
                "passed": summary.get("passed", 0),
                "failed": summary.get("failed", 0),
                "skipped": summary.get("skipped", 0),
                "duration_s": summary.get("duration", duration),
            },
            tests=tests,
        )
        _write_last_results(spec_path, result)
        return result


def _run_spine_tests(
    workspace: Path, slug: str, study_dir: Path, spec_path: Path
) -> StudyTestsResult:
    """Run the run/outcome-spine evaluator for a study whose ``tests:`` is the
    behaviour-test list (measure / pass_if), instead of pytest.

    Calls ``discovery_engine.study.evaluator.compute_outcomes`` (writes the parallel
    ``computed_outcomes`` block per run), then reports the latest run's per-test
    verdicts in the StudyTestsResult shape the Tests tab already renders. The
    authored verdict (if any) is the headline; the code-computed measured value /
    evaluator / reconcile flag is attached as the per-test detail.
    """
    t0 = time.time()
    try:
        from discovery_engine.study.evaluator import compute_outcomes
    except Exception as e:  # noqa: BLE001
        return StudyTestsResult(
            summary={"passed": 0, "failed": 0, "skipped": 0, "duration_s": 0.0},
            tests=[], note=f"spine evaluator unavailable: {type(e).__name__}: {e}",
        )
    try:
        meta = compute_outcomes(study_dir, workspace) or {}
    except Exception as e:  # noqa: BLE001
        return StudyTestsResult(
            summary={"passed": 0, "failed": 0, "skipped": 0, "duration_s": time.time() - t0},
            tests=[], note=f"spine evaluator error: {type(e).__name__}: {e}",
        )
    duration = time.time() - t0

    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8")) or {}
    runs = spec.get("runs") or []
    run = next(
        (r for r in reversed(runs) if isinstance(r, dict) and r.get("computed_outcomes")),
        None,
    )
    computed = (run or {}).get("computed_outcomes") or {}
    authored = (run or {}).get("outcomes") or {}
    freshness = _run_freshness(computed)   # Phase 2b: fresh|stale, resolved server-side

    passed = failed = skipped = 0
    tests = []
    for t in (spec.get("tests") or []):
        if not isinstance(t, dict):
            continue
        name = t.get("name")
        if not name:
            continue
        c = computed.get(name) or {}
        a = authored.get(name) or {}
        result = a.get("result") or c.get("result")     # authored headline, else code
        evb = c.get("evaluated_by") or ("authored" if a.get("result") else None)
        if result == "PASS":
            outcome = "passed"; passed += 1
        elif result == "FAIL":
            outcome = "failed"; failed += 1
        else:                                            # PARTIAL / SKIP / agent / pending
            outcome = "skipped"; skipped += 1
        bits = []
        if c.get("measured_value") is not None:
            bits.append(f"measured: {c['measured_value']}")
        if evb:
            bits.append(f"evaluated_by: {evb}")
        if c.get("reconcile"):
            bits.append(f"reconcile: {c['reconcile']}")
        if c.get("detail") or c.get("reason"):
            bits.append(str(c.get("detail") or c.get("reason")))
        tests.append({
            "nodeid": name,
            "outcome": outcome,
            "duration": 0.0,
            "traceback": "  ·  ".join(bits) if bits else "",
        })

    if run is None:
        note = "spine evaluator — no run with computed outcomes (run the study first)"
    else:
        note = (
            f"spine evaluator — evaluated {meta.get('runs_evaluated', 0)} run(s); "
            f"code={meta.get('tests_code', 0)} agent={meta.get('tests_agent', 0)} "
            f"(latest run: {run.get('name', '?')})"
        )
        if freshness == "stale":
            note += " — ⚠ stale: grades were produced by an older grader, re-derive (sync)"
    # NB: do NOT call _write_last_results here — it round-trips study.yaml via
    # yaml.safe_dump, which STRIPS the research-log comments. compute_outcomes
    # already persisted computed_outcomes via a comment-preserving ruamel pass,
    # so the spine path must not rewrite the file.
    return StudyTestsResult(
        summary={"passed": passed, "failed": failed, "skipped": skipped, "duration_s": duration,
                 "freshness": freshness,                       # Phase 2b: fresh|stale|None
                 "grader_version": (computed.get("_grader") or {}).get("version")},
        tests=tests, note=note,
    )


def _write_last_results(spec_path: Path, result: StudyTestsResult) -> None:
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8")) or {}
    meta = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **result.summary,
    }
    # In spine studies `tests:` is the behaviour-test LIST — don't clobber it; write
    # the pytest run-meta to a separate top-level key instead.
    if isinstance(spec.get("tests"), dict):
        spec["tests"]["last_results"] = meta
    else:
        spec["last_test_run"] = meta
    atomic_write_text(spec_path, yaml.safe_dump(spec, sort_keys=False))
