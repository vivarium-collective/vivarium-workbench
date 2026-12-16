"""Landing a compose-api run that wrote a parquet store: its files are copied one at a time, not as one archive.

The listing is production's own (``datasets_14361_batch.json``, a batch run's 25 datasets: the paths, kinds and which
of them carry no checksum). The bytes are made here, small, with the listed size and sha256 rewritten to match them;
the history, configuration and success files are real parquet, so the workbench's own readers read what is landed.
This proves the workbench's side only: that compose-api serves these files is proven by copying a real run.
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import shutil
import sqlite3
import subprocess
import uuid
import zipfile
from urllib.parse import parse_qs, urlsplit

import polars as pl
import pytest

from test_backend_dispatch_compose import (  # noqa: F401 -- the fixtures
    COMPOSITE, FIX, RUN_ID, SIM_ID, _hpcrun, _name, backend_env, stub, ws)
from vivarium_workbench.lib import explorer_data
from vivarium_workbench.lib import remote_run_compose as rc
from vivarium_workbench.lib import remote_run_store_landing as store
from vivarium_workbench.lib import simulations_index
from vivarium_workbench.lib.study_charts import _latest_parquet_for_study

LISTING = json.loads((FIX / "datasets_14361_batch.json").read_text(encoding="utf-8"))
ROOT = "output/batch_baseline/baseline/"
HISTORY = ROOT + "history/experiment_id=baseline/variant=0/lineage_seed=0/generation=0/agent_id=0/61.pq"
PBER = next(d["path"] for d in LISTING if d["path"].endswith(".pber"))
ROWS = 7
#: What the landing itself puts in a run's folder, besides the run's own files.
STORE_NOTES = (".gitignore", ".landing.json")


def _parquet(**columns) -> bytes:
    out = io.BytesIO()
    pl.DataFrame(columns).write_parquet(out)
    return out.getvalue()


def _contents(seed: int = 0, *, observables: bool = False) -> "dict[str, bytes]":
    """``{dataset path: bytes}`` for every dataset of the real listing that has a file, for one lineage seed."""
    settings = json.loads((FIX / "workflow_config_14361.json").read_text(encoding="utf-8"))
    settings["config"]["lineage_seed"] = seed
    out = {}
    for row in LISTING:
        path = row["path"].replace("lineage_seed=0", f"lineage_seed={seed}")
        if path.endswith(".pq"):
            if "/history/" in path:
                out[path] = _parquet(global_time=[float(i) for i in range(ROWS)])
            else:
                out[path] = _parquet(study_slug=["demo"], investigation_slug=[""])
        elif path.endswith("workflow_config.json"):
            out[path] = json.dumps(settings).encode()
        elif path.endswith(".pber"):
            state = {"global_time": 0.0, **({"stores": {"level": 1}} if observables else {})}
            out[path] = json.dumps({"emitter": [state]}).encode()
        elif path.endswith("analysis.json"):
            out[path] = b"{}"
        elif path != "job.out":
            out[path] = path.encode()
    return out


def _rows(contents: "dict[str, bytes]", *, without: "tuple[str, ...]" = ()) -> "tuple[list[dict], dict[str, bytes]]":
    """The listing as served for ``contents``, and ``{dataset id: bytes}``."""
    rows, files = [], {}
    for row in LISTING:
        path = row["path"].replace("lineage_seed=0", next(
            (p.split("/")[-4] for p in contents if "/history/" in p and p.endswith(".pq")), "lineage_seed=0"))
        if path in without:
            continue
        row = {**row, "id": str(uuid.uuid5(uuid.NAMESPACE_URL, path)), "path": path, "simulation_id": SIM_ID}
        if path in contents:
            row["size_bytes"] = len(contents[path])
            row["sha256"] = hashlib.sha256(contents[path]).hexdigest()
            files[row["id"]] = contents[path]
        rows.append(row)
    return rows, files


def _serve(stub, contents, *, rows=None, status: str = "completed", altered: "dict[str, bytes] | None" = None,
           page_size: int = 1000):
    """Serve the run's status, record, listing and files. ``altered``: ``{path: bytes}`` served in place of the listed
    content. The listing is paged as compose-api pages it (``offset``, ``next_offset``): the files it has unless
    ``available=false`` asks for the ones it no longer has. Returns the count of fetches per dataset id."""
    listed, files = _rows(contents)
    listed = listed if rows is None else rows
    for path, body in (altered or {}).items():
        files[str(uuid.uuid5(uuid.NAMESPACE_URL, path))] = body
    stub.respond("GET", "/results/simulation/status", 200, _hpcrun(status))
    stub.respond("GET", "/simulations/{simulation_id}", 200,
                 {"simulation_id": SIM_ID, "experiment_id": "exp-1", "simulator_id": 282, "container_def_hash": "h",
                  "status": status, "simulator": "viva-pde-particle"})
    fetched: "collections.Counter[str]" = collections.Counter()
    # Served again in one test, the stub keeps one layer over its own handler, not one over the last.
    handle = stub.__dict__.setdefault("own_handle", stub.handle)

    def with_content(method, raw_path, raw_body, content_type=None):
        parts = raw_path.split("?")[0].split("/")
        if method == "GET" and parts[1:] == ["datasets"]:
            query = parse_qs(urlsplit(raw_path).query)
            offset = int(query.get("offset", ["0"])[0])
            found = [r for r in listed if r.get("available", True) is (query["available"][0] == "true")]
            chunk = found[offset:offset + page_size]
            following = offset + page_size if offset + page_size < len(found) else None
            stub.respond("GET", "/datasets", 200, {"datasets": chunk, "total": len(found), "next_offset": following})
        if method == "GET" and parts[1] == "datasets" and parts[-1] == "content":
            fetched[parts[2]] += 1
            stub.respond_bytes("GET", "/datasets/{dataset_id}/content", 200, files[parts[2]],
                               "application/octet-stream")
        return handle(method, raw_path, raw_body, content_type)

    stub.handle = with_content
    return fetched


@pytest.fixture
def compose(ws, stub, backend_env):
    _name(backend_env, stub.url)
    return ws, stub


def _land(ws):
    return rc.land(ws, {"study": "demo", "simulation_id": RUN_ID})


def _record(ws, run_id):
    with sqlite3.connect(ws / "studies" / "demo" / "runs.db") as db:
        db.row_factory = sqlite3.Row
        return db.execute("SELECT * FROM runs_meta WHERE run_id = ?", (run_id,)).fetchone()


def _nothing_is_landed(ws):
    study = ws / "studies" / "demo"
    assert not (study / "parquet-runs").exists() or list((study / "parquet-runs").iterdir()) == []
    if (study / "runs.db").is_file():
        with sqlite3.connect(study / "runs.db") as db:
            assert db.execute("SELECT count(*) FROM runs_meta").fetchone()[0] == 0


def test_a_batch_runs_files_become_one_parquet_run_the_workbench_reads(compose):
    """Falsifies: the run landed from its archive (nothing of the store), a file left out or misplaced, a second row in
    the Runs table, a step count that is not the history's rows, seed and settings not recorded or not in the label."""
    ws, stub = compose
    contents = _contents(seed=2)
    fetched = _serve(stub, contents)
    answer, status = _land(ws)
    assert status == 200, answer
    landed = answer["run_id"]
    assert answer == {"run_id": landed}

    run = ws / "studies" / "demo" / "parquet-runs" / landed
    got = {p.relative_to(run).as_posix(): p.read_bytes() for p in run.rglob("*") if p.is_file()}
    assert got.pop(".gitignore") == b"*\n"
    assert json.loads(got.pop(".landing.json"))["run_id"] == RUN_ID
    expected = {}
    for path, body in contents.items():
        if path.startswith(ROOT):
            expected[path.removeprefix(ROOT)] = body
        elif path.startswith("output/"):
            expected["outputs/" + path.removeprefix("output/")] = body
    assert got == expected, "every file the run wrote under output/, and nothing else"
    assert len(fetched) == len(expected) and set(fetched.values()) == {1}
    assert stub.calls_to("get-simulation-results-file") == [], "the archive is never read"
    assert not (ws / ".pbg" / "landing" / "demo" / RUN_ID).exists()

    row = _record(ws, landed)
    assert (row["status"], row["n_steps"]) == ("completed", ROWS)
    assert row["label"].endswith(", seed 2"), row["label"]
    params = json.loads(row["params_json"])
    assert params["store_path"] == str(run)
    assert {k: params["compose"][k] for k in ("run_id", "seed", "n_seeds", "n_generations")} == {
        "run_id": RUN_ID, "seed": 2, "n_seeds": 1, "n_generations": 1}
    assert _latest_parquet_for_study(ws / "studies" / "demo") == run / "history"
    # the Composite Explorer reads the run from its recorded store path
    series = explorer_data.get_series(params["store_path"], [("global_time", None)], workspace=ws)
    assert series["time"] == [float(i) for i in range(ROWS)], "the explorer sees the landed run's history"
    assert explorer_data._parquet_config_meta(run / "history") == {}
    listed = [r for r in simulations_index.build_simulations_data(ws, include_remote=False)["simulations"]
              if r.get("study_slug") == "demo"]
    assert [(r["run_id"], r["status"], r["emitter"]) for r in listed] == [(landed, "completed", "parquet")]
    assert listed[0]["ran_on"]

    assert _land(ws) == ({"run_id": landed, "already_landed": True}, 200)
    assert set(fetched.values()) == {1}


