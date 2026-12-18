"""A commit that changes only a workspace's content (its studies, investigations) is run by the version already built
before it: "Commit and build" is needed only when something a build installs changed (lib/compose_build.py
``content_only_commits``; docs/backend-compose-api.md, "Building a commit").

Same evidence as ``test_compose_build_source.py`` (real git repositories under tmp, compose-api faked at the HTTP edge
only, its fixtures reused here), and the same rule for every test: it names the proposition it falsifies.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

# the fixtures (a workspace on a workstream branch; compose-api at the HTTP edge; no developer login) and helpers
from test_compose_build_source import (  # noqa: F401
    COMPOSITE, ENTRY, MASH, _git, _head, _isolated, _make_version, compose, needs_client, ws)

from vivarium_workbench.lib import build_inputs
from vivarium_workbench.lib import compose_build as cb
from vivarium_workbench.lib import remote_run_compose as rc

STUDY = "studies/s1/study.yaml"
CODE = "pbg_ws_increase_demo/processes.py"


def _commit(ws: Path, *paths_and_text: tuple[str, str], message: str = "edit", symlink: bool = False) -> str:
    """Commit (and push) exactly these files; the commit's HEAD."""
    for rel, text in paths_and_text:
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if symlink:
            p.symlink_to(text)
        else:
            p.write_text(text)
        _git(ws, "add", rel)
    _git(ws, "commit", "-q", "-m", message)
    _git(ws, "push", "-q", "origin", "HEAD")
    return _head(ws)


def _code_edit(ws: Path) -> tuple[str, str]:
    return CODE, (ws / CODE).read_text() + "\n# a change to the installed code\n"


def _running(ws: Path):
    """The version the readiness check says runs HEAD (None: it names none)."""
    return rc.dispatch_preflight(ws).get("environment_version")


def _built_at_base(ws: Path, compose) -> str:
    base = _head(ws)
    compose.versions = [_make_version(3, base)]
    return base


@needs_client
def test_a_commit_of_only_a_study_is_run_by_the_version_built_before_it(ws, compose):
    """Falsified if a commit that changes only ``studies/`` has no runnable version (the readiness check names none,
    the status is not ready, or a study launch is refused for it) although version 3 was built from its parent."""
    _built_at_base(ws, compose)
    head = _commit(ws, (STUDY, "name: s1\n"))
    pf = rc.dispatch_preflight(ws)
    assert (pf["environment"], pf["environment_version"], pf["head"]) == (MASH, 3, head)
    st = cb.build_status(ws)
    assert (st["phase"], st["runnable"], st["environment_version"]) == ("ready", True, 3)
    assert st["version"]["number"] == 3 and "only studies" in st["message"].lower()
    assert rc.unbuilt_head(ws, rc.check_environment(ws)) is None


@needs_client
@pytest.mark.parametrize("what", ["code", "a lock", "a content file under a package", "a symlink", "mixed",
                                  "content then code", "code then content"])
def test_a_commit_that_changes_what_a_build_installs_is_run_by_no_earlier_version(ws, compose, what):
    """Falsified if a commit that changes package code, ``pyproject.toml``/``uv.lock``, a file under a directory that is
    a Python package (even inside ``studies/``), a symlink, or any mix with a study, is served by the version built
    before it: its code is not the version's, so it must be built (the failure to avoid)."""
    _built_at_base(ws, compose)
    if what == "code":
        _commit(ws, _code_edit(ws))
    elif what == "a lock":
        _commit(ws, ("uv.lock", "# a lock\n"))
    elif what == "a content file under a package":
        _commit(ws, ("studies/pkg/__init__.py", ""), ("studies/pkg/data.yaml", "x: 1\n"))
    elif what == "a symlink":
        _commit(ws, ("studies/link", "../pbg_ws_increase_demo/processes.py"), symlink=True)
    elif what == "mixed":
        _commit(ws, (STUDY, "name: s1\n"), _code_edit(ws))
    elif what == "content then code":
        _commit(ws, (STUDY, "name: s1\n"))
        _commit(ws, _code_edit(ws))
    else:
        _commit(ws, _code_edit(ws))
        _commit(ws, (STUDY, "name: s1\n"))
    assert _running(ws) is None
    st = cb.build_status(ws)
    assert (st["phase"], st["runnable"]) == ("idle", False)
    refused = rc.unbuilt_head(ws, rc.check_environment(ws))
    assert refused is not None and refused["reason"] == "no-build-for-head"
    assert "study page" in refused["error"], "the refusal points at a button this page has"


