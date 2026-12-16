"""Copy a compose-api run's parquet store into a study (docs/backend-compose-api.md, "Runs that write a parquet store").

A batch run records itself as a hive, ``output/…/{history,configuration,success}/experiment_id=…``, of gigabytes. Its
``results.zip`` cannot carry it here: compose-api's client returns an archive as bytes in memory. compose-api also
lists every file under ``output/`` as a dataset, with its size and sha256, so the files are copied one at a time into
a staging folder, each checked before it gets its name, and the whole folder is moved into the study once it is
complete. A file already staged is not fetched again, so a copy that stopped resumes where it was.

This module lists, plans, fetches and reads the store; ``remote_run_compose.land`` records the run.

Everything stays in one folder until the run is recorded: the staging folder, which names itself in ``.landing.json``
before it moves, so a copy that stopped at any point finds its folder again and records the run once.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from compose_api_client.ext import ComposeSession

#: How long one landing request keeps fetching before it answers with its progress; the caller then asks again.
SLICE_SECONDS = 20.0
#: Free disk space asked for before fetching, as a multiple of the bytes still to fetch.
DISK_MARGIN = 1.1

_HIVE_DIRS = ("history", "configuration", "success")
#: One row file of a ParquetEmitter history; ``root`` is the folder that holds ``history/``.
_HISTORY_FILE = re.compile(r"^(?P<root>output/(?:[^/]+/)*?)history/experiment_id=[^/]+/.+\.pq$")
_SEED = re.compile(r"(?:^|/)lineage_seed=(\d+)/")
_PARTITION = re.compile(r"/variant=([^/]+)/lineage_seed=([^/]+)/generation=([^/]+)/agent_id=([^/]+)/")
#: compose-api announces a results folder it does not walk as ONE dataset, with no checksum (job_script ``manifest``).
_DIRECTORY_STORES = (".zarr", ".fenics")
#: The job announces its log after every file it left, so a listing that holds it is complete.
_LAST_ANNOUNCED = "job.out"
#: How long a stopped run's listing must have been quiet before it is landed: the job script writes its manifest at
#: the trap and again after the simulator exits, and compose-api's ingester waits up to 300 s for a manifest.
STOPPED_GRACE = 300.0
#: Written into the run's folder: which compose run it holds and the name it was given. Git ignores the folder.
MARKER = ".landing.json"


class StoreLandingError(Exception):
    """Why a store cannot be copied: the words and the HTTP status the landing answers."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class RunFile:
    dataset_id: str
    path: str  # as the run listed it: output/…
    target: str  # where it lands, relative to the run's folder
    size: int
    sha256: str


@dataclass(frozen=True)
class Plan:
    files: "tuple[RunFile, ...]"
    not_copied: "tuple[str, ...]"  # directory stores, which have no single file to fetch

    @property
    def bytes(self) -> int:
        return sum(f.size for f in self.files)


def list_run_files(session: "ComposeSession", simulation_id: int) -> "list[Any]":
    """Every dataset compose-api lists for the run, those whose file it no longer has included (``available`` false:
    the listing leaves them out unless asked, and a copy without them must not pass for the whole run)."""
    rows: "list[Any]" = []
    for available in (True, False):
        offset = 0
        while True:
            page = session.datasets(simulation_id=simulation_id, available=available, limit=1000, offset=offset)
            rows.extend(page.datasets)
            following = page.next_offset
            if not isinstance(following, int) or following <= offset:
                break
            offset = following
    return rows


def _quiet_for(datasets: "list[Any]") -> "float | None":
    """Seconds since compose-api last changed the listing, or None when no row says."""
    stamps = []
    for d in datasets:
        raw = getattr(d, "updated_at", None)
        if isinstance(raw, str):
            try:
                stamps.append(datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp())
            except ValueError:
                continue
    return time.time() - max(stamps) if stamps else None


