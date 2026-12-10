"""Unit tests for ``vwb update`` (lib/self_update).

All pure/injected — no network, no real git, no real pip. The shell boundary is
two injectable callables: ``run(argv, cwd) -> int`` for mutating commands and
``capture(argv, cwd) -> (rc, stdout)`` for reading git state.
"""
from __future__ import annotations

from pathlib import Path

from vivarium_workbench.lib import self_update as su


# --- editable-source detection (direct_url.json) ---------------------------

def test_editable_path_parses_file_url():
    raw = '{"url":"file:///Users/x/code/vivarium-workbench","dir_info":{"editable":true}}'
    assert su._editable_path_from_direct_url(raw) == Path("/Users/x/code/vivarium-workbench")


def test_editable_path_rejects_non_editable_and_vcs_and_missing():
    # a VCS (git) install, not editable
    assert su._editable_path_from_direct_url(
        '{"url":"https://github.com/vivarium-collective/viva-superpowers","dir_info":{}}') is None
    # explicitly not editable
    assert su._editable_path_from_direct_url(
        '{"url":"file:///x","dir_info":{"editable":false}}') is None
    # no direct_url.json at all (registry/PyPI install)
    assert su._editable_path_from_direct_url(None) is None
    # malformed
    assert su._editable_path_from_direct_url("not json") is None


def _fake_read(mapping):
    def read(dist):
        p = mapping.get(dist)
        if p is None:
            return None
        return '{"url":"file://%s","dir_info":{"editable":true}}' % p
    return read


def test_locate_clones_keeps_only_editable_git_checkouts(tmp_path):
    wb, sp = tmp_path / "wb", tmp_path / "sp"
    mapping = {
        "vivarium-workbench": wb,      # editable + git -> kept
        "viva-superpowers": sp,        # editable but NOT a git repo -> dropped
        "viva-discovery-engine": None,  # registry install -> dropped
    }
    clones = su.locate_clones(read_direct_url=_fake_read(mapping), is_git=lambda p: p == wb)
    assert [c.dist for c in clones] == ["vivarium-workbench"]
    assert clones[0].path == wb
    assert clones[0].repo == "vivarium-workbench"


# --- run_update ------------------------------------------------------------

def test_run_update_no_clones_gives_pinned_install_guidance():
    out: list[str] = []
    rc = su.run_update(clones=[], writer=out.append, doctor=lambda w: None)
    assert rc == 0
    assert any("local init --dev" in line for line in out)


def test_run_update_dry_run_runs_nothing(tmp_path):
    clones = [su.Clone("vivarium-workbench", "vivarium-workbench", tmp_path / "wb")]
    calls: list[list[str]] = []
    rc = su.run_update(
        clones=clones, dry_run=True,
        run=lambda a, c: (calls.append(a) or 0),
        capture=lambda a, c: (0, ""),
        build_loom=lambda: calls.append(["LOOM"]),
        doctor=lambda w: None,
        writer=lambda *_: None,
    )
    assert rc == 0
    assert calls == []  # nothing executed in dry-run


def _capture_script(status="", heads=("aaaaaaa", "bbbbbbb"), diff=""):
    heads_it = iter(heads)
    def capture(argv, cwd):
        if "status" in argv:
            return 0, status
        if "rev-parse" in argv:
            return 0, next(heads_it)
        if "diff" in argv:
            return 0, diff
        return 0, ""
    return capture


def test_run_update_pulls_rebuilds_loom_and_reports_advance(tmp_path):
    p = tmp_path / "wb"
    clones = [su.Clone("vivarium-workbench", "vivarium-workbench", p)]
    runs: list[list[str]] = []
    built: list[bool] = []
    out: list[str] = []
    rc = su.run_update(
        clones=clones,
        run=lambda a, c: (runs.append(a) or 0),
        capture=_capture_script(status="", heads=("aaaaaaa", "bbbbbbb"), diff="README.md"),
        build_loom=lambda: built.append(True),
        doctor=lambda w: None,
        writer=out.append,
    )
    assert rc == 0
    assert ["git", "-C", str(p), "pull", "--ff-only"] in runs
    assert built == [True]                       # loom rebuilt after a pull
    assert any("aaaaaaa" in l and "bbbbbbb" in l for l in out)  # reports the advance
    # README-only change -> NO editable reinstall
    assert not any("pip" in " ".join(a) for a in runs)


def test_run_update_reinstalls_when_deps_change(tmp_path):
    p = tmp_path / "wb"
    clones = [su.Clone("vivarium-workbench", "vivarium-workbench", p)]
    runs: list[list[str]] = []
    rc = su.run_update(
        clones=clones,
        run=lambda a, c: (runs.append(a) or 0),
        capture=_capture_script(status="", heads=("aaaaaaa", "bbbbbbb"), diff="pyproject.toml"),
        build_loom=lambda: None,
        doctor=lambda w: None,
        writer=lambda *_: None,
    )
    assert rc == 0
    # a pyproject change triggers an editable reinstall of that clone
    assert any("pip" in " ".join(a) and str(p) in " ".join(a) for a in runs)


def test_run_update_skips_dirty_clone(tmp_path):
    p = tmp_path / "wb"
    clones = [su.Clone("vivarium-workbench", "vivarium-workbench", p)]
    runs: list[list[str]] = []
    out: list[str] = []
    rc = su.run_update(
        clones=clones,
        run=lambda a, c: (runs.append(a) or 0),
        capture=_capture_script(status="M somefile\n"),
        build_loom=lambda: None,
        doctor=lambda w: None,
        writer=out.append,
    )
    assert rc == 0
    assert not any("pull" in " ".join(a) for a in runs)   # never pulled a dirty clone
    assert any("uncommitted" in l.lower() for l in out)


def test_run_update_reports_failure_rc(tmp_path):
    p = tmp_path / "wb"
    clones = [su.Clone("vivarium-workbench", "vivarium-workbench", p)]
    def run(argv, cwd):
        return 1 if "pull" in argv else 0
    rc = su.run_update(
        clones=clones, run=run, capture=_capture_script(status=""),
        build_loom=lambda: None, doctor=lambda w: None, writer=lambda *_: None,
    )
    assert rc == 1


# --- staleness nudge (serve) -----------------------------------------------

def test_staleness_lines_reports_behind(tmp_path):
    clones = [su.Clone("vivarium-workbench", "vivarium-workbench", tmp_path / "wb")]
    def capture(argv, cwd):
        return (0, "3") if "rev-list" in argv else (0, "")
    lines = su.staleness_lines(clones=clones, capture=capture)
    assert len(lines) == 1
    assert "3" in lines[0] and "vwb update" in lines[0]


def test_staleness_lines_silent_when_current_or_unknown(tmp_path):
    clones = [su.Clone("vivarium-workbench", "vivarium-workbench", tmp_path / "wb")]
    cur = lambda a, c: ((0, "0") if "rev-list" in a else (0, ""))
    unknown = lambda a, c: ((128, "") if "rev-list" in a else (0, ""))
    assert su.staleness_lines(clones=clones, capture=cur) == []
    assert su.staleness_lines(clones=clones, capture=unknown) == []


def test_staleness_lines_never_raises(tmp_path):
    clones = [su.Clone("vivarium-workbench", "vivarium-workbench", tmp_path / "wb")]
    def boom(argv, cwd):
        raise RuntimeError("git exploded")
    assert su.staleness_lines(clones=clones, capture=boom) == []
