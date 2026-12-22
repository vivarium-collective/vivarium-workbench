"""Version-controlled per-study run-history ledger (Phase 0 / P0.4).

``runs.db`` is gitignored, so completed runs are durable locally but absent from
version control. On every run completion the composite-run path appends a
compact provenance record (who / which commit / when / outcome) to a
git-TRACKABLE ``studies/<slug>/runs/history.jsonl`` so a study's past runs are
retained in history and travel with the repo.

The file is written, not committed here: version control comes from the file
being tracked (unlike runs.db) and committed by the workbench's
authoring-action git flow or the user — matching the current architecture where
run commits are deferred under the FastAPI seam, and avoiding a commit per run
(a sweep would otherwise spam the history).
"""
from __future__ import annotations

import json
from pathlib import Path


def append_run_history(study_dir, record: dict) -> Path | None:
    """Append one run-provenance ``record`` (a JSON-serialisable dict) as a line
    to ``<study_dir>/runs/history.jsonl``, creating the file and its ``runs/``
    parent if absent. Returns the ledger path, or ``None`` when ``study_dir`` is
    falsy (a run with no study — nothing to retain in a study's history).

    Idempotent per ``record["run_id"]``: a run already present in the ledger is
    not appended again (a duplicate completion is a no-op). Best-effort: any IO
    failure returns ``None`` rather than raising, so ledgering never blocks a
    run from completing.
    """
    if not study_dir:
        return None
    study_dir = Path(study_dir)
    hist = study_dir / "runs" / "history.jsonl"
    run_id = record.get("run_id")
    try:
        hist.parent.mkdir(parents=True, exist_ok=True)
        # Idempotency: skip a run already recorded in this ledger.
        if run_id and hist.exists():
            for line in hist.read_text(encoding="utf-8").splitlines():
                try:
                    if json.loads(line).get("run_id") == run_id:
                        return hist
                except ValueError:
                    continue  # tolerate a malformed line, keep scanning
        with hist.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
        return hist
    except Exception:  # noqa: BLE001 — never block a run on ledger IO
        return None