def test_a_long_copy_answers_its_progress_and_carries_on_where_it_was(compose, monkeypatch):
    """Falsifies: one request holding the whole copy, a file fetched twice, anything visible to a reader or recorded
    before the last file."""
    ws, stub = compose
    contents = _contents()
    fetched = _serve(stub, contents)
    monkeypatch.setattr(store, "SLICE_SECONDS", 0)
    files = sum(1 for p in contents if p.startswith("output/"))
    total = sum(len(b) for p, b in contents.items() if p.startswith("output/"))
    for done in range(1, files):
        answer, status = _land(ws)
        assert status == 202, answer
        assert (answer["landing"], answer["files_done"], answer["files"], answer["bytes"]) == (True, done, files, total)
        assert 0 < answer["bytes_done"] < total
        _nothing_is_landed(ws)
    answer, status = _land(ws)
    assert status == 200, answer
    assert len(fetched) == files and set(fetched.values()) == {1}


def test_a_second_request_while_one_copies_answers_progress_and_fetches_nothing(compose):
    """Falsifies: two copies writing one staging folder."""
    ws, stub = compose
    fetched = _serve(stub, _contents())
    lock = store.lock_for(ws.resolve() / ".pbg" / "landing" / "demo" / RUN_ID)
    with lock:
        answer, status = rc.land(ws.resolve(), {"study": "demo", "simulation_id": RUN_ID})
    assert (status, answer["files_done"]) == (202, 0)
    assert not fetched


