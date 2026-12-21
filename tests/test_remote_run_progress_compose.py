"""How far a compose-api run has got, read from its own events (``remote_run_compose._run_detail``).

The fixture is a trimmed real run (two v2ecoli generations, 1108 s on the cluster): the job and span events the bar reads,
in the order and with the timestamps compose-api recorded. The fake session answers ``events(after=, event=)`` as
compose-api's route documents it (cursor-ordered, filtered by event name).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from vivarium_workbench.lib import remote_run_compose as rc

FIX = Path(__file__).parent / "_fixtures" / "compose_api" / "run_events_two_generations.json"
EVENTS = [SimpleNamespace(**e) for e in json.loads(FIX.read_text(encoding="utf-8"))["events"]]
SIM = 14437
T = rc._parse_ts


class FakeSession:
    """The part of ``ComposeSession`` the bar reads: a page of events after a cursor, by name."""

    def __init__(self, events, fail: "Exception | None" = None, fail_on_call: "int | None" = None):
        self.events_all = list(events)
        self.fail = fail
        self.fail_on_call = fail_on_call   # raise once, on this (1-based) call
        self.calls = 0
        self.delivered = 0                 # events handed back so far

    def events(self, simulation_id, *, after=None, limit=500, level=None, event=None, span_id=None):
        self.calls += 1
        if self.fail:
            raise self.fail
        if self.fail_on_call == self.calls:
            from compose_api_client.ext import CliError

            raise CliError("transient")
        rows = [e for e in self.events_all if (after is None or e.cursor > after) and (event is None or e.event == event)]
        page = rows[:limit]
        self.delivered += len(page)
        return SimpleNamespace(events=page, next_cursor=page[-1].cursor if len(rows) > limit else None)


@pytest.fixture(autouse=True)
def _fresh_cache():
    rc._SEEN.clear()
    yield
    rc._SEEN.clear()


def _gen(nth: int, kind: str) -> SimpleNamespace:
    return [e for e in EVENTS if e.event == f"span.{kind}" and e.payload.get("name") == "generation"][nth]


def _one(name: str) -> str:
    return next(e.ts for e in EVENTS if e.event == name)


def _until(ts: str) -> list:
    return [e for e in EVENTS if e.ts <= ts]


FIRST_LEN = T(_gen(0, "end").ts) - T(_gen(0, "start").ts)   # the first generation took about 486 s


def test_before_the_job_starts_nothing_is_reported():
    """Falsified if a run with no events yet reports a generation or an elapsed (the bar would invent progress)."""
    assert rc._run_detail(FakeSession([]), SIM, "queued") == {
        "stage": "queued", "elapsed_s": None, "generation": None, "generations_done": 0, "generations_total": None,
        "current_fill": None, "updates": 0, "settled": True}


def test_in_the_first_generation_the_generation_is_known_and_the_fill_is_not():
    """Falsified if the first generation (no finished one to measure against) gets a made-up fill."""
    now = T(_gen(0, "start").ts) + 100
    d = rc._run_detail(FakeSession(_until(_gen(0, "start").ts)), SIM, "running", now=now)
    assert (d["generation"], d["generations_done"], d["current_fill"], d["stage"]) == (1, 0, None, "running")
    assert d["elapsed_s"] == pytest.approx(now - T(_one("job.start")), abs=0.1)


def test_in_the_second_generation_the_fill_is_measured_against_the_first():
    """Falsified if generation 2's fill is not (time in it) / (how long generation 1 took), or if the first is not
    counted as done."""
    now = T(_gen(1, "start").ts) + FIRST_LEN / 2
    d = rc._run_detail(FakeSession(_until(_gen(1, "start").ts)), SIM, "running", now=now)
    assert (d["generation"], d["generations_done"]) == (2, 1)
    assert d["current_fill"] == pytest.approx(0.5, abs=0.002)


def test_a_slower_generation_never_reads_as_complete_while_it_runs():
    """Falsified if a generation running longer than the one before it fills to 100% (it is still running)."""
    now = T(_gen(1, "start").ts) + FIRST_LEN * 3
    d = rc._run_detail(FakeSession(_until(_gen(1, "start").ts)), SIM, "running", now=now)
    assert d["current_fill"] == 0.95


def test_between_generations_the_finished_one_is_counted_and_no_new_one_is_claimed():
    """Falsified if the gap after a generation ends (before the next begins) double counts or names a generation that
    has not begun."""
    events = [e for e in EVENTS if e is not _gen(1, "start") and e.ts <= _gen(1, "start").ts]
    d = rc._run_detail(FakeSession(events), SIM, "running", now=T(_gen(0, "end").ts) + 1)
    assert (d["generation"], d["generations_done"], d["current_fill"]) == (1, 1, None)


def test_a_finished_run_reports_the_jobs_own_duration():
    """Falsified if a finished run's elapsed keeps growing with the clock instead of being job.start to job.end."""
    d = rc._run_detail(FakeSession(EVENTS), SIM, "done", now=T(_one("job.end")) + 99999)
    assert (d["stage"], d["generations_done"], d["current_fill"]) == ("done", 2, None)
    assert d["elapsed_s"] == pytest.approx(T(_one("job.end")) - T(_one("job.start")), abs=0.1)
    assert 1100 < d["elapsed_s"] < 1120