def plan_store(datasets: "list[Any]", *, ok: bool) -> "Plan | None":
    """What to copy, or None for a run that lists no parquet history (it lands from its archive).

    Everything the run wrote under ``output/`` is copied: the store itself as the run folder's ``history/``,
    ``configuration/`` and ``success/``, and every other file under ``outputs/``. ``results.zip`` repeats those
    files and the input and the log are not results, so none of the three is copied. Raises
    :class:`StoreLandingError` for a listing that is not complete yet, or that cannot be copied safely.

    The job announces its input first, what it left under ``output/`` (and ``results.zip``) next and its log last,
    and compose-api lists them as its manifest arrives. So before the log is listed a completed run is not yet
    listed (its archive is never read to find out: ``ok``), and a stopped run that has listed files is part-way
    through. A stopped run's manifest is written twice, at the trap and after the simulator exits, so it is landed
    only when its listing has been quiet for :data:`STOPPED_GRACE`."""
    logged = any(d.path == _LAST_ANNOUNCED for d in datasets)
    listed_files = any(d.path == "results.zip" or d.path.startswith("output/") for d in datasets)
    quiet = _quiet_for(datasets)
    if (not logged and (ok or listed_files)) or (not ok and datasets and quiet is not None and quiet < STOPPED_GRACE):
        raise StoreLandingError("compose-api is still listing this run's files; ask again shortly", 409)
    history = [d.path for d in datasets if _HISTORY_FILE.match(d.path)]
    roots = sorted({_HISTORY_FILE.match(path)["root"] for path in history})
    if not roots:
        return None
    if len(roots) > 1:
        raise StoreLandingError(f"this run wrote several parquet stores ({', '.join(roots)}); which is the run?", 422)
    if len(seeds := sorted({int(m[1]) for path in history if (m := _SEED.search(path))})) > 1:
        raise StoreLandingError(
            f"this run holds seeds {', '.join(map(str, seeds))} in one store, and the charts read a store as one "
            "lineage, so the seeds would run together; run each seed as its own job", 422)
    parts = [m.groups() for path in history if (m := _PARTITION.search(path))]
    agents: "dict[tuple[str, str, str], set[str]]" = {}
    for variant, seed, generation, agent in parts:
        agents.setdefault((variant, seed, generation), set()).add(agent)
    if len({v for v, *_ in parts}) > 1 or any(len(a) > 1 for a in agents.values()):
        raise StoreLandingError(
            "this run holds several variants, or several cells in one generation, in one store, and the charts read "
            "a store as one lineage, so their rows would run together; run each variant as its own job", 422)
    (root,) = roots
    files: "dict[str, RunFile]" = {}
    not_copied: "list[str]" = []
    for d in datasets:
        parts = d.path.split("/")
        if parts[0] != "output" or len(parts) < 2:
            continue
        # The paths come from the run's own code: none of them may name anything outside the run's folder.
        if any(p in ("", ".", "..") or "\\" in p or "\x00" in p for p in parts):
            raise StoreLandingError(f"the run lists a file with an unsafe path: {d.path!r}", 422)
        if d.available is False:
            raise StoreLandingError(f"compose-api no longer has {d.path}", 422)
        size, digest = d.size_bytes, d.sha256
        if not isinstance(digest, str) and d.path.endswith(_DIRECTORY_STORES):
            not_copied.append(d.path)
            continue
        if not isinstance(digest, str) or not isinstance(size, int):
            raise StoreLandingError(f"compose-api lists no size and checksum for {d.path}", 422)
        inside = d.path[len(root):] if d.path.startswith(root) else ""
        target = inside if inside.split("/")[0] in _HIVE_DIRS else "outputs/" + "/".join(parts[1:])
        files[target] = RunFile(dataset_id=d.id, path=d.path, target=target, size=size, sha256=digest)
    return Plan(files=tuple(files[k] for k in sorted(files)), not_copied=tuple(sorted(not_copied)))


def _is_staged(stage: Path, f: RunFile) -> bool:
    """A file gets its name only after its bytes were checked, so its name and size are enough to trust it."""
    target = stage / f.target
    return target.is_file() and target.stat().st_size == f.size


def staged(stage: Path, plan: Plan) -> "tuple[int, int]":
    """``(files, bytes)`` of ``plan`` already in ``stage``."""
    done = [f for f in plan.files if _is_staged(stage, f)]
    return len(done), sum(f.size for f in done)


_locks: "dict[str, threading.Lock]" = {}


def lock_for(stage: Path) -> threading.Lock:
    """One copy into a staging folder at a time (two clicks, two tabs)."""
    return _locks.setdefault(str(stage), threading.Lock())


def fetch(session: "ComposeSession", plan: Plan, stage: Path, *, seconds: float) -> "tuple[int, int]":
    """Fetch files not yet in ``stage`` for up to ``seconds`` (always at least one); ``(files, bytes)`` now there.

    Refused before anything is fetched when the disk cannot take what is left."""
    todo = [f for f in plan.files if not _is_staged(stage, f)]
    stage.mkdir(parents=True, exist_ok=True)
    # Gigabytes inside a workspace that is a git repository: ignored from the first file, not once the copy is whole.
    (stage / ".gitignore").write_text("*\n", encoding="utf-8")
    needed = sum(f.size for f in todo)
    free = shutil.disk_usage(stage).free
    if needed * DISK_MARGIN > free:
        raise StoreLandingError(
            f"this run's files need {needed / 1e9:.2f} GB and the workspace's disk has {free / 1e9:.2f} GB free "
            f"({DISK_MARGIN:.0%} of the need is asked for)", 409)
    ends_at = time.monotonic() + seconds
    for i, f in enumerate(todo):
        if i and time.monotonic() >= ends_at:
            break
        content = session.dataset_content(f.dataset_id)
        if len(content) != f.size or hashlib.sha256(content).hexdigest() != f.sha256:
            raise StoreLandingError(f"{f.path} does not match its listed size and checksum; the run is not landed", 502)
        target = stage / f.target
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        part.write_bytes(content)
        os.replace(part, target)
    return staged(stage, plan)