def test_a_file_that_does_not_match_its_checksum_is_not_landed_and_the_rest_is_kept(compose):
    """Falsifies: accepting corrupt bytes, a half landing a reader can see, starting again from the first file."""
    ws, stub = compose
    contents = _contents()
    fetched = _serve(stub, contents, altered={HISTORY: b"x" * len(contents[HISTORY])})
    answer, status = _land(ws)
    assert status == 502 and "checksum" in answer["error"], answer
    _nothing_is_landed(ws)
    before = dict(fetched)
    fetched = _serve(stub, contents)
    assert _land(ws)[1] == 200
    bad = str(uuid.uuid5(uuid.NAMESPACE_URL, HISTORY))
    assert bad in fetched
    assert not (set(fetched) & (set(before) - {bad})), "the files that had arrived are not fetched again"


def test_a_disk_without_room_is_refused_with_both_numbers_before_anything_is_fetched(compose, monkeypatch):
    ws, stub = compose
    fetched = _serve(stub, _contents())
    usage = shutil.disk_usage(ws)
    monkeypatch.setattr(store.shutil, "disk_usage", lambda _: usage._replace(free=10))
    answer, status = _land(ws)
    assert status == 409 and "GB" in answer["error"] and "free" in answer["error"], answer
    assert not fetched
    _nothing_is_landed(ws)


def test_a_listing_that_is_not_complete_yet_is_not_copied(compose):
    """compose-api announces the job's log last. Falsifies: copying the part of a run that had been listed."""
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents, without=("job.out",))
    fetched = _serve(stub, contents, rows=rows)
    answer, status = _land(ws)
    assert status == 409 and "still listing" in answer["error"], answer
    assert not fetched
    _nothing_is_landed(ws)


@pytest.mark.parametrize("path", ["output/../../escape.json", "output//etc/passwd", "output/a/./b", "output/a\\b"])
def test_a_listed_path_that_could_leave_the_runs_folder_is_refused_before_anything_is_fetched(compose, path):
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents)
    rows.append({**rows[1], "id": str(uuid.uuid4()), "path": path, "size_bytes": 1, "sha256": "0" * 64})
    fetched = _serve(stub, contents, rows=rows)
    answer, status = _land(ws)
    assert status == 422 and "unsafe path" in answer["error"], answer
    assert not fetched
    _nothing_is_landed(ws)


def test_a_directory_store_is_named_as_not_copied(compose):
    """compose-api lists a zarr store as one dataset with no checksum and no single file to fetch."""
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents)
    zarr = "output/batch_baseline/baseline_v0_s0.zarr"
    rows.append({**rows[1], "id": str(uuid.uuid4()), "path": zarr, "size_bytes": 10, "sha256": None})
    _serve(stub, contents, rows=rows)
    answer, status = _land(ws)
    assert status == 200 and answer["not_copied"] == [zarr], answer
    assert json.loads(_record(ws, answer["run_id"])["params_json"])["compose"]["not_copied"] == [zarr]


def test_a_run_compose_api_no_longer_has_every_file_of_is_refused(compose):
    """The listing leaves such a file out unless asked. Falsifies: a partial copy passing for the whole run."""
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents)
    next(r for r in rows if r["path"] == HISTORY)["available"] = False
    fetched = _serve(stub, contents, rows=rows)
    answer, status = _land(ws)
    assert status == 422 and "no longer has" in answer["error"], answer
    assert not fetched
    _nothing_is_landed(ws)
    assert [c.query["available"] for c in stub.calls_to("list-datasets")] == [["true"], ["false"]]


def test_two_seeds_run_as_two_jobs_land_side_by_side(compose):
    """Falsifies: one seed's landing replacing another's (the shape of an earlier multi-seed bug)."""
    ws, stub = compose
    _serve(stub, _contents(seed=0))
    first = _land(ws)[0]["run_id"]
    _serve(stub, _contents(seed=1))
    second = rc.land(ws, {"study": "demo", "simulation_id": f"compose-{SIM_ID + 1}"})[0]["run_id"]
    assert first != second
    labels = [_record(ws, r)["label"] for r in (first, second)]
    assert [label.rsplit(", ", 1)[1] for label in labels] == ["seed 0", "seed 1"]
    study = ws / "studies" / "demo" / "parquet-runs"
    assert sorted(p.name for p in study.iterdir()) == sorted([first, second])
    for run_id, seed in ((first, 0), (second, 1)):
        assert list((study / run_id / "history").rglob("*.pq"))[0].as_posix().count(f"lineage_seed={seed}") == 1