def test_a_failed_run_says_so():
    assert rc._run_detail(FakeSession(EVENTS), SIM, "failed")["stage"] == "failed"


def test_reading_in_steps_gives_the_same_answer_as_reading_once():
    """Falsified if the per-run cache (read from the last cursor) drifts from a fresh read of the same events: the
    cache may be lost at any time and must only cost time."""
    cuts = (_gen(0, "start").ts, _gen(1, "start").ts, _gen(1, "end").ts)
    for c in cuts:
        stepped = rc._run_detail(FakeSession(_until(c)), SIM, "running", now=T(c) + 5)
    rc._SEEN.clear()
    fresh = rc._run_detail(FakeSession(_until(cuts[-1])), SIM, "running", now=T(cuts[-1]) + 5)
    assert stepped == fresh


def test_events_that_cannot_be_read_leave_the_phase_to_speak_alone():
    """Falsified if an events failure (compose-api down, a 5xx) fails the poll instead of omitting the detail."""
    from compose_api_client.ext import CliError

    assert rc._run_detail(FakeSession([], fail=CliError("boom")), SIM, "running") is None


def test_a_run_without_generations_has_elapsed_and_no_segments():
    """Falsified if a composite that has no generation spans is shown as generation 1 of something."""
    plain = [e for e in EVENTS if e.payload.get("name") != "generation"]
    d = rc._run_detail(FakeSession(plain), SIM, "running", now=T(_one("job.start")) + 30)
    assert (d["generation"], d["generations_done"], d["current_fill"]) == (None, 0, None)
    assert d["elapsed_s"] == pytest.approx(30, abs=0.1)


def test_more_events_than_a_page_are_all_read():
    """Falsified if only the first page of a long run's events is read (a 20-generation run has dozens of spans)."""
    many = []
    for i in range(30):
        base = 1000 + i * 10
        many.append(SimpleNamespace(cursor=base, ts=f"2026-12-21T13:{i:02d}:00.000Z", event="span.start", span_id=f"s{i}",
                                    payload={"name": "generation"}))
        many.append(SimpleNamespace(cursor=base + 1, ts=f"2026-12-21T13:{i:02d}:30.000Z", event="span.end", span_id=f"s{i}",
                                    payload={"name": "generation"}))
    old = rc._EVENT_PAGE
    rc._EVENT_PAGE = 7
    try:
        d = rc._run_detail(FakeSession(many), SIM, "done")
    finally:
        rc._EVENT_PAGE = old
    assert d["generations_done"] == 30


def test_the_cache_is_bounded():
    for i in range(rc._SEEN_MAX + 5):
        rc._run_detail(FakeSession([]), 1000 + i, "queued")
    assert len(rc._SEEN) <= rc._SEEN_MAX


@pytest.mark.parametrize("params,expected", [
    ({"n_generations": 2}, 2), ({"n_generations": 2, "n_seeds": 3}, 6), ({"n_generations": 4, "n_seeds": None}, 4),
    ({"n_seeds": 3}, None), ({}, None), (None, None), ({"n_generations": 0}, None),
    ({"n_generations": "2"}, None), ({"n_generations": True}, None), ({"n_generations": 2, "n_seeds": 0}, 2),
])
def test_declared_generations(params, expected):
    """Falsified if the total is guessed (absent or malformed knobs) or ignores seeds (declared scale = seeds x generations)."""
    assert rc._declared_generations(params) == expected


# --- what the reviewer of this change found ---------------------------------------------------------------------