@dataclass(frozen=True)
class Store:
    rows: int  # history rows: the run's step count
    seeds: "tuple[int, ...]"  # the lineage seeds the history holds
    batch: "dict[str, int]"  # seed, n_seeds, n_generations as the run's own workflow_config.json records them
    unreadable: "tuple[str, ...]"  # parquet files a stopped run left half written, removed from the folder


def read_store(stage: Path, *, complete: bool) -> Store:
    """Read the staged store. Every parquet file must open; a run that stopped may have left one half written, which
    is removed (the hive readers read every file of a partition) and named. A completed run may not."""
    import polars as pl

    rows = 0
    seeds: "set[int]" = set()
    unreadable: "list[str]" = []
    for part in _HIVE_DIRS:
        for path in sorted((stage / part).rglob("*.pq")):
            name = path.relative_to(stage).as_posix()
            try:
                count = pl.scan_parquet(path, hive_partitioning=False, glob=False).select(pl.len()).collect().item()
            except pl.exceptions.PolarsError as e:
                if complete:
                    raise StoreLandingError(f"{name} is not a readable parquet file: {e}", 422) from e
                path.unlink()
                unreadable.append(name)
                continue
            except OSError as e:  # the disk, not the file: nothing is deleted for it
                raise StoreLandingError(f"{name} could not be read ({e}); ask again shortly", 503) from e
            if part == "history":
                rows += count
                if found := _SEED.search(name):
                    seeds.add(int(found[1]))
    if not rows:
        raise StoreLandingError("the run's parquet history holds no rows", 409)
    return Store(rows=rows, seeds=tuple(sorted(seeds)), batch=_batch_settings(stage), unreadable=tuple(unreadable))


def _batch_settings(stage: Path) -> "dict[str, int]":
    """``{seed, n_seeds, n_generations}`` from the batch's own record of what it ran; what it does not say is left out."""
    for path in sorted((stage / "outputs").rglob("workflow_config.json")):
        try:
            config = json.loads(path.read_text(encoding="utf-8"))["config"]
        except (ValueError, KeyError, TypeError, OSError):
            continue
        names = {"seed": "lineage_seed", "n_seeds": "n_init_sims", "n_generations": "generations"}
        return {k: config[v] for k, v in names.items() if isinstance(config.get(v), int)}
    return {}


def seed_label(seeds: "tuple[int, ...]") -> str:
    """``"seed 2"``; empty when the history names none (a store holds one seed: :func:`plan_store`)."""
    return f"seed {seeds[0]}" if seeds else ""


def write_marker(folder: Path, run_id: str, landed: str) -> None:
    """Name the folder's run before it moves, so that a stop at any later point can be picked up."""
    tmp = folder / (MARKER + ".part")
    tmp.write_text(json.dumps({"run_id": run_id, "landed": landed}), encoding="utf-8")
    os.replace(tmp, folder / MARKER)


def chosen_name(folder: Path) -> "str | None":
    """The name an earlier try gave this run, or None."""
    try:
        landed = json.loads((folder / MARKER).read_text(encoding="utf-8")).get("landed")
    except (ValueError, OSError, AttributeError):
        return None
    return landed if isinstance(landed, str) else None


def moved_folder(parquet_runs: Path, run_id: str) -> "Path | None":
    """The folder of an earlier try for compose run ``run_id`` that stopped after the move and before the record."""
    if not parquet_runs.is_dir():
        return None
    for folder in sorted(parquet_runs.iterdir()):
        try:
            if json.loads((folder / MARKER).read_text(encoding="utf-8")).get("run_id") == run_id:
                return folder
        except (ValueError, OSError, AttributeError):
            continue
    return None


def emitter_states(stage: Path) -> "Path | None":
    """The run's ``results_*.pber`` when it recorded more than the time: a study's declared observables, which the
    study's own run store holds as well as the parquet store."""
    found = sorted((stage / "outputs").glob("results_*.pber"))
    if len(found) != 1:
        return None
    try:
        history = json.loads(found[0].read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    if not isinstance(history, dict):
        return None
    recorded = any(isinstance(state, dict) and set(state) - {"global_time"}
                   for states in history.values() if isinstance(states, list) for state in states)
    return found[0] if recorded else None
