"""Tests for vivarium_workbench.lib.published_runs and ``vivarium-workbench-publish --make-runs-public``.

Format and reasoning: docs/published-study.md ("Runs and who can see them"). The bundle each case reads is built by the
real publisher from a real git workspace, so ``snapshot.json`` is the producer's own file. The session is a fake that
answers with the client library's own models (``SimulationPage``, ``VisibilityChanged``, its own errors) and keeps
compose-api's rules as read in ``compose_api/api/routers/simulations.py``: ``mine`` filters to the caller's runs, all
tags must match, a page names ``next_offset`` until the end, and a visibility change applies to every run of a
comparison.
What the fake cannot say is whether the real service still behaves so; the live check is in the PR.
"""
import io
import json
import shutil
import subprocess

import pytest
import yaml
from compose_api_client.ext import ApiError, AuthError, ForbiddenError, NetworkError, NotFoundError
from compose_api_client.models import SimulationPage, SimulationSummary, Visibility, VisibilityChanged

from vivarium_workbench import publish
from vivarium_workbench.lib import published_runs, remote_run_compose
from viva_core import _root
from vivarium_workbench.lib.backend_config import BACKEND_BASE_ENV
from vivarium_workbench.lib.published_runs import (
    MakePublicError,
    find_runs,
    make_public,
    publish_runs,
    terminal_confirm,
)
from vivarium_workbench.lib.published_study import SNAPSHOT_FILE

TAG = "nfkb-s3-distance"


class FakeSession:
    """compose-api as the client library sees it. ``runs``: id -> (tags, visibility or None for "left out", mine).
    ``comparisons``: groups of ids that change together. ``errors``: id -> the exception its change raises."""

    def __init__(self, runs, comparisons=(), errors=None, list_error=None):
        self.runs = {i: [list(t), v, m] for i, (t, v, m) in runs.items()}
        self.comparisons = [set(c) for c in comparisons]
        self.errors = dict(errors or {})
        self.list_error = list_error
        self.listed = []
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def simulations(self, *, tags=(), mine=False, limit=50, offset=0, **_):
        self.listed.append({"tags": list(tags), "mine": mine, "limit": limit, "offset": offset})
        if self.list_error:
            raise self.list_error
        ids = [i for i, (t, _v, m) in sorted(self.runs.items(), reverse=True)
               if all(x in t for x in tags) and (m or not mine)]

        def row(i):
            kw = {} if self.runs[i][1] is None else {"visibility": Visibility(self.runs[i][1])}
            return SimulationSummary(simulation_id=i, experiment_id=f"e{i}", simulator_id=1, container_def_hash="h",
                                     status="completed", tags=self.runs[i][0], **kw)

        rows = [row(i) for i in ids[offset:offset + limit]]
        following = offset + len(rows)
        return SimulationPage(simulations=rows, total=len(ids), next_offset=following if following < len(ids) else None)

    def change_simulation_visibility(self, simulation_id, visibility):
        self.sent.append(simulation_id)
        if simulation_id in self.errors:
            raise self.errors[simulation_id]
        group = next((c for c in self.comparisons if simulation_id in c), {simulation_id})
        for i in sorted(group):
            self.runs[i][1] = visibility
        return VisibilityChanged(visibility=Visibility(visibility), simulation_ids=sorted(group))

    def visibility(self, run_id):
        return self.runs[run_id][1]


def _runs(private=(), public=(), others=(), other_tag=None):
    """``private`` and ``public``: the caller's own runs under TAG; ``others``: runs of other accounts under TAG
    (``mine`` is False, and they are public: they would otherwise not be readable by the caller at all)."""
    out = {i: ([TAG], "private", True) for i in private}
    out.update({i: ([TAG], "public", True) for i in public})
    out.update({i: ([TAG], "public", False) for i in others})
    if other_tag:
        out.update({i: ([other_tag], "private", True) for i in range(900, 903)})
    return out