def test_a_stopped_runs_store_lands_as_partial_without_its_half_written_file(compose):
    """Falsifies: a cut-off run keeping nothing, or keeping a file that breaks every reader of the folder."""
    ws, stub = compose
    contents = _contents()
    cut = HISTORY.replace("61.pq", "62.pq")
    contents[cut] = b"PAR1 cut off"
    rows, files = _rows(contents)
    rows.append({**next(r for r in rows if r["path"] == HISTORY), "id": str(uuid.uuid5(uuid.NAMESPACE_URL, cut)),
                 "path": cut, "size_bytes": len(contents[cut]), "sha256": hashlib.sha256(contents[cut]).hexdigest()})
    _serve(stub, contents, rows=rows, status="cancelled", altered={cut: contents[cut]})
    answer, status = _land(ws)
    name = cut.removeprefix(ROOT)
    assert status == 200 and answer["partial"] and answer["status"] == "cancelled", answer
    assert answer["not_copied"] == [name]
    run = ws / "studies" / "demo" / "parquet-runs" / answer["run_id"]
    assert not (run / name).exists()
    assert (_record(ws, answer["run_id"])["status"], _record(ws, answer["run_id"])["n_steps"]) == ("cancelled", ROWS)


def test_a_completed_run_with_an_unreadable_parquet_file_is_refused(compose):
    ws, stub = compose
    contents = _contents()
    contents[HISTORY] = b"PAR1 not parquet"
    _serve(stub, contents)
    answer, status = _land(ws)
    assert status == 422 and "not a readable parquet file" in answer["error"], answer
    _nothing_is_landed(ws)


@pytest.mark.parametrize("observables", [False, True], ids=["time-only", "observables"])
def test_the_run_store_holds_the_emitters_history_only_when_it_recorded_something(compose, observables):
    ws, stub = compose
    _serve(stub, _contents(observables=observables))
    landed = _land(ws)[0]["run_id"]
    with sqlite3.connect(ws / "studies" / "demo" / "runs.db") as db:
        have = db.execute("SELECT name FROM sqlite_master WHERE name = 'history'").fetchone()
        count = db.execute("SELECT count(*) FROM history WHERE simulation_id = ?", (landed,)).fetchone()[0] if have else 0
    assert count == (1 if observables else 0)


def test_a_record_that_fails_leaves_nothing_visible_and_keeps_the_files(compose, monkeypatch):
    ws, stub = compose
    fetched = _serve(stub, _contents())
    real = rc._record_landed

    def fails(*a, **k):
        raise RuntimeError("the run store is locked")

    monkeypatch.setattr(rc, "_record_landed", fails)
    with pytest.raises(RuntimeError, match="locked"):
        _land(ws)
    _nothing_is_landed(ws)
    monkeypatch.setattr(rc, "_record_landed", real)
    assert _land(ws)[1] == 200
    assert set(fetched.values()) == {1}


@pytest.mark.parametrize("listed", ["input-only", "nothing"])
def test_a_completed_run_whose_log_is_not_listed_yet_never_has_its_archive_read(compose, listed):
    """After a batch run ends, compose-api lists only its input until the run's manifest arrives (the gap was 49 s on
    production run 14361). Falsifies: reading the whole results archive into memory to find that out."""
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents)
    rows = [r for r in rows if r["kind"] == "input"] if listed == "input-only" else []
    fetched = _serve(stub, contents, rows=rows)
    answer, status = _land(ws)
    assert status == 409 and "still listing" in answer["error"], answer
    assert stub.calls_to("get-simulation-results-file") == [] and not fetched
    _nothing_is_landed(ws)


def _announced(rows, when):
    return [{**r, "created_at": when, "updated_at": when} for r in rows]


@pytest.mark.parametrize("history", [True, False], ids=["history-listed", "history-not-yet"])
def test_a_stopped_run_is_landed_only_once_its_listing_has_been_quiet_for_the_grace_period(compose, history):
    """The job script writes its manifest at the trap and again after the simulator exits, so the first listing that
    holds the log may not hold the history. Falsifies: landing a stopped run from the first manifest, for good."""
    import datetime

    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents)
    if not history:
        rows = [r for r in rows if "/history/" not in r["path"]]
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    _serve(stub, contents, rows=_announced(rows, now), status="cancelled")
    answer, status = _land(ws)
    assert status == 409 and "still listing" in answer["error"], answer
    _nothing_is_landed(ws)
    quiet = (datetime.datetime.now(datetime.timezone.utc)
             - datetime.timedelta(seconds=store.STOPPED_GRACE + 60)).isoformat()
    _serve(stub, contents, rows=_announced(rows, quiet), status="cancelled")
    answer, status = _land(ws)
    assert "still listing" not in answer.get("error", ""), answer


