"""Backlog item 81: replace the native confirm()/alert() dialogs ahead of a
real AWS Batch dispatch with styled equivalents (folded in from Eran's video
review, item 80), and restyle item 6's shipped ASCII chain-progress bar
("doesn't meaningfully show anything" -- Alex, live, item 80) into a real
DOM progress bar.

Structural (text) assertions against the served JS source, matching this
repo's existing convention for vanilla-JS behavior (no bundler/JS test
runner -- see test_composite_run_pinned_confirm.py / test_remote_run_panel.py).
"""
from __future__ import annotations

import re
from pathlib import Path

import vivarium_workbench

_STATIC = Path(vivarium_workbench.__file__).parent / "static"


def _js(name: str) -> str:
    return (_STATIC / name).read_text(encoding="utf-8")


def _function_body(js: str, name: str) -> str:
    """Slice out one top-level `function <name>(` definition by locating the
    next top-level `function ` after it (robust to this file's size -- no
    hardcoded line ranges)."""
    start = js.index("function " + name + "(")
    rest = js[start + 1:]
    nxt = rest.index("\n  function ")
    return js[start:start + 1 + nxt]


def _strip_line_comments(js: str) -> str:
    return "\n".join(re.sub(r"//.*$", "", line) for line in js.splitlines())


def test_dispatch_remote_pinned_has_no_native_dialogs():
    js = _js("sms-launch.js")  # the quarantined SMS launch UI
    fn = _strip_line_comments(_function_body(js, "_dispatchRemotePinned"))
    # A real call, not a mention in a comment -- never preceded by "_" (our
    # own _confirmModal/_alertModal).
    assert not re.search(r"(?<!_)\bconfirm\(", fn)
    assert not re.search(r"(?<!_)\balert\(", fn)
    assert "_confirmModal(" in fn
    assert "_alertModal(" in fn


def test_alert_modal_defined_single_button_non_blocking():
    js = _js("study-detail.js")
    assert "function _alertModal(" in js
    fn = _function_body(js, "_alertModal")
    # Real DOM overlay, not window.alert() -- same non-blocking-event-loop
    # rationale as _confirmModal (item 20b).
    assert "document.createElement('div')" in fn
    assert "cancelBtn" not in fn  # pure acknowledgement, no Cancel choice


def test_chain_progress_bar_is_real_dom_not_ascii_text():
    js = _js("study-detail.js")
    fn = _function_body(js, "_renderChainProgress")
    # The old bar built a literal block-character string ('█'/'░') --
    # confirm that's gone, replaced by real DOM segment elements.
    assert "█" not in fn
    assert "░" not in fn
    assert "chain-progress-seg-done" in fn
    assert "chain-progress-seg-fail" in fn
    assert "chain-progress-seg-live" in fn


def test_chain_progress_el_builds_segmented_track_once():
    js = _js("study-detail.js")
    fn = _function_body(js, "_chainProgressEl")
    assert "chain-progress-track" in fn
    assert "chain-progress-seg-done" in fn
    assert "transition:width" in fn


# --- Cloud run feedback (static/cloud-run-progress.js; tests/js/test_cloud_run_progress.js has the behaviour) ---------

def test_the_study_page_loads_the_cloud_run_progress_module_before_the_code_that_uses_it():
    """Falsified if study-detail.js can run without window.CloudRunProgress (the poller would fall back to the old
    one-line text for a Cloud run, and the Runs-table row would stay 'running' until landed)."""
    html = (_STATIC.parent / "templates" / "study-detail.html").read_text(encoding="utf-8")
    assert "/cloud-run-progress.js" in html
    tag = lambda name: html.index(f'<script src="/{name}')  # noqa: E731 - the script tags, not comments that name the files
    assert tag("sim-table.js") < tag("cloud-run-progress.js") < tag("study-detail.js")


def test_the_poller_follows_every_pending_cloud_run_and_resumes_after_a_reload():
    """Falsified if the page only polls the run it launched itself (a reload, or a second tab's run, would show a
    placeholder row that says running for ever) or if a finished run's row is not patched."""
    js = _js("study-detail.js")
    assert "_resumePendingPolls(rows)" in js                       # after every redraw of the Runs table
    assert "_resumePendingPolls(_lastSimRows)" in js               # and once the remote backend is known
    assert "_followRunInTable(d)" in js                            # every poll sets the row's chip
    assert "_chainProgressTimers[runId]" in js                     # one timer per run, not one for the page


def test_a_running_cloud_run_ticks_its_elapsed_time_every_second_and_draws_steps_not_a_bar():
    """Falsified if the elapsed time only changes when the page polls (every 8 s or more: 'a time that barely
    updates'), or if the Cloud run goes back to the grey pulsing bar that said nothing in generation 1."""
    js = _js("study-detail.js")
    body = _function_body(js, "_renderCloudRun")
    assert "CRP.tickElapsed(" in body and "_cloudTick()" in js      # the ticking itself is tested in node
    assert "_stepsHtml(m.steps)" in body
    assert "track.style.display = 'none'" in body
    assert "_stopCloudTick();" in _function_body(js, "_renderChainProgress")   # another renderer stops the clock
    assert "_stopCloudTick();" in _function_body(js, "_renderCloudRun")        # one timer per render, never one per poll
    poll = _function_body(js, "_pollChainProgress")
    assert "_stopCloudTick();" in poll[poll.index(".catch(function ()"):]       # a failed poll stops the clock


def test_a_reload_still_offers_land_results_for_a_finished_unlanded_cloud_run_but_not_an_old_failed_one():
    """Falsified if the status line only ever speaks for runs still going (a finished run found after a reload showed
    nothing at the top: the Land button was only in a table column off the right edge), or if it speaks for an old
    failed placeholder on every page load."""
    poll = _function_body(_js("study-detail.js"), "_pollChainProgress")
    assert "(!d.terminal || d.phase === 'done')" in poll


def test_the_wait_before_the_first_event_and_a_landing_each_have_a_clock_that_ticks_from_the_click():
    """Falsified if 'Queued/Starting' or '... landing' is static text again: the landing request is answered only
    after ~20-30 s of copying (a screenshot caught '... landing' with nothing moving), and the job's first event
    can take a minute or more."""
    study = _js("study-detail.js")
    assert "m.waiting ? _waitingSince(runId)" in _function_body(study, "_renderCloudRun")
    since = _function_body(study, "_waitingSince")
    assert "_chainProgressStart" in since and "started_at" in since        # this page's click, else the row's start
    assert "_chainProgressStartRun === runId" in since                      # a click's time is never lent to another run
    assert "var clickedAt = Date.now();" in study                           # taken at the click, not after the response
    sim = _js("sim-table.js")
    land = _function_body(sim, "_landVivaRun")
    assert "_landClock(btn, true)" in land and land.count("_landClock(btn, false)") >= 2   # stopped on refusal and on done
    assert "tickElapsed" in _function_body(sim, "_landClock")