@needs_client
def test_a_code_change_that_was_reverted_is_the_built_code_again(ws, compose):
    """Falsified if the walk compares the commit list, not the trees: HEAD's code equals version 3's after the revert,
    so version 3 runs it."""
    _built_at_base(ws, compose)
    original = (ws / CODE).read_text()
    _commit(ws, _code_edit(ws))
    _commit(ws, (CODE, original))
    assert _running(ws) == 3


@needs_client
@pytest.mark.parametrize("brings, served", [(STUDY, True), (CODE, False)])
def test_a_merge_is_judged_by_what_it_changes_not_by_its_parents(ws, compose, brings, served):
    """Falsified if a merge of a branch that changed only a study is not served by the version built before it, or a
    merge that brings package code is."""
    _built_at_base(ws, compose)
    _git(ws, "checkout", "-q", "-b", "side")
    _commit(ws, (brings, "name: s1\n") if brings == STUDY else _code_edit(ws))
    _git(ws, "checkout", "-q", "feature")
    _commit(ws, ("studies/s2/study.yaml", "name: s2\n"))
    _git(ws, "merge", "-q", "--no-ff", "-m", "merge", "side")
    _git(ws, "push", "-q", "origin", "HEAD")
    assert (_running(ws) == 3) is served


@needs_client
def test_the_walk_back_stops_at_its_bound(ws, compose, monkeypatch):
    """Falsified if the walk has no bound (a version older than ``CONTENT_WALK_LIMIT`` commits runs HEAD), or the
    bound is off by one."""
    _built_at_base(ws, compose)
    for i in range(3):
        _commit(ws, (f"studies/s{i}/study.yaml", f"name: s{i}\n"))
    monkeypatch.setattr(build_inputs, "CONTENT_WALK_LIMIT", 2)
    assert _running(ws) is None
    monkeypatch.setattr(build_inputs, "CONTENT_WALK_LIMIT", 3)
    assert _running(ws) == 3


@needs_client
def test_the_nearest_built_ancestor_runs_the_commit_and_a_version_that_is_not_ready_never_does(ws, compose):
    """Falsified if an older version is chosen over a nearer one, or an ancestor's version that is still building or
    failed is named by a run."""
    base = _head(ws)
    mid = _commit(ws, (STUDY, "name: s1\n"))
    _commit(ws, ("studies/s2/study.yaml", "name: s2\n"))
    compose.versions = [_make_version(5, mid), _make_version(4, base), _make_version(6, mid, "building")]
    assert _running(ws) == 5
    compose.versions = [_make_version(4, base), _make_version(6, mid, "failed")]
    assert _running(ws) == 4


@needs_client
def test_a_ready_version_that_runs_the_commit_wins_over_a_failed_or_building_one_of_its_own_in_status_and_run_alike(
        ws, compose):
    """Falsified if the status and a run name different versions: HEAD has a failed version of its own and an ancestor's
    ready version runs the same code, so both the status and the run take the ready one; with none ready, the status
    shows HEAD's own failed version (and a run names none)."""
    base = _head(ws)
    head = _commit(ws, (STUDY, "name: s1\n"))
    compose.versions = [_make_version(4, head, "failed"), _make_version(3, base)]
    st = cb.build_status(ws)
    assert (st["version"]["number"], st["phase"], _running(ws)) == (3, "ready", 3)
    compose.versions = [_make_version(4, head, "failed")]
    st = cb.build_status(ws)
    assert (st["version"]["number"], st["phase"], _running(ws)) == (4, "failed", None)