def _git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture(scope="module")
def _built(tmp_path_factory):
    """The real publisher's bundle of a committed workspace whose `alpha` declares runs (5 under TAG) and whose
    `beta` declares none, built once: building is most of a test's time."""
    base = tmp_path_factory.mktemp("published_runs")
    root = base / "ws"
    root.mkdir()
    (root / "workspace.yaml").write_text(yaml.safe_dump({"name": "test-ws"}))
    for slug in ("alpha", "beta"):
        d = root / "studies" / slug
        d.mkdir(parents=True)
        (d / "study.yaml").write_text(yaml.safe_dump({
            "name": slug, "schema_version": 3, "baseline": [{"name": "core", "composite": f"pkg.{slug}.Core"}]}))
    (root / "studies" / "alpha" / "publish.yaml").write_text(yaml.safe_dump(
        {"schema_version": 1, "runs": {"collection_tag": TAG, "count": 5}}))
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "x")
    saved = _root.get_workspace_root()
    _root.set_workspace_root(root)
    try:
        publish.build_bundle(root, base / "bundle")
    finally:
        if saved is not None:
            _root.set_workspace_root(saved)
    return root, base / "bundle"


@pytest.fixture
def bundle(_built, tmp_path):
    """A private copy of the built bundle (a test may edit its snapshot.json), with the workspace root pointed at the
    workspace it came from."""
    root, built = _built
    saved = _root.get_workspace_root()
    _root.set_workspace_root(root)
    out = tmp_path / "bundle"
    shutil.copytree(built, out)
    yield out
    if saved is not None:
        _root.set_workspace_root(saved)


def _run(bundle, session, *, yes=False, answer=None):
    """publish_runs against ``session``; ``answer`` is the reply to the question (None: no terminal)."""
    said, asked = [], []

    def confirm(question):
        asked.append(question)
        return bool(answer)

    code = publish_runs(bundle, yes=yes, confirm=None if answer is None else confirm, say=said.append,
                        session_factory=lambda: session)
    return code, said, asked


def _edit_snapshot(bundle, edit):
    snap = json.loads((bundle / SNAPSHOT_FILE).read_text())
    edit(snap)
    (bundle / SNAPSHOT_FILE).write_text(json.dumps(snap))


class Tty(io.StringIO):
    """A stdin that is a terminal and answers with ``text``."""

    def isatty(self):
        return True


# -- find_runs: which runs ------------------------------------------------------------------------------------------

def test_find_runs_lists_only_the_callers_own_runs_under_the_tag():
    """Another account's run under the same tag, and the caller's run under another tag, are neither counted nor
    changed; the question sent is `mine` with the tag (a tag is not unique across accounts)."""
    s = FakeSession(_runs(private=[1, 2], public=[3], others=[50, 51], other_tag="other"))
    found = find_runs(s, "alpha", {"collection_tag": TAG, "count": 3})
    assert (found.total, found.private, found.public, found.declared) == (3, (2, 1), 1, 3)
    assert s.listed[0]["mine"] is True and s.listed[0]["tags"] == [TAG]


def test_find_runs_follows_every_page(monkeypatch):
    """Runs past the first page are found (a listing that stopped at one page would leave the rest private)."""
    monkeypatch.setattr(published_runs, "PAGE", 2)
    s = FakeSession(_runs(private=range(1, 6)))
    found = find_runs(s, "alpha", {"collection_tag": TAG})
    assert sorted(found.private) == [1, 2, 3, 4, 5] and found.total == 5
    assert [c["offset"] for c in s.listed] == [0, 2, 4]


def test_find_runs_does_not_loop_on_a_service_that_does_not_advance():
    class Stuck(FakeSession):
        def simulations(self, **kw):
            page = super().simulations(**kw)
            page.next_offset = 0
            return page

    with pytest.raises(RuntimeError, match="did not advance"):
        find_runs(Stuck(_runs(private=[1])), "alpha", {"collection_tag": TAG})


@pytest.mark.parametrize("runs", [{}, {"count": 3}, {"collection_tag": ""}, {"collection_tag": 5}])
def test_find_runs_needs_a_tag(runs):
    with pytest.raises(ValueError, match="no runs.collection_tag"):
        find_runs(FakeSession({}), "alpha", runs)


def test_a_run_whose_visibility_is_left_out_is_an_error_not_a_public_run():
    """A listing that omits `visibility` must not read as "already public": nothing is changed on a guess."""
    s = FakeSession({1: ([TAG], None, True), 2: ([TAG], "private", True)})
    with pytest.raises(RuntimeError, match="no visibility for run"):
        find_runs(s, "alpha", {"collection_tag": TAG})


# -- make_public: what is changed -----------------------------------------------------------------------------------