@pytest.mark.parametrize("partition", ["variant=0/lineage_seed=0/generation=0/agent_id=0",
                                       "variant=1/lineage_seed=0/generation=0/agent_id=0",
                                       "variant=0/lineage_seed=0/generation=0/agent_id=1"],
                         ids=["control", "second-variant", "second-agent-in-a-generation"])
def test_a_store_that_holds_several_variants_or_agents_in_one_generation_is_refused(compose, partition):
    """The charts read a store as one lineage. Falsifies: rows of two cells run together under one seed."""
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents)
    if "variant=0/lineage_seed=0/generation=0/agent_id=0" not in partition:
        twin = HISTORY.replace("variant=0/lineage_seed=0/generation=0/agent_id=0", partition)
        rows.append({**next(r for r in rows if r["path"] == HISTORY), "id": str(uuid.uuid4()), "path": twin})
    fetched = _serve(stub, contents, rows=rows)
    answer, status = _land(ws)
    if partition.endswith("agent_id=0") and partition.startswith("variant=0"):
        assert status == 200, answer
    else:
        assert status == 422 and "one lineage" in answer["error"], answer
        assert not fetched


def test_a_folder_that_a_stop_left_in_the_study_is_checked_against_the_run_before_it_is_recorded(compose, monkeypatch):
    """Falsifies: a recovered folder with files missing recorded as the whole run."""
    ws, stub = compose
    contents = _contents()
    fetched = _serve(stub, contents)
    stopped = _crash_once(monkeypatch, rc, "_record_landed")
    with pytest.raises(stopped):
        _land(ws)
    (folder,) = (ws / "studies" / "demo" / "parquet-runs").iterdir()
    gone = folder / "history" / HISTORY.removeprefix(ROOT + "history/")
    gone.unlink()
    answer, status = _land(ws)
    assert status == 200, answer
    assert gone.read_bytes() == contents[HISTORY]
    assert fetched[str(uuid.uuid5(uuid.NAMESPACE_URL, HISTORY))] == 2
    assert sum(1 for n in fetched.values() if n == 2) == 1, "only the missing file is fetched again"


def _set_store_path(ws, run_id, path):
    with sqlite3.connect(ws / "studies" / "demo" / "runs.db") as db:
        params = json.loads(db.execute("SELECT params_json FROM runs_meta WHERE run_id = ?", (run_id,)).fetchone()[0])
        params["store_path"] = str(path)
        db.execute("UPDATE runs_meta SET params_json = ? WHERE run_id = ?", (json.dumps(params), run_id))


@pytest.mark.parametrize("where", ["other-study", "other-folder-in-this-study", "the-workspace"])
def test_deleting_a_run_only_removes_the_folder_that_is_its_own(compose, where):
    """Falsifies: a recorded store path that names someone else's folder being deleted with the run."""
    ws, stub = compose
    _serve(stub, _contents())
    landed = _land(ws)[0]["run_id"]
    own = ws / "studies" / "demo" / "parquet-runs" / landed
    elsewhere = {"other-study": ws / "studies" / "other" / "parquet-runs" / landed,
                 "other-folder-in-this-study": ws / "studies" / "demo" / "parquet-runs" / "someone-elses",
                 "the-workspace": ws / "keep" / "parquet-runs" / landed}[where]
    shutil.copytree(own, elsewhere)
    _set_store_path(ws, landed, elsewhere)
    simulations_index.delete_simulation(ws, landed)
    assert elsewhere.is_dir() and own.is_dir()


def test_a_folder_that_another_run_records_too_is_not_deleted_with_this_one(compose):
    """Falsifies: deleting a run taking the data of another run that records the same folder."""
    from vivarium_workbench.lib import composite_runs as cr

    ws, stub = compose
    _serve(stub, _contents())
    landed = _land(ws)[0]["run_id"]
    own = ws / "studies" / "demo" / "parquet-runs" / landed
    conn = cr.connect(ws / "studies" / "demo" / "runs.db")
    cr.save_metadata(conn, spec_id="x", run_id="twin", params={"store_path": str(own)}, label="", started_at=0.0,
                     n_steps=1)
    conn.close()
    simulations_index.delete_simulation(ws, landed)
    assert own.is_dir()


def test_the_explorer_finds_the_configuration_beside_a_history_folder(tmp_path):
    """Falsifies: a run's observable ids lost when its folder is read through its history/."""
    run = tmp_path / "run"
    _hive_file(run)
    config = run / "configuration" / "experiment_id=e" / "variant=0" / "lineage_seed=0" / "generation=0" / "agent_id=0"
    config.mkdir(parents=True)
    pl.DataFrame({"output_metadata__listeners__x": [["a", "b"]]}).write_parquet(config / "config.pq")
    assert explorer_data._parquet_config_meta(run / "history") == {"listeners__x": ["a", "b"]}