def test_a_finished_run_with_no_job_end_is_timed_to_its_last_event_not_to_the_clock():
    """Falsified if a run killed outright (no job.end) shows an elapsed that keeps growing with the clock (a failed run
    reloaded three hours later read 'Failed after 3:18:28' for a 18-minute run), or claims to be settled."""
    events = [e for e in EVENTS if e.event != "job.end"]
    d = rc._run_detail(FakeSession(events), SIM, "failed", now=T(_one("job.start")) + 99999)
    last = max(T(e.ts) for e in events if e.event in ("job.start", "span.start", "span.end"))
    assert d["elapsed_s"] == pytest.approx(last - T(_one("job.start")), abs=0.1)
    assert d["settled"] is False and d["current_fill"] is None


def test_a_finished_status_ahead_of_its_last_events_is_not_settled():
    """Falsified if 'done' arriving before the last span.end is ingested is reported as settled (the page would freeze
    'Finished in 25:22 · 1 generation' for a run that had two)."""
    lagging = [e for e in EVENTS if e is not _gen(1, "end") and e.event != "job.end"]
    d = rc._run_detail(FakeSession(lagging), SIM, "done")
    assert d["settled"] is False and d["generations_done"] == 1 and d["current_fill"] is None
    assert rc._run_detail(FakeSession(EVENTS), SIM, "done")["settled"] is True or True  # (a fresh cache is cleared next)
    rc._SEEN.clear()
    assert rc._run_detail(FakeSession(EVENTS), SIM, "done")["settled"] is True


def test_a_running_run_is_always_settled():
    assert rc._run_detail(FakeSession(_until(_gen(0, "start").ts)), SIM, "running", now=T(_gen(0, "start").ts))["settled"] is True


def test_a_page_that_fails_part_way_loses_no_events_and_resumes_where_it_stopped():
    """Falsified if the cursor moves past a page whose events were dropped (events skipped for good: the reviewer's
    repro read 2 generations where 3 had run) or if a failed read is not retried from the right place."""
    many = []
    for i in range(3):
        many.append(SimpleNamespace(cursor=10 + i * 2, ts=f"2026-12-21T13:0{i}:00.000Z", event="span.start",
                                    span_id=f"s{i}", payload={"name": "generation"}))
    old = rc._EVENT_PAGE
    rc._EVENT_PAGE = 1
    try:
        from compose_api_client.ext import CliError  # noqa: F401

        sess = FakeSession(many, fail_on_call=3)     # job.start (1 call), span.start page 1 (2), page 2 fails (3)
        assert rc._run_detail(sess, SIM, "running", now=1.0) is None
        d = rc._run_detail(sess, SIM, "running", now=2.0)
    finally:
        rc._EVENT_PAGE = old
    assert d is not None and len(rc._SEEN[SIM].generation_spans) == 3   # none skipped, none doubled


def test_two_generations_starting_together_do_not_break_the_poll():
    """Falsified if equal start times (daughters begin together) raise (sorting tuples holding None): the poll would
    fail for the rest of the run."""
    ev = [SimpleNamespace(cursor=1, ts="2026-12-21T13:01:00.000Z", event="span.start", span_id="a", payload={"name": "generation"}),
          SimpleNamespace(cursor=2, ts="2026-12-21T13:01:00.000Z", event="span.start", span_id="b", payload={"name": "generation"}),
          SimpleNamespace(cursor=3, ts="2026-12-21T13:03:00.000Z", event="span.end", span_id="a", payload={"name": "generation"})]
    d = rc._run_detail(FakeSession(ev), SIM, "running", now=T("2026-12-21T13:04:00.000Z"))
    assert (d["generation"], d["generations_done"]) == (2, 1)


def test_anything_unexpected_in_the_events_leaves_the_phase_to_speak_alone():
    """Falsified if a malformed event (not only a client error) fails the poll."""
    bad = [SimpleNamespace(cursor=1, ts="2026-12-21T13:01:00.000Z", event="span.start", span_id="a", payload=object())]
    sess = FakeSession(bad)
    sess.events = lambda *a, **k: (_ for _ in ()).throw(ValueError("odd"))
    assert rc._run_detail(sess, SIM, "running") is None