def test_make_public_changes_each_run_once_and_reports_a_comparisons_other_runs():
    """Runs 1 and 2 share a comparison with 7, which is not under the tag: one request makes all three public, the
    second is not sent, and the result names 7 (a comparison's runs change together)."""
    s = FakeSession({**_runs(private=[1, 2, 3]), 7: ([], "private", True)}, comparisons=[{1, 2, 7}])
    made = make_public(s, [1, 2, 3])
    assert made.changed == [1, 2, 7, 3] and made.refused == {}
    assert s.sent == [1, 3]
    assert {s.visibility(i) for i in (1, 2, 3, 7)} == {"public"}


def test_a_run_compose_api_refuses_for_itself_does_not_block_the_runs_after_it():
    """A 403, a 404 and a 409 are about one run: they are recorded with compose-api's words and the rest still change
    (run again would otherwise stop at the same run for ever)."""
    errors = {2: ForbiddenError("not the owner"), 3: NotFoundError("gone"),
              4: ApiError(409, "compared with runs you may not change: 99")}
    s = FakeSession(_runs(private=[1, 2, 3, 4, 5]), errors=errors)
    made = make_public(s, [1, 2, 3, 4, 5])
    assert made.changed == [1, 5] and sorted(made.refused) == [2, 3, 4]
    assert "not the owner" in made.refused[2] and "may not change: 99" in made.refused[4]
    assert s.sent == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("error", [AuthError("no credential"), NetworkError("unreachable"), ApiError(500, "boom")])
def test_a_failure_that_would_fail_every_run_stops_and_says_what_changed(error):
    s = FakeSession(_runs(private=[1, 2, 3]), errors={2: error})
    with pytest.raises(MakePublicError) as e:
        make_public(s, [1, 2, 3])
    assert e.value.run_id == 2 and e.value.made.changed == [1] and e.value.cause is error
    assert (s.visibility(1), s.visibility(2), s.visibility(3)) == ("public", "private", "private")
    assert s.sent == [1, 2]  # 3 was never sent


def test_an_interrupt_stops_and_says_what_changed():
    s = FakeSession(_runs(private=[1, 2, 3]), errors={2: KeyboardInterrupt()})
    with pytest.raises(MakePublicError) as e:
        make_public(s, [1, 2, 3])
    assert isinstance(e.value.cause, KeyboardInterrupt) and e.value.made.changed == [1] and s.sent == [1, 2]


def test_progress_is_reported_every_so_many_runs(monkeypatch):
    monkeypatch.setattr(published_runs, "PROGRESS_EVERY", 2)
    s = FakeSession(_runs(private=range(1, 6)))
    seen = []
    make_public(s, [1, 2, 3, 4, 5], lambda n, total: seen.append((n, total)))
    assert seen == [(2, 5), (4, 5)]


# -- the consent gate -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("reply, agreed", [
    ("y\n", True), ("yes\n", True), ("Y\n", True), ("  YES  \n", True),
    ("n\n", False), ("no\n", False), ("\n", False), ("", False), ("yes please\n", False), ("sure\n", False),
])
def test_only_y_or_yes_on_a_terminal_agrees(monkeypatch, capsys, reply, agreed):
    """An empty line and the end of input are no; the question goes to stderr, so a redirected log cannot hide it."""
    monkeypatch.setattr("sys.stdin", Tty(reply))
    ask = terminal_confirm()
    assert ask("Make 3 runs public? [y/N] ") is agreed
    out = capsys.readouterr()
    assert out.err == "Make 3 runs public? [y/N] " and out.out == ""


def test_without_a_terminal_there_is_nothing_to_ask_with(monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))  # a pipe that says yes is still not a person
    assert terminal_confirm() is None


# -- publish_runs: the whole step -----------------------------------------------------------------------------------

def test_agreeing_makes_the_private_runs_public(bundle):
    s = FakeSession(_runs(private=[1, 2, 3], public=[4]))
    code, said, asked = _run(bundle, s, answer=True)
    assert code == 0
    assert len(asked) == 1 and "Make 3 runs public?" in asked[0]
    assert {s.visibility(i) for i in (1, 2, 3, 4)} == {"public"}
    assert any("4 of your runs carry the tag nfkb-s3-distance (publish.yaml says 5); 3 private, 1 public" in x
               for x in said)
    assert any("check it before agreeing" in x for x in said)  # 4 found, 5 declared
    assert said[-1] == "3 of the 3 runs asked about are public now"