def test_the_route_answers_202_while_the_copy_runs(compose, monkeypatch, inproc_client):
    ws, stub = compose
    _serve(stub, _contents())
    monkeypatch.setattr(store, "SLICE_SECONDS", 0)
    client = inproc_client(ws)
    res = client.post("/api/remote-run-land", json={"study": "demo", "simulation_id": RUN_ID})
    assert res.status_code == 202, res.text
    assert res.json()["files_done"] == 1


# --- what an independent review found, and the mutations the first tests let through -------------------------------

def _stage(ws):
    return ws.resolve() / ".pbg" / "landing" / "demo" / RUN_ID


_DISK_USAGE = shutil.disk_usage


def _free(monkeypatch, free: int) -> None:
    monkeypatch.setattr(store.shutil, "disk_usage", lambda path: _DISK_USAGE(path)._replace(free=free))


def _hive_file(folder, seed: int = 0, name: str = "1.pq"):
    path = folder / "history" / "experiment_id=e" / "variant=0" / f"lineage_seed={seed}" / "generation=0" / "agent_id=0" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_parquet(global_time=[0.0, 1.0]))
    return path


def test_the_stage_is_ignored_by_git_from_its_first_file(compose, monkeypatch):
    """A copy of gigabytes that has not finished must not be committed by `git add -A`.
    Falsifies: the ignore file written only when the copy is whole."""
    ws, stub = compose
    _serve(stub, _contents())
    monkeypatch.setattr(store, "SLICE_SECONDS", 0)
    subprocess.run(["git", "init", "-q", str(ws)], check=True)
    assert _land(ws)[1] == 202
    assert any(_stage(ws).rglob("*.pq")) or any(_stage(ws).rglob("*"))
    subprocess.run(["git", "-C", str(ws), "add", "-A"], check=True)
    tracked = subprocess.run(["git", "-C", str(ws), "ls-files", "--cached"], check=True, capture_output=True,
                             text=True).stdout.splitlines()
    assert [t for t in tracked if "landing" in t] == []


@pytest.mark.parametrize("only", [None, "history", "other"], ids=["whole-minus-log", "history-only", "one-other-file"])
@pytest.mark.parametrize("status", ["completed", "cancelled"])
def test_a_finished_run_whose_listing_lacks_its_log_is_not_landed_and_its_archive_is_not_read(compose, status, only):
    """The log is announced last, so a listing without it is not complete, whatever it holds. Falsifies: reading the
    whole results archive into memory first, or landing a cancelled run's partial listing for good."""
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents, without=("job.out",))
    if only == "history":
        rows = [r for r in rows if "/history/" in r["path"]]
    elif only == "other":
        rows = [r for r in rows if r["path"] == PBER]
    fetched = _serve(stub, contents, rows=rows, status=status)
    answer, status_code = _land(ws)
    assert status_code == 409 and "still listing" in answer["error"], answer
    assert not fetched and stub.calls_to("get-simulation-results-file") == []
    _nothing_is_landed(ws)


def test_a_run_that_announced_nothing_but_its_input_is_not_held_up(compose):
    """A job killed before its trap ran lists its input and no log. Falsifies: a run that can never be landed."""
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents, without=("job.out",))
    rows = [r for r in rows if r.get("kind") == "input"] or rows[:1]
    assert not any(r["path"].startswith("output/") or r["path"] == "results.zip" for r in rows)
    _serve(stub, contents, rows=rows, status="cancelled")
    answer, status = _land(ws)
    assert "still listing" not in answer.get("error", ""), answer


def test_a_listing_longer_than_one_page_is_read_to_its_end(compose):
    """Falsifies: judging a listing by its first page (the log, announced last, is on the last)."""
    ws, stub = compose
    contents = _contents()
    fetched = _serve(stub, contents, page_size=4)
    answer, status = _land(ws)
    assert status == 200, answer
    assert len(stub.calls_to("list-datasets")) > 4
    assert len(fetched) == sum(1 for p in contents if p.startswith("output/"))


def test_a_store_in_a_folder_named_with_glob_characters_is_read(tmp_path):
    """Falsifies: a path read as a pattern (a workspace under `[` or `*` could never land)."""
    stage = tmp_path / "w[1]*?" / "stage"
    file = _hive_file(stage)
    found = store.read_store(stage, complete=True)
    assert found.rows == 2 and file.exists()


def test_a_read_error_that_is_not_a_bad_file_keeps_a_stopped_runs_files(tmp_path, monkeypatch):
    """Falsifies: deleting a good file because the disk answered badly once."""
    stage = tmp_path / "stage"
    file = _hive_file(stage)

    def broken(*a, **k):
        raise OSError("input/output error")

    monkeypatch.setattr(pl, "scan_parquet", broken)
    with pytest.raises(store.StoreLandingError) as e:
        store.read_store(stage, complete=False)
    assert e.value.status == 503 and file.exists()


@pytest.fixture
def new_id_each_time(monkeypatch):
    """A run id that differs on every call, as a clock that moved on would make it."""
    import itertools

    from vivarium_workbench.lib import composite_runs as cr

    count = itertools.count(1)
    monkeypatch.setattr(cr, "generate_run_id", lambda spec_id, params=None, **k: f"{spec_id}__{next(count)}__x")