@needs_client
def test_a_checkout_that_only_adds_content_to_the_registrys_pin_is_at_the_pin(ws, compose):
    """Falsified if a checkout whose code is the registry's pinned commit (only content added since) is treated as
    another commit: it runs the pin's own code, with no version and no warning."""
    compose.entries = [{**e, "commit": _head(ws)} if e["id"] == ENTRY else e for e in compose.entries]
    head = _commit(ws, (STUDY, "name: s1\n"))
    with rc._session() as session:
        entry = next(e for e in session.catalog() if e.id == ENTRY)
    assert rc.head_matches_entry(ws, entry) is True
    assert rc.unbuilt_head(ws, rc.check_environment(ws)) is None and head


@needs_client
def test_a_launch_pinned_to_the_version_is_kept_for_a_content_only_head(ws, compose):
    """Falsified if the version a launch pinned (3, built from HEAD's content-only ancestor) is refused as "no longer
    runs this checkout"."""
    _built_at_base(ws, compose)
    _commit(ws, (STUDY, "name: s1\n"))
    with rc._session() as session:
        inferred = rc.resolve_environment(session, ws, version=False)
        assert inferred["own_mash_up"] == MASH
        assert rc._pinned_mash_up(session, ws, inferred, 3)["version"] == 3


# -- the button -------------------------------------------------------------------------------------------------------


@needs_client
@pytest.mark.parametrize("edit, inputs", [((STUDY, "name: s1\n"), []), (None, [CODE]), ("lock", ["uv.lock"])])
def test_the_confirmation_names_which_changes_a_build_installs(ws, compose, edit, inputs):
    """Falsified if what "Commit" would take does not say which of its files a build installs (``build_inputs``): the
    page offers "Commit" only when there are none."""
    if edit is None:
        path, text = _code_edit(ws)
    elif edit == "lock":
        path, text = "uv.lock", "# a lock\n"
    else:
        path, text = edit
    (ws / path).parent.mkdir(parents=True, exist_ok=True)
    (ws / path).write_text(text)
    body, status = cb.changes(ws)
    assert status == 200 and body["build_inputs"] == inputs and body["changed"] == [path]


@needs_client
def test_commit_without_a_build_pushes_the_content_and_asks_compose_api_for_nothing(ws, compose):
    """Falsified if "Commit" of study files makes a version or asks for one, does not push, or does not answer with the
    version that runs the commit."""
    _built_at_base(ws, compose)
    (ws / STUDY).parent.mkdir(parents=True)
    (ws / STUDY).write_text("name: s1\n")
    body, status = cb.start(ws, {"paths": [STUDY], "build": False})
    assert status == 202, body
    assert (body["dispatched"], body["number"], body["state"], body["environment"]) == (False, 3, "ready", MASH)
    assert body["commit"] == _head(ws) and body["committed"] == [STUDY]
    assert _git(ws, "rev-parse", "origin/feature").strip() == _head(ws)
    assert not compose.posted("/registry/mash-ups/versions")
    assert not compose.posted("/registry/mash-ups/versions/check")


@needs_client
@pytest.mark.parametrize("why", ["code changed", "no version to ride"])
def test_commit_without_a_build_is_refused_when_a_build_is_needed_and_commits_nothing(ws, compose, why):
    """Falsified if "Commit" commits (or pushes) a change a build installs, or content with no built version to run it:
    the server decides, whatever the page sent (409 ``build-needed``)."""
    if why == "code changed":
        _built_at_base(ws, compose)
        path, text = _code_edit(ws)
    else:
        path, text = STUDY, "name: s1\n"
    (ws / path).parent.mkdir(parents=True, exist_ok=True)
    (ws / path).write_text(text)
    before = _head(ws)
    body, status = cb.start(ws, {"paths": [path], "build": False})
    assert status == 409 and body["reason"] == "build-needed", body
    assert _head(ws) == before and not compose.posted("/registry/mash-ups/versions")


# -- the record -------------------------------------------------------------------------------------------------------