def test_the_question_names_the_comparison_cascade_and_who_can_read(bundle):
    s = FakeSession(_runs(private=[1]))
    _, _, asked = _run(bundle, s, answer=False)
    assert "other runs of any comparison they are in become public too" in asked[0]
    assert "private repository's environment" in asked[0]  # "public" is not "anyone" for those runs


def test_runs_that_change_with_a_comparison_are_counted_apart_even_if_already_public(bundle):
    """Run 7 is not under the tag and is already public; run 8 is private; both share a comparison with run 1. The
    summary says 2 of the 2 asked about, and names the other two as public too, instead of claiming it made them."""
    runs = {**_runs(private=[1, 2]), 7: ([], "public", True), 8: ([], "private", True)}
    s = FakeSession(runs, comparisons=[{1, 7, 8}])
    code, said, asked = _run(bundle, s, answer=True)
    assert code == 0 and "Make 2 runs public?" in asked[0]
    assert said[-1] == "2 of the 2 runs asked about are public now; 2 other runs of their comparisons are public too"


def test_two_studies_under_one_tag_ask_about_each_run_once(bundle):
    _edit_snapshot(bundle, lambda snap: snap["studies"][1].update(runs={"collection_tag": TAG}))
    s = FakeSession(_runs(private=[1, 2]))
    code, _, asked = _run(bundle, s, answer=True)
    assert code == 0 and "Make 2 runs public?" in asked[0] and s.sent == [2, 1]


def test_declining_changes_nothing(bundle):
    s = FakeSession(_runs(private=[1, 2]))
    code, said, _ = _run(bundle, s, answer=False)
    assert code == 0 and said[-1] == "not changed"
    assert s.sent == [] and s.visibility(1) == s.visibility(2) == "private"


def test_without_a_terminal_and_without_yes_nothing_is_even_listed(bundle):
    s = FakeSession(_runs(private=[1]))
    code, said, _ = _run(bundle, s)
    assert code == 2 and "--yes" in said[0] and "nothing was changed" in said[0]
    assert s.listed == [] and s.sent == []


def test_yes_skips_the_question_when_the_count_matches(bundle):
    s = FakeSession(_runs(private=[1, 2, 3], public=[4, 5]))  # 5 found, 5 declared
    code, said, asked = _run(bundle, s, yes=True)
    assert code == 0 and asked == [] and {s.visibility(i) for i in range(1, 6)} == {"public"}


@pytest.mark.parametrize("found", [[1, 2, 3, 4, 5, 6], [1, 2, 3]])
def test_yes_does_not_go_on_over_a_count_that_differs_from_the_study(bundle, found):
    """379 runs found for a study that says 378 (or too few) is a reason to look, not to proceed unattended."""
    s = FakeSession(_runs(private=found))
    code, said, asked = _run(bundle, s, yes=True)
    assert code == 1 and asked == [] and s.sent == []
    assert any("--yes does not go on" in x and "Nothing was changed" in x for x in said)
    assert {s.visibility(i) for i in found} == {"private"}


def test_the_same_count_difference_is_only_a_warning_when_a_person_is_asked(bundle):
    s = FakeSession(_runs(private=[1, 2, 3, 4, 5, 6]))
    code, said, asked = _run(bundle, s, answer=True)
    assert code == 0 and len(asked) == 1 and {s.visibility(i) for i in range(1, 7)} == {"public"}
    assert any("check it before agreeing" in x for x in said)


def test_a_tag_that_finds_nothing_is_a_failure_not_all_public(bundle):
    """Signed in as another account, or a typo in the tag: 0 found must not read as "already public"."""
    for kw in ({"yes": True}, {"answer": True}):
        s = FakeSession(_runs(others=[50]))
        code, said, _ = _run(bundle, s, **kw)
        assert code == 1 and "no run of yours carries these tags" in said[-1] and s.sent == []
        assert not any("already public" in x for x in said)


def test_runs_that_are_all_public_are_left_alone(bundle):
    s = FakeSession(_runs(public=[1, 2, 3, 4, 5]))
    code, said, asked = _run(bundle, s, answer=True)
    assert code == 0 and asked == [] and s.sent == [] and "already public" in said[-1]
    assert not any("check it" in x for x in said)  # 5 found, 5 declared