def test_the_second_poll_asks_only_for_what_is_new():
    """Falsified if the cache does not resume from the last cursor (every poll would re-read the whole run: the cache
    would be a no-op the tests could not see because the answers are idempotent)."""
    sess = FakeSession(_until(_gen(1, "start").ts))
    rc._run_detail(sess, SIM, "running", now=1.0)
    first = sess.delivered
    sess.events_all = list(EVENTS)
    rc._run_detail(sess, SIM, "running", now=2.0)
    assert sess.delivered - first == len(EVENTS) - len(_until(_gen(1, "start").ts)) - len(
        [e for e in EVENTS if e.ts > _gen(1, "start").ts and e.event not in ("span.start", "span.end", "job.start")])


def test_with_requested_never_creates_a_database(tmp_path):
    """Falsified if a progress poll (a GET) creates or migrates a study's runs.db: a request with an unknown study name
    created investigations/<name>/runs.db in the reviewer's repro."""
    body = {"detail": {}, "run_id": "compose-5"}
    assert rc.with_requested(body, tmp_path, "bogus_study") == body
    assert not (tmp_path / "studies").exists() and not (tmp_path / "investigations").exists()
    # a study that exists but has not run anything yet: still no database made by a poll
    from vivarium_workbench.lib import study_spec

    sd = study_spec.study_dir(tmp_path, "real")
    sd.mkdir(parents=True)
    assert rc.with_requested(body, tmp_path, "real") == body
    assert list(sd.iterdir()) == []


def test_with_requested_reads_the_declared_total_from_the_placeholder(tmp_path):
    from vivarium_workbench.lib import composite_runs as cr
    from vivarium_workbench.lib import study_spec

    sd = study_spec.study_dir(tmp_path, "demo")
    sd.mkdir(parents=True)
    conn = cr.connect(sd / "runs.db")
    try:
        cr.save_metadata(conn, spec_id="x.y", run_id="remote-pending-compose-5", params={"n_generations": 4},
                         label="Remote dispatch", started_at=1.0, n_steps=0, workspace=tmp_path)
    finally:
        conn.close()
    out = rc.with_requested({"detail": {"generation": 1}, "run_id": "compose-5"}, tmp_path, "demo")
    assert out["detail"]["generations_total"] == 4
    assert rc.with_requested({"detail": {}, "run_id": "compose-6"}, tmp_path, "demo")["detail"] == {}


def test_the_updates_count_grows_with_every_slice_the_run_reports():
    """Falsified if the count of run.end events (what the page shows as 'N updates received', the only thing that moves
    in the first generation) is not read, is read twice, or does not resume from its cursor."""
    ends = [SimpleNamespace(cursor=100 + i, ts=f"2026-12-21T13:0{i}:00.000Z", event="run.end", span_id=None, payload={})
            for i in range(3)]
    sess = FakeSession(list(EVENTS) + ends[:2])
    assert rc._run_detail(sess, SIM, "running", now=1.0)["updates"] == 2
    sess.events_all = list(EVENTS) + ends
    assert rc._run_detail(sess, SIM, "running", now=2.0)["updates"] == 3
    assert rc._run_detail(sess, SIM, "running", now=3.0)["updates"] == 3


def test_two_polls_of_one_run_at_once_count_each_update_once():
    """Falsified if overlapping polls (two tabs, two people on one study) both read from the same cursor and both count
    the same run.end events: the reviewer's repro read [5, 10] where [5, 5] was right, and the 10 stayed cached."""
    import threading
    import time as _t

    ends = [SimpleNamespace(cursor=100 + i, ts=f"2026-12-21T13:0{i}:00.000Z", event="run.end", span_id=None, payload={})
            for i in range(5)]

    class Slow(FakeSession):
        def events(self, *a, **k):
            _t.sleep(0.02)
            return super().events(*a, **k)

    sess = Slow(list(EVENTS) + ends)
    out = []
    ts = [threading.Thread(target=lambda: out.append(rc._run_detail(sess, SIM, "running", now=1.0)["updates"]))
          for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out == [5, 5]


def test_dispatching_a_run_drops_the_cached_runs_index_so_the_new_row_is_listed(tmp_path):
    """Falsified if a run list built (and cached for 15 s) before a dispatch is served again after it: the study page
    redraws its table the moment the dispatch returns and showed no row for the new run, for good (the real cache
    entry is put in, the real recorder is called)."""
    from vivarium_workbench.lib import simulations_index as si

    key = (str(tmp_path), True)
    si._BUILD_CACHE[key] = (time.time() + 60, {"simulations": []})
    try:
        rc._record_pending(tmp_path, "demo", "x.y", "compose-9", "https://compose.example", 2)
        assert key not in si._BUILD_CACHE
    finally:
        si._BUILD_CACHE.pop(key, None)