def test_stamping_keeps_the_launch_commit_only_when_it_differs_from_the_build_commit():
    """Falsified if the build commit overwrites the commit the run was launched from (a content-only run would no longer
    say which studies it ran), or a run launched from its version's own commit records a second one. The landing
    route's own proof, from compose-api's record, is in test_backend_dispatch_compose.py."""
    built, launched = "b" * 40, "c" * 40
    manifest = {"environments": [{"role": "primary", "commit": launched}]}
    rc.stamp_manifest(manifest, "ghcr.io/x@sha256:1", ("owner/repo", built), launched)
    assert manifest["code_version"]["git_sha"] == built and manifest["code_version"]["workspace_git_sha"] == launched
    same = {"environments": []}
    rc.stamp_manifest(same, "ghcr.io/x@sha256:1", ("owner/repo", built), built)
    assert "workspace_git_sha" not in same["code_version"]
    none = {"environments": []}
    rc.stamp_manifest(none, None)
    assert "workspace_git_sha" not in none["code_version"]


# -- the tag the record is read from ---------------------------------------------------------------------------------


@needs_client
def test_a_run_carries_the_commit_it_was_launched_from_as_a_tag_compose_api_keeps(ws, compose):
    """Falsified if the run sent to compose-api names no ``workspace-commit:`` tag (landing could not say which commit's
    studies the run used), or names another commit than HEAD, or a tag compose-api would refuse (64 characters)."""
    _built_at_base(ws, compose)
    head = _commit(ws, (STUDY, "name: s1\n"))
    with rc._session() as session:
        rc._dispatch(session, ws, COMPOSITE, {}, 2.0, [], tags=["t"], description="probe")
    [run] = compose.asked("/simulation/run")
    tags = run.url.params.get_list("tags")
    assert f"{rc.WORKSPACE_COMMIT_TAG}{head}" in tags and all(len(t) <= 64 for t in tags)


def test_a_run_with_no_commit_tag_has_no_launch_commit():
    """Falsified if a run launched before the tag (or with ``tags`` unset on compose-api's record) invents one."""
    class D:
        tags = None
    assert rc._launched_from(D()) is None
    D.tags = ["workbench", "x:1"]
    assert rc._launched_from(D()) is None


# -- the classifier, on its own (git repositories, no compose-api) ---------------------------------------------------


@pytest.fixture
def repo(tmp_path) -> Path:
    r = tmp_path / "r"
    r.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    for k, v in (("user.name", "t"), ("user.email", "t@example.org"), ("commit.gpgsign", "false"),
                 ("core.hooksPath", "/dev/null")):
        _git(r, "config", k, v)
    (r / "workspace.yaml").write_text("schema_version: 2\nname: w\n")
    (r / "pkg").mkdir()
    (r / "pkg" / "__init__.py").write_text("")
    (r / "studies").mkdir()
    (r / "studies" / "keep").write_text("")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    return r


def _inputs(ws: Path, *paths: str) -> list[str]:
    return build_inputs.build_input_paths(ws, list(paths))


def test_uncommitted_files_are_judged_as_the_commit_will_be(repo):
    """Falsified if an uncommitted file a build installs is offered a plain Commit: code, a lock, a file under a package
    inside studies/ (judged by the working tree's own ``__init__.py``, committed or not), a new symlink; or a study file
    (spaces and non-ASCII in its name) is held back."""
    (repo / "studies" / "pk").mkdir()
    (repo / "studies" / "pk" / "__init__.py").write_text("")
    (repo / "studies" / "pk" / "d.yaml").write_text("x: 1\n")
    (repo / "studies" / "ln").symlink_to("../pkg/__init__.py")
    assert _inputs(repo, "pkg/a.py", "uv.lock", "studies/pk/d.yaml", "studies/pk/__init__.py",
                   "studies/ln") == sorted(["pkg/a.py", "uv.lock", "studies/pk/d.yaml", "studies/pk/__init__.py",
                                            "studies/ln"])
    assert _inputs(repo, "studies/un mot é/étude 1.yaml", "investigations/i/spec.yaml", "reports/index.html") == []