def test_a_bundle_whose_studies_declare_no_runs_changes_nothing(bundle):
    _edit_snapshot(bundle, lambda snap: [st.pop("runs", None) for st in snap["studies"]])
    s = FakeSession(_runs(private=[1]))
    code, said, _ = _run(bundle, s, yes=True)
    assert code == 0 and "nothing to make public" in said[0]
    assert s.listed == [] and s.sent == []


def test_a_study_whose_runs_give_no_tag_is_skipped_and_the_others_go_on(bundle):
    """`runs: {count: 3}` is a valid sidecar. It must neither crash the command nor stop the study that has a tag."""
    _edit_snapshot(bundle, lambda snap: snap["studies"][1].update(runs={"count": 3}))
    s = FakeSession(_runs(private=[1, 2, 3, 4, 5]))
    code, said, _ = _run(bundle, s, yes=True)
    assert code == 0 and any(x.startswith("beta: skipped") for x in said)
    assert {s.visibility(i) for i in range(1, 6)} == {"public"}


def test_only_tagless_studies_say_there_is_nothing_to_do(bundle):
    _edit_snapshot(bundle, lambda snap: snap["studies"][0].update(runs={"count": 3}))
    s = FakeSession(_runs(private=[1]))
    code, said, _ = _run(bundle, s, yes=True)
    assert code == 0 and "declares runs.collection_tag" in said[-1] and s.listed == []


def test_a_run_compose_api_refuses_is_reported_and_the_exit_is_not_success(bundle):
    s = FakeSession(_runs(private=[1, 2, 3, 4, 5]), errors={2: ForbiddenError("not the owner")})
    code, said, _ = _run(bundle, s, yes=True)
    assert code == 1
    assert said[-2] == "4 of the 5 runs asked about are public now" and "run 2 was refused: not the owner" in said[-1]
    assert s.visibility(2) == "private" and {s.visibility(i) for i in (1, 3, 4, 5)} == {"public"}


def test_a_failure_part_way_says_how_many_are_public_and_how_to_go_on(bundle):
    s = FakeSession(_runs(private=[1, 2, 3, 4, 5]), errors={4: AuthError("no credential")})  # newest first: 5, 4, ...
    code, said, _ = _run(bundle, s, yes=True)
    assert code == 1
    assert said[-2].startswith("stopped at run 4: compose-api needs a signed-in caller")
    assert "1 run is public now, 0 runs were refused; run this again to continue" in said[-1]


def test_an_interrupt_part_way_is_reported_not_a_traceback(bundle):
    s = FakeSession(_runs(private=[1, 2, 3, 4, 5]), errors={4: KeyboardInterrupt()})
    code, said, _ = _run(bundle, s, yes=True)
    assert code == 1 and said[-2] == "stopped at run 4: interrupted" and "1 run is public now" in said[-1]


def test_a_caller_who_is_not_signed_in_is_told_how_and_nothing_changes(bundle, monkeypatch):
    monkeypatch.delenv(remote_run_compose.TOKEN_ENV_VAR, raising=False)  # the advice names the credential that applies
    s = FakeSession(_runs(private=[1]), list_error=AuthError("no credential"))
    code, said, _ = _run(bundle, s, yes=True)
    assert code == 1 and "compose-api needs a signed-in caller" in said[-1]
    assert s.sent == []


def test_no_named_backend_names_the_setting_that_fixes_it(bundle, monkeypatch):
    """The real session factory, with no backend named: nothing is sent and the message names this command's setting
    (not `serve --backend-base-url`, which this command does not have)."""
    monkeypatch.delenv(BACKEND_BASE_ENV, raising=False)
    said = []
    code = publish_runs(bundle, yes=True, confirm=None, say=said.append)
    assert code == 1 and BACKEND_BASE_ENV in said[-1] and "--backend-base-url" not in said[-1]


@pytest.mark.parametrize("snapshot", [None, "{not json", "", "[]", "null", '{"studies": 5}',
                                      '{"schema": "viva-published-study/1", "source": {}, "studies": [{}]}'])