def _crash_once(monkeypatch, target, name):
    real = getattr(target, name)

    class Stopped(BaseException):
        """A kill: nothing in the process runs its own clean-up."""

    def stops(*a, **k):
        monkeypatch.setattr(target, name, real)
        raise Stopped

    monkeypatch.setattr(target, name, stops)
    return Stopped


def test_a_stop_between_moving_the_folder_and_recording_it_lands_once_on_the_next_try(compose, monkeypatch,
                                                                                      new_id_each_time):
    """Falsifies: a second folder and a second row for one run, or the files fetched again."""
    ws, stub = compose
    fetched = _serve(stub, _contents(observables=True))
    stopped = _crash_once(monkeypatch, rc, "_record_landed")
    with pytest.raises(stopped):
        _land(ws)
    answer, status = _land(ws)
    assert status == 200 and "already_landed" not in answer, answer
    folders = sorted(p.name for p in (ws / "studies" / "demo" / "parquet-runs").iterdir())
    assert folders == [answer["run_id"]]
    with sqlite3.connect(ws / "studies" / "demo" / "runs.db") as db:
        assert [r[0] for r in db.execute("SELECT run_id FROM runs_meta")] == [answer["run_id"]]
        assert db.execute("SELECT count(DISTINCT simulation_id) FROM history").fetchone()[0] == 1
    assert set(fetched.values()) == {1}
    assert not _stage(ws).exists()


def test_a_stop_before_the_folder_moves_keeps_the_name_it_chose(compose, monkeypatch, new_id_each_time):
    """Falsifies: a stop at the move giving the run a second name on the next try."""
    ws, stub = compose
    _serve(stub, _contents())
    real = store.os.replace

    class Stopped(BaseException):
        pass

    def stops_at_the_move(src, dst, *a, **k):
        if "parquet-runs" in str(dst):
            monkeypatch.setattr(store.os, "replace", real)
            raise Stopped
        return real(src, dst, *a, **k)

    monkeypatch.setattr(store.os, "replace", stops_at_the_move)
    with pytest.raises(Stopped):
        _land(ws)
    chosen = store.chosen_name(_stage(ws))
    assert chosen
    answer, status = _land(ws)
    assert status == 200 and answer["run_id"] == chosen, answer
    assert [p.name for p in (ws / "studies" / "demo" / "parquet-runs").iterdir()] == [chosen]


def test_a_record_that_fails_part_way_leaves_no_row_and_no_history_and_the_next_try_lands_it(compose, monkeypatch):
    """Falsifies: history rows of a run that was never recorded, or a half-written row that answers
    `already_landed` for good."""
    from vivarium_workbench.lib import composite_runs as cr

    ws, stub = compose
    fetched = _serve(stub, _contents(observables=True))
    real = cr.complete_metadata
    monkeypatch.setattr(cr, "complete_metadata", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("locked")))
    with pytest.raises(RuntimeError, match="locked"):
        _land(ws)
    with sqlite3.connect(ws / "studies" / "demo" / "runs.db") as db:
        assert db.execute("SELECT count(*) FROM runs_meta").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM history").fetchone()[0] == 0
    monkeypatch.setattr(cr, "complete_metadata", real)
    answer, status = _land(ws)
    assert status == 200 and "already_landed" not in answer, answer
    assert set(fetched.values()) == {1}


def test_a_pending_row_that_could_not_be_removed_is_removed_by_the_next_request(compose, monkeypatch):
    """Falsifies: files stranded in staging, or a placeholder row that stays beside the landed run."""
    from vivarium_workbench.lib import composite_runs as cr

    ws, stub = compose
    _serve(stub, _contents())
    rc._record_pending(ws, "demo", COMPOSITE, RUN_ID, stub.url)
    real = cr.delete_run
    monkeypatch.setattr(cr, "delete_run", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("locked")))
    with pytest.raises(RuntimeError, match="locked"):
        _land(ws)
    monkeypatch.setattr(cr, "delete_run", real)
    assert not _stage(ws).exists()
    answer, status = _land(ws)
    assert status == 200 and answer["already_landed"], answer
    with sqlite3.connect(ws / "studies" / "demo" / "runs.db") as db:
        assert [r[0] for r in db.execute("SELECT run_id FROM runs_meta")] == [answer["run_id"]]


def test_deleting_a_landed_run_removes_its_files(compose):
    """Falsifies: a deleted run whose gigabytes stay in the study and in its charts."""
    ws, stub = compose
    _serve(stub, _contents())
    landed = _land(ws)[0]["run_id"]
    folder = ws / "studies" / "demo" / "parquet-runs" / landed
    assert folder.is_dir()
    simulations_index.delete_simulation(ws, landed)
    assert not folder.exists()
    assert _latest_parquet_for_study(ws / "studies" / "demo") is None