def test_a_tracked_symlink_changed_or_removed_is_a_build_input_before_and_after_it_is_committed(repo):
    """Falsified if deleting or replacing a symlink that is committed is offered a plain Commit although the walk would
    call the commit a build input (the person would be stranded one commit later), or if the two disagree."""
    (repo / "studies" / "ln").symlink_to("../pkg/__init__.py")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "link")
    built = _head(repo)
    (repo / "studies" / "ln").unlink()
    assert _inputs(repo, "studies/ln") == ["studies/ln"]
    (repo / "studies" / "ln").write_text("now a file\n")
    assert _inputs(repo, "studies/ln") == ["studies/ln"]
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "replaced")
    assert build_inputs.content_only_commits(repo, _head(repo), among=[built]) == [_head(repo)]


def test_a_workspace_in_a_subdirectory_of_its_repository_is_judged_by_the_paths_git_prints(repo):
    """Falsified if a workspace that is a subdirectory of the repository (``git status`` prints repository-root paths even
    under ``-C <subdir>``) has every study edit read as a build input, so Commit is never offered."""
    ws = repo / "ws"
    (ws / "studies").mkdir(parents=True)
    (ws / "workspace.yaml").write_text("schema_version: 2\nname: w\n")
    (ws / "studies" / "a.yaml").write_text("x: 1\n")
    status = _git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--", "ws").split("\0")
    paths = [e[3:] for e in status if e]
    assert "ws/studies/a.yaml" in paths
    assert _inputs(ws, "ws/studies/a.yaml") == []
    assert _inputs(ws, "ws/workspace.yaml") == ["ws/workspace.yaml"]


def test_a_layout_that_puts_a_content_directory_where_the_code_is_makes_it_a_build_input(repo):
    """Falsified if a ``layout:`` that names the package's own directory (or one holding it) as ``studies`` makes the
    package's files content: when unsure, a path counts as a build input."""
    (repo / "workspace.yaml").write_text("schema_version: 2\nname: w\nlayout:\n  studies: pkg\n  package: pkg\n")
    assert _inputs(repo, "pkg/a.py") == ["pkg/a.py"]
    (repo / "workspace.yaml").write_text("schema_version: 2\nname: w\nlayout:\n  studies: work\n  composites: work/composites\n")
    assert _inputs(repo, "work/s/study.yaml", "work/composites/c.yaml") == ["work/composites/c.yaml", "work/s/study.yaml"]
    (repo / "workspace.yaml").write_text("schema_version: 2\nname: w\nlayout:\n  studies: work/studies\n")
    assert _inputs(repo, "work/studies/s/study.yaml") == []


def _walk(repo: Path, ancestor: str) -> list[str]:
    return build_inputs.content_only_commits(repo, _head(repo), among=[ancestor])


