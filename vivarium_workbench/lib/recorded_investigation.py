"""Land recorded external executions in the canonical Workbench workspace.

The exporter, not this importer, knows about the simulation engine. The
interchange contains original stable IDs, observed scalar samples, optional
explicitly labelled preview arrays, and recorded discovery evidence. No
execution, reinterpretation of evidence, or synthetic samples occur here.

CLI: python -m vivarium_workbench.lib.recorded_investigation bundle.json.gz NEW_WORKSPACE
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import tempfile
import time
from pathlib import Path

import yaml

from viva_core.recorded_investigation import FORMAT, SLUG, validate_bundle

# Re-exported for vivarium_workbench.lib.mcp_study (redundant alias = intentional re-export).
from viva_core.recorded_investigation import read_recorded_evidence as read_recorded_evidence

def _json(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"))

def _write_yaml(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def import_recorded_workspace(bundle: dict, destination: Path) -> Path:
    """Import a new immutable snapshot workspace atomically (never overwrite)."""
    from vivarium_workbench.lib import composite_runs as cr
    from vivarium_workbench.lib.investigations import load_spec

    inv = validate_bundle(bundle)
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".recorded-", dir=destination.parent))
    try:
        imported_at = time.time()
        _write_yaml(stage / "workspace.yaml", {
            "name": bundle["workspace"], "description": "Read-only recorded investigation",
            "recorded_snapshot": True, "layout": {"studies": "studies", "investigations": "investigations"},
        })
        inv_dir = stage / "investigations" / inv
        inv_spec = {**bundle["investigation"], "recorded_snapshot": True,
                    "recorded_evidence": SLUG}
        _write_yaml(inv_dir / "investigation.yaml", inv_spec)
        evidence = {"format": FORMAT, "investigation": inv, "scope": bundle["scope"],
                    "source": bundle["source"], "cycles": bundle["cycles"],
                    "run_count": len(bundle["runs"]), "read_only": True}
        (inv_dir / SLUG).write_text(_json(evidence), encoding="utf-8")
        for spec in bundle["studies"]:
            slug = spec["name"]
            folder = stage / "studies" / slug
            runs = [r for r in bundle["runs"] if r["study"] == slug]
            embed = {"name": "Recorded execution explorer", "url": f"/reports/figures/{slug}/recorded-evidence.html",
                     "description": "Recorded campaign evidence and original execution inspector", "run_id": None}
            _write_yaml(folder / "study.yaml", {**spec, "recorded_snapshot": True, "investigation": inv,
                                              "embed_visualizations": [*(spec.get("embed_visualizations") or []), embed]})
            load_spec(folder / "study.yaml")
            conn = cr.connect(folder / "runs.db")
            try:
                cr.ensure_history_table(conn)
                for r in runs:
                    rid = r["run_id"]
                    # Workbench's legacy metadata requires started_at. Arrival
                    # time is explicitly labelled in the manifest; it is NOT
                    # the original simulation's start or end time.
                    started = r.get("started_at") or imported_at
                    completed = r.get("completed_at") or imported_at
                    manifest = {
                        "origin": "recorded-import", "study": slug, "investigation": inv,
                        "read_only": True, "source_run_id": rid,
                        "source_timestamps_available": bool(r.get("started_at") and r.get("completed_at")),
                        "imported_at": imported_at, "provenance": r["provenance"],
                        "effective_params": r["params"], "emitter": "sqlite",
                    }
                    n_steps = r["samples"][-1]["step"]
                    cr.save_metadata(conn, spec_id=r["model"], run_id=rid, params=r["params"],
                                     label=r["label"], started_at=started, n_steps=n_steps,
                                     manifest=manifest)
                    conn.executemany("INSERT INTO history(simulation_id,step,global_time,state) VALUES(?,?,?,?)",
                        [(rid, row["step"], row["time"], _json(row["state"])) for row in r["samples"]])
                    conn.execute("UPDATE runs_meta SET status='completed',completed_at=?,progress_step=? WHERE run_id=?",
                                 (completed, n_steps, rid))
                conn.commit()
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()
            # Conventional cross-study report figures, not a second result store.
            from vivarium_workbench.lib.recorded_figure import recorded_study_figure
            cycle = next((c for c in bundle["cycles"] if c["id"] == spec.get("recorded_evidence_cycle")), None)
            figure = stage / "reports" / "figures" / slug / "recorded-evidence.html"
            figure.parent.mkdir(parents=True, exist_ok=True)
            figure.write_text(recorded_study_figure(cycle, runs), encoding="utf-8")
        # Content fingerprint of the canonical source bundle, not a new run ID.
        (stage / "recorded-import.json").write_text(_json({
            "format": FORMAT, "source_sha256": hashlib.sha256(_json(bundle).encode()).hexdigest(),
            "run_count": len(bundle["runs"]), "imported_at": imported_at,
        }), encoding="utf-8")
        stage.rename(destination)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    op = gzip.open if args.bundle.suffix == ".gz" else open
    with op(args.bundle, "rt", encoding="utf-8") as stream:
        bundle = json.load(stream)
    print(import_recorded_workspace(bundle, args.workspace))


if __name__ == "__main__":
    main()