def test_a_run_holding_several_lineage_seeds_in_one_store_is_refused_before_anything_is_fetched(compose):
    """The charts read one run's history as one lineage, so seeds in one folder would interleave.
    Falsifies: landing them as if they were one."""
    ws, stub = compose
    zero, _ = _rows(_contents(seed=0))
    one, _ = _rows(_contents(seed=1))
    rows = zero + [r for r in one if "lineage_seed=1" in r["path"]]
    fetched = _serve(stub, _contents(seed=0), rows=rows)
    answer, status = _land(ws)
    assert status == 422 and "seeds 0, 1" in answer["error"], answer
    assert not fetched
    _nothing_is_landed(ws)


def test_a_run_that_wrote_two_parquet_stores_is_refused(compose):
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents)
    other = HISTORY.replace("batch_baseline/baseline/", "batch_baseline/second/")
    rows.append({**next(r for r in rows if r["path"] == HISTORY), "id": str(uuid.uuid4()), "path": other})
    fetched = _serve(stub, contents, rows=rows)
    answer, status = _land(ws)
    assert status == 422 and "several parquet stores" in answer["error"], answer
    assert not fetched


def test_a_second_request_that_finds_the_run_landed_inside_the_lock_fetches_nothing(compose, monkeypatch):
    """Two requests pass the first check together; the second to take the lock must find the run landed.
    Falsifies: a second copy and a second row."""
    ws, stub = compose
    fetched = _serve(stub, _contents())
    landed = _land(ws)[0]["run_id"]
    real = rc._landed_as
    calls = []

    def first_check_misses(db_file, run_id):
        calls.append(run_id)
        return None if len(calls) == 1 else real(db_file, run_id)

    monkeypatch.setattr(rc, "_landed_as", first_check_misses)
    assert _land(ws) == ({"run_id": landed, "already_landed": True}, 200)
    assert len(calls) >= 2 and set(fetched.values()) == {1}


def test_a_write_that_stops_leaves_no_file_under_its_final_name(compose, monkeypatch):
    """A file gets its name only after all its bytes are written. Falsifies: a half-written file under its name."""
    ws, stub = compose
    _serve(stub, _contents())
    real = type(_stage(ws)).write_bytes

    def half(self, data):
        real(self, data[: len(data) // 2])
        raise OSError("no space left on device")

    monkeypatch.setattr(type(_stage(ws)), "write_bytes", half)
    with pytest.raises(OSError):
        _land(ws)
    named = [p for p in _stage(ws).rglob("*") if p.is_file() and p.name not in STORE_NOTES
             and not p.name.endswith(".part")]
    assert named == []


def test_a_staged_file_of_the_wrong_size_is_fetched_again(compose, monkeypatch):
    """Falsifies: trusting a staged file by its name alone."""
    ws, stub = compose
    contents = _contents()
    fetched = _serve(stub, contents)
    monkeypatch.setattr(store, "SLICE_SECONDS", 0)
    assert _land(ws)[1] == 202
    staged = next(p for p in _stage(ws).rglob("*") if p.is_file() and p.name not in STORE_NOTES)
    staged.write_bytes(staged.read_bytes()[:-1])
    monkeypatch.setattr(store, "SLICE_SECONDS", 20.0)
    answer, status = _land(ws)
    assert status == 200, answer
    folder = ws / "studies" / "demo" / "parquet-runs" / answer["run_id"]
    for path, body in contents.items():
        if path.startswith(ROOT):
            assert (folder / path.removeprefix(ROOT)).read_bytes() == body


def test_the_disk_is_asked_only_for_what_is_still_to_copy_and_with_its_margin(compose, monkeypatch):
    """Falsifies: counting files already copied, and a margin of nothing."""
    ws, stub = compose
    contents = _contents()
    fetched = _serve(stub, contents)
    total = sum(len(b) for p, b in contents.items() if p.startswith("output/"))
    _free(monkeypatch, int(total * 1.05))
    assert _land(ws)[1] == 409, "a margin of nothing would pass"
    assert not fetched
    monkeypatch.setattr(store, "SLICE_SECONDS", 0)
    _free(monkeypatch, int(total * store.DISK_MARGIN) + 1)
    files = sum(1 for p in contents if p.startswith("output/"))
    for _ in range(files - 1):
        assert _land(ws)[1] == 202
    copied = sum(p.stat().st_size for p in _stage(ws).rglob("*") if p.is_file() and p.name not in STORE_NOTES)
    left = total - copied
    assert 0 < left < total
    _free(monkeypatch, int(left * store.DISK_MARGIN) + 1)
    assert _land(ws)[1] == 200, "the free space covers what is left, not the whole"


@pytest.mark.parametrize("path", ["output/a\x00b"])
def test_a_listed_path_with_a_nul_is_refused(compose, path):
    ws, stub = compose
    contents = _contents()
    rows, _ = _rows(contents)
    rows.append({**rows[1], "id": str(uuid.uuid4()), "path": path, "size_bytes": 1, "sha256": "0" * 64})
    fetched = _serve(stub, contents, rows=rows)
    answer, status = _land(ws)
    assert status == 422 and "unsafe path" in answer["error"], answer
    assert not fetched