def test_the_walk_judges_renames_package_markers_and_submodules_by_what_is_installed(repo):
    """Falsified if the walk serves an ancestor across: a file moved out of studies/ into the package (a rename);
    a package marker (``__init__.py``) removed from under studies/ (the files under it were package data at the
    ancestor); or a submodule pointer moved while the user's git config says to ignore submodules."""
    base = _head(repo)
    (repo / "studies" / "m.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "m")
    mid = _head(repo)
    assert _walk(repo, base) == [mid, base]  # a new content file: served
    _git(repo, "mv", "studies/m.py", "pkg/m.py")
    _git(repo, "commit", "-q", "-m", "moved into the package")
    assert _walk(repo, mid) == [_head(repo)] and _walk(repo, base) == [_head(repo)]
    (repo / "studies" / "pk").mkdir()
    (repo / "studies" / "pk" / "__init__.py").write_text("")
    (repo / "studies" / "pk" / "d.yaml").write_text("x: 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "pk")
    with_pk = _head(repo)
    _git(repo, "rm", "-q", "studies/pk/__init__.py")
    _git(repo, "commit", "-q", "-m", "marker removed")
    assert _walk(repo, with_pk) == [_head(repo)]
    pointer = "1" * 40
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{pointer},studies/sub")
    _git(repo, "commit", "-q", "-m", "a submodule pointer")
    before = _head(repo)
    _git(repo, "update-index", "--cacheinfo", f"160000,{'2' * 40},studies/sub")
    _git(repo, "-c", "diff.ignoreSubmodules=all", "commit", "-q", "-m", "pointer moved")
    _git(repo, "config", "diff.ignoreSubmodules", "all")
    assert _walk(repo, before) == [_head(repo)]


@pytest.mark.parametrize("command", ["diff", "ls-tree", "diff-index"])
@pytest.mark.parametrize("fault", ["exits non-zero", "times out"])
def test_a_git_that_cannot_answer_is_never_read_as_content_and_is_asked_again_when_it_can(
        repo, monkeypatch, fault, command):
    """Falsified if a failing git (``ls-tree`` or ``diff`` exiting non-zero, or timing out) lets an ancestor or a path
    through as content (not knowing whether an ``__init__.py`` is there, or what changed, is a build input), or if that
    failure is remembered: once git answers again, the ancestor that differs in content only is served."""
    base = _head(repo)
    (repo / "studies" / "s.yaml").write_text("x: 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "s")
    real = build_inputs._git
    state = {"broken": True}

    def flaky(top, *args):
        if state["broken"] and args and args[0] == command:
            if fault == "times out":
                raise subprocess.TimeoutExpired(args, 30)
            return subprocess.CompletedProcess(args, 128, "", "fatal")
        return real(top, *args)

    monkeypatch.setattr(build_inputs, "_git", flaky)
    # ``diff`` judges commits, ``diff-index`` uncommitted files, ``ls-tree`` both (package markers)
    assert _walk(repo, base) == ([_head(repo), base] if command == "diff-index" else [_head(repo)])
    assert _inputs(repo, "studies/x.yaml") == ([] if command == "diff" else ["studies/x.yaml"])
    state["broken"] = False
    assert _walk(repo, base) == [_head(repo), base]
    assert _inputs(repo, "studies/x.yaml") == []


def test_a_diff_that_fails_once_is_not_remembered(repo, monkeypatch):
    """Falsified if one failed comparison of two commits is kept for the life of the process (the no-build path would be
    off for that pair until a restart)."""
    base = _head(repo)
    (repo / "studies" / "s.yaml").write_text("x: 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "s")
    real = build_inputs._raw
    calls = {"n": 0}

    def once_broken(top, *args):
        calls["n"] += 1
        return None if calls["n"] == 1 else real(top, *args)

    monkeypatch.setattr(build_inputs, "_raw", once_broken)
    assert _walk(repo, base) == [_head(repo)]
    assert _walk(repo, base) == [_head(repo), base]


def test_a_repository_that_is_itself_a_package_makes_every_path_a_build_input(repo):
    """Falsified if a root ``__init__.py`` (the repository is a package, so everything in it is installed) is not read as
    a package marker for a study file."""
    (repo / "__init__.py").write_text("")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "root package")
    assert _inputs(repo, "studies/a.yaml") == ["studies/a.yaml"]


def test_the_cost_of_judging_changed_files_does_not_grow_with_their_number(repo, monkeypatch):
    """Falsified if each changed file's directory costs a git process of its own (the reviewer measured 20 s for 300
    study directories on every readiness poll): the package markers come from one ``ls-tree``."""
    paths = [f"studies/s{i}/study.yaml" for i in range(60)]
    for p in paths:
        (repo / p).parent.mkdir(parents=True, exist_ok=True)
        (repo / p).write_text("x: 1\n")
    real = build_inputs._git
    seen: list[tuple] = []
    monkeypatch.setattr(build_inputs, "_git", lambda top, *a: (seen.append(a), real(top, *a))[1])
    assert _inputs(repo, *paths) == []
    assert len(seen) <= 6, [a[0] for a in seen]


# -- the commit without a build, the cases the route must refuse ------------------------------------------------------


@needs_client
def test_commit_without_a_build_needs_the_confirmed_list_a_real_boolean_and_a_signed_in_caller(ws, compose):
    """Falsified if ``build: false`` without ``paths`` is accepted (a code edit made between the check and the commit
    would be committed), if a non-boolean ``build`` is read as true, or if a signed-out caller can commit through it."""
    _built_at_base(ws, compose)
    (ws / STUDY).parent.mkdir(parents=True)
    (ws / STUDY).write_text("name: s1\n")
    before = _head(ws)
    assert cb.start(ws, {"build": False})[0]["reason"] == "paths-required"
    assert cb.start(ws, {"build": "no", "paths": [STUDY]})[0]["reason"] == "bad-build"
    compose.signed_in = False
    body, status = cb.start(ws, {"build": False, "paths": [STUDY]})
    assert (status, body["reason"]) == (401, "unauthenticated") and _head(ws) == before


@needs_client
def test_commit_without_a_build_never_commits_to_main(ws, compose):
    """Falsified if "Commit" commits to a protected branch (as Commit and build never does)."""
    _built_at_base(ws, compose)
    _git(ws, "checkout", "-q", "main")
    (ws / STUDY).parent.mkdir(parents=True)
    (ws / STUDY).write_text("name: s1\n")
    before = _head(ws)
    body, status = cb.start(ws, {"build": False, "paths": [STUDY]})
    assert (status, body["reason"]) == (409, "protected-branch") and _head(ws) == before


@needs_client
def test_a_workspace_no_registry_entry_has_is_unchanged_by_the_walk(ws, compose):
    """Falsified if a workspace no registry entry has (the tyssue studies workspace) gets a version, a commit-only
    button, or a refusal it did not have: it is run as before, with nothing named."""
    _commit(ws, (STUDY, "name: s1\n"))
    _git(ws, "remote", "set-url", "origin", "https://github.com/someone/elsewhere.git")
    pf = rc.dispatch_preflight(ws)
    assert pf["reason"] == "inferred" and not {"build", "environment_version"} & pf.keys()
    assert rc.unbuilt_head(ws, rc.check_environment(ws)) is None


@needs_client
def test_unpushed_commits_are_served_the_same_way(ws, compose):
    """Falsified if a content commit that is not pushed yet is judged differently from a pushed one (the version is
    what must be pushed, and it is), or an unpushed code commit above a built ancestor is served."""
    _built_at_base(ws, compose)
    (ws / STUDY).parent.mkdir(parents=True)
    (ws / STUDY).write_text("name: s1\n")
    _git(ws, "add", STUDY)
    _git(ws, "commit", "-q", "-m", "unpushed study")
    assert _running(ws) == 3
    path, text = _code_edit(ws)
    (ws / path).write_text(text)
    _git(ws, "add", path)
    _git(ws, "commit", "-q", "-m", "unpushed code")
    assert _running(ws) is None


# -- at the registry's own pin ----------------------------------------------------------------------------------------


def _pinned_at_head(ws, compose) -> str:
    base = _head(ws)
    compose.entries = [{**e, "commit": base} if e["id"] == ENTRY else e for e in compose.entries]
    return base


@needs_client
def test_at_the_registrys_pin_a_study_edit_is_offered_a_plain_commit_and_a_code_edit_is_not(ws, compose):
    """Falsified if a workspace whose code is the registry's pinned commit, with no version of its own built, is offered
    "Commit and build" for a study edit (a run there goes to the pin and needs no version), or is offered a plain Commit
    for an edit to package code."""
    _pinned_at_head(ws, compose)
    (ws / STUDY).parent.mkdir(parents=True)
    (ws / STUDY).write_text("name: s1\n")
    assert rc.dispatch_preflight(ws)["build"] == {
        "available": True, "reason": None, "route": "source", "dirty": True, "needs_build": False, "at_pin": True}
    path, text = _code_edit(ws)
    (ws / path).write_text(text)
    build = rc.dispatch_preflight(ws)["build"]
    assert build["needs_build"] is True and "at_pin" not in build


@needs_client
def test_commit_without_a_build_at_the_pin_pushes_the_study_and_names_no_version(ws, compose):
    """Falsified if "Commit" at the pin is refused for lack of a version, builds one, or answers with a version that does
    not exist; or if a code edit at the pin is committed through it."""
    _pinned_at_head(ws, compose)
    (ws / STUDY).parent.mkdir(parents=True)
    (ws / STUDY).write_text("name: s1\n")
    body, status = cb.start(ws, {"paths": [STUDY], "build": False})
    assert status == 202, body
    assert (body["dispatched"], body["number"], body["environment"], body["at_pin"]) == (False, None, None, True)
    assert _git(ws, "rev-parse", "origin/feature").strip() == _head(ws) == body["commit"]
    assert not compose.posted("/registry/mash-ups/versions") and not compose.posted("/registry/mash-ups/versions/check")
    path, text = _code_edit(ws)
    (ws / path).write_text(text)
    before = _head(ws)
    body, status = cb.start(ws, {"paths": [path], "build": False})
    assert (status, body["reason"]) == (409, "build-needed") and _head(ws) == before


@needs_client
def test_a_clean_checkout_at_the_pin_says_so_and_a_commit_there_leaves_no_phantom_build(ws, compose):
    """Falsified if a clean checkout at the registry's pin is not reported as such (``build.at_pin``): the card would
    offer a build nobody needs, or, after a "Commit" there, show 'nothing is built for this commit yet' as a build in
    flight for three minutes."""
    _pinned_at_head(ws, compose)
    assert rc.dispatch_preflight(ws)["build"] == {
        "available": True, "reason": None, "route": "source", "dirty": False, "at_pin": True}
    (ws / STUDY).parent.mkdir(parents=True)
    (ws / STUDY).write_text("name: s1\n")
    body, status = cb.start(ws, {"paths": [STUDY], "build": False})
    assert status == 202
    assert rc.dispatch_preflight(ws)["build"].get("at_pin") is True


@needs_client
def test_a_commit_without_a_build_is_refused_for_an_entry_built_from_an_image(ws, compose, monkeypatch):
    """Falsified if a workspace whose commits are built by its image workflow can commit and push through
    ``build: false`` with no build (the image route has no such path)."""
    monkeypatch.setattr(cb, "_route", lambda ws_root: {"source": False, "name": "env", "image": "ghcr.io/x/y@sha256:1"})
    before = _head(ws)
    body, status = cb.start(ws, {"build": False, "paths": []})
    assert (status, body["reason"]) == (409, "build-needed") and _head(ws) == before


@needs_client
def test_a_run_from_a_dirty_checkout_says_so(ws, compose):
    """Falsified if the commit tag claims the studies a run used were committed when the checkout had uncommitted changes
    (a run exports the working tree): ``+dirty`` follows the commit, and only then; and landing records it."""
    head = _head(ws)
    assert rc._workspace_tag(ws) == [f"{rc.WORKSPACE_COMMIT_TAG}{head}"]
    (ws / STUDY).parent.mkdir(parents=True)
    (ws / STUDY).write_text("name: s1\n")
    [tag] = rc._workspace_tag(ws)
    assert tag == f"{rc.WORKSPACE_COMMIT_TAG}{head}+dirty" and len(tag) <= 64
    manifest: dict = {"environments": []}
    rc.stamp_manifest(manifest, None, ("owner/repo", "b" * 40), f"{head}+dirty")
    assert (manifest["code_version"]["workspace_git_sha"], manifest["code_version"]["workspace_git_dirty"]) == (head, True)


def test_a_run_at_the_pin_still_records_the_commit_it_was_launched_from():
    """Falsified if a run with no build commit (the registry's pin ran) loses the commit whose studies it used: the goal is
    that every run records what ran and which commit's content it used."""
    manifest: dict = {"environments": []}
    rc.stamp_manifest(manifest, None, None, "c" * 40)
    assert manifest["code_version"]["git_sha"] is None and manifest["code_version"]["workspace_git_sha"] == "c" * 40
    assert "workspace_git_dirty" not in manifest["code_version"]
