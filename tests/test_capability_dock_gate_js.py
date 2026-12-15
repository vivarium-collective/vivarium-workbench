"""capability-dock.js hides the floating feedback pill off a review surface.

The SPA top window builds the "Give feedback" button eagerly (its investigation
feedback config is always active), so the capability pill (#viva-cap-dock) would
otherwise hover over every page — including the mobile bottom nav — where there
is nothing to review. capability-dock.js gates the pill on a review surface
(the open investigation brief, or an on-screen study iframe) actually being
visible, using offsetParent as the visibility test, and re-gates on navigation.

Static assertions over the source (no browser), following this repo's
convention for frontend-logic tests (e.g. test_hub_url_js.py).
"""
from pathlib import Path

# Read via a repo-relative path (run from the repo root) so this test needs no
# package import — matching test_hub_url_js.py's convention for frontend tests.
JS = (
    Path("vivarium_workbench/static/capability-dock.js").read_text(encoding="utf-8")
)


def test_gate_keys_on_review_surfaces():
    # The three surfaces whose visibility justifies the pill.
    assert ".inv-brief" in JS
    assert "#study-detail-frame" in JS
    assert "#viv-study-frame" in JS
    # Visibility is decided by offsetParent (null => hidden by an inactive page).
    assert "offsetParent" in JS
    assert "function reviewableVisible(" in JS


def test_gate_hides_the_dock_when_nothing_reviewable():
    anchor = JS.index("function gate(")
    body = JS[anchor:anchor + 400]
    # Hidden with display:none; shown by clearing the inline style so CSS wins.
    assert '"none"' in body and '""' in body
    assert "viva-cap-dock" in body
    # Guard against a mutation loop: only write when the value actually changes.
    assert "d.style.display !== want" in body


def test_gate_runs_on_sweep_and_rewires_on_navigation():
    # adopt() + gate() run together each sweep.
    assert "function sweep() { adopt(); gate(); }" in JS
    # Tab switches toggle a CLASS (invisible to the childList observer), so the
    # pill must also re-gate on the gestures that drive navigation.
    assert 'addEventListener("click", schedule, true)' in JS
    assert 'addEventListener("hashchange", schedule)' in JS