def test_an_unreadable_or_misshapen_snapshot_is_reported_not_a_traceback(tmp_path, snapshot):
    (tmp_path / "b").mkdir()
    if snapshot is not None:
        (tmp_path / "b" / SNAPSHOT_FILE).write_text(snapshot)
    said = []
    code = publish_runs(tmp_path / "b", yes=True, confirm=None, say=said.append, session_factory=lambda: None)
    assert code == 1 and said[0].startswith(f"cannot read {SNAPSHOT_FILE}")


def test_a_listing_that_cannot_be_trusted_is_reported_not_a_traceback(bundle):
    s = FakeSession({1: ([TAG], None, True)})
    code, said, _ = _run(bundle, s, yes=True)
    assert code == 1 and "no visibility for run 1" in said[-1] and s.sent == []


# -- the command line -----------------------------------------------------------------------------------------------

def _main(bundle, tmp_path, *flags):
    return publish.main(["--workspace", str(_root.get_workspace_root()), "--out", str(tmp_path / "out"), *flags])


def test_the_flag_builds_the_bundle_then_refuses_to_change_runs_without_a_terminal(
        tmp_path, bundle, capsys, monkeypatch):
    """With stdin not a terminal, `--make-runs-public` alone builds the bundle and exits 2 without touching compose-api
    (a session would have been the real one, with no backend named: exit 1 instead)."""
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with pytest.raises(SystemExit) as e:
        _main(bundle, tmp_path, "--make-runs-public")
    assert e.value.code == 2
    assert (tmp_path / "out" / SNAPSHOT_FILE).is_file()
    assert "--yes" in capsys.readouterr().err


@pytest.mark.parametrize("reply, public", [("y\n", True), ("yes\n", True), ("n\n", False), ("\n", False), ("", False)])
def test_main_on_a_terminal_changes_runs_only_for_an_answer_of_yes(tmp_path, bundle, monkeypatch, reply, public):
    """The whole path: build, list through the session factory (replaced by the fake), ask on the terminal, change."""
    s = FakeSession(_runs(private=[1, 2, 3, 4, 5]))
    monkeypatch.setattr(remote_run_compose, "_session", lambda *a, **k: s)
    monkeypatch.setattr("sys.stdin", Tty(reply))
    with pytest.raises(SystemExit) as e:
        _main(bundle, tmp_path, "--make-runs-public")
    assert e.value.code == 0
    assert {s.visibility(i) for i in range(1, 6)} == ({"public"} if public else {"private"})
    assert (s.sent == []) is (not public)


def test_main_with_yes_needs_no_terminal(tmp_path, bundle, monkeypatch):
    s = FakeSession(_runs(private=[1, 2, 3, 4, 5]))
    monkeypatch.setattr(remote_run_compose, "_session", lambda *a, **k: s)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with pytest.raises(SystemExit) as e:
        _main(bundle, tmp_path, "--make-runs-public", "--yes")
    assert e.value.code == 0 and {s.visibility(i) for i in range(1, 6)} == {"public"}


def test_a_refused_build_changes_no_run(tmp_path, bundle, monkeypatch):
    """An invalid publish.yaml refuses the publish before the bundle is built: compose-api is never reached."""
    from vivarium_workbench.lib.published_study import PublishSidecarError

    sidecar = _root.get_workspace_root() / "studies" / "beta" / "publish.yaml"  # the workspace is shared: put it back

    def never(*a, **k):
        raise AssertionError("a session was opened for a publish that was refused")

    monkeypatch.setattr(remote_run_compose, "_session", never)
    monkeypatch.setattr("sys.stdin", Tty("y\n"))
    sidecar.write_text(yaml.safe_dump({"schema_version": 99}))
    try:
        with pytest.raises(PublishSidecarError):
            _main(bundle, tmp_path, "--make-runs-public", "--yes")
    finally:
        sidecar.unlink()


def test_yes_alone_is_a_usage_error(tmp_path, bundle):
    with pytest.raises(SystemExit) as e:
        _main(bundle, tmp_path, "--yes")
    assert e.value.code == 2
    assert not (tmp_path / "out").exists()  # refused before building anything


def test_without_the_flag_publish_never_talks_to_compose_api(tmp_path, bundle, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("publish_runs was called without --make-runs-public")

    monkeypatch.setattr(published_runs, "publish_runs", boom)
    _main(bundle, tmp_path)
    assert (tmp_path / "out" / SNAPSHOT_FILE).is_file()
