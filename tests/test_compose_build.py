""""Commit and build" (lib/compose_build.py; docs/backend-compose-api.md, "Building a commit").

Evidence, kept apart:

* **git**: real repositories under the test's tmp dir, with a bare ``origin``. Nothing about git is faked.
* **GitHub Actions**: the real answers GitHub gave for viva-biogears' runs (``tests/_fixtures/compose_build/``,
  provenance in its README), served to ``github_auth.api_request`` by path. That proves how the workbench reads
  GitHub's answers, and which requests it makes. It does not prove GitHub runs the workflow: the dispatched run
  46528356607 did (viva-biogears PR #27).
* **The registry**: a local registry (``tests/_oci_registry.py``) serving the real manifest and config bytes ghcr.io
  served for that run's image, behind ghcr.io's bearer challenge.

What none of these proves is that compose-api registers and runs the version. Only the live run does
(docs/backend-compose-api.md). ``VIVARIUM_WORKBENCH_LIVE_COMPOSE`` adds the read-only live checks at the end.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from _oci_registry import OciRegistry, digest_of
from vivarium_workbench.lib import compose_build as cb
from vivarium_workbench.lib import github_auth
from vivarium_workbench.lib.remote_run_compose import ComposeDispatchError

FIX = Path(__file__).parent / "_fixtures" / "compose_build"
COMMIT = "fe771848f25b54fd154f6569ebed5036b9b7b3e7"  # viva-biogears PR #27's head, built by run 46528356607
REPO = "vivarium-collective/viva-biogears"
IMAGE_NAME = "vivarium-collective/viva-biogears-compose"
MANIFEST = (FIX / f"ghcr_manifest_sha-{COMMIT}.json").read_bytes()
CONFIG = (FIX / f"ghcr_config_{COMMIT}.json").read_bytes()
DOCKER_V2 = "application/vnd.docker.distribution.manifest.v2+json"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
       "-c", "core.hooksPath=/dev/null"]


def _fix(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """No developer login decides anything here: no gh CLI login, keyring or token env var, an empty image cache."""
    home = tmp_path / "home"
    home.mkdir()
    for k in ("GH_TOKEN", "GITHUB_TOKEN", "VIVARIUM_WORKBENCH_GH_TOKEN", "VIVARIUM_DASHBOARD_GH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GH_CONFIG_DIR", str(home / "gh"))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")
    github_auth._set_cached_session(None)
    for cache in (cb._IMAGES, cb._MISSES, cb._TYPICAL):
        cache.clear()
    yield
    github_auth._set_cached_session(None)
    for cache in (cb._IMAGES, cb._MISSES, cb._TYPICAL):
        cache.clear()


def _signed_in_to_github() -> None:
    github_auth._set_cached_session(github_auth.Session(login="tester", token="ghp_test", source="device_flow"))


# -- git --------------------------------------------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    return subprocess.run([*GIT, "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def checkout(tmp_path) -> Path:
    """A clone on a workstream branch whose origin is a bare repository, every commit unsigned."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    repo = tmp_path / "ws"
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    for k, v in (("user.name", "t"), ("user.email", "t@example.org"), ("commit.gpgsign", "false"),
                 ("core.hooksPath", "/dev/null")):
        _git(repo, "config", k, v)
    (repo / "model.py").write_text("RATE = 1\n")
    (repo / "old name.py").write_text("x = 1\n")
    (repo / "gone.py").write_text("y = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "push", "-q", "origin", "HEAD:main")
    _git(repo, "checkout", "-q", "-b", "feature")
    _git(repo, "push", "-q", "-u", "origin", "feature")
    return repo


def _dirty(repo: Path) -> None:
    (repo / "model.py").write_text("RATE = 2\n")                 # modified
    (repo / "gone.py").unlink()                                 # deleted
    _git(repo, "mv", "old name.py", "new name.py")              # renamed, a space in each name
    (repo / "pkg").mkdir()
    (repo / "pkg" / "step.py").write_text("z = 1\n")            # untracked, in an untracked directory
    for generated in ("reports/r.html", "out/x.bin", ".pbg/state.json"):
        (repo / generated).parent.mkdir(exist_ok=True)
        (repo / generated).write_text("generated\n")


def test_the_commit_takes_every_change_and_never_generated_output(checkout):
    """Falsified if a modified, deleted, renamed (with a space) or untracked file is missed, or if generated output
    (reports/, out/, .pbg/) gets in: the dirty banner's rule, read NUL-separated."""
    _dirty(checkout)
    assert cb.changed_paths(checkout) == ["gone.py", "model.py", "new name.py", "old name.py", "pkg/step.py"]


def test_commit_and_push_commits_only_the_changes_and_pushes_the_workstream_branch(checkout):
    """Falsified if the commit leaves a change out, takes a report someone staged, does not reach origin's branch, or
    answers another commit than the one pushed."""
    _dirty(checkout)
    _git(checkout, "add", "-f", "reports/r.html")  # staged by hand: must stay staged, out of the commit
    out = cb.commit_and_push(checkout, "change the rate")
    assert out["branch"] == "feature" and out["commit"] == _git(checkout, "rev-parse", "HEAD").strip()
    committed = set(_git(checkout, "show", "--no-renames", "--name-only", "--format=", "HEAD").split("\n")) - {""}
    assert committed == {"gone.py", "model.py", "new name.py", "old name.py", "pkg/step.py"}
    assert _git(checkout, "log", "-1", "--format=%s") == "change the rate\n"
    assert _git(checkout, "diff", "--cached", "--name-only") == "reports/r.html\n"
    assert _git(checkout, "rev-parse", "origin/feature").strip() == out["commit"]
    assert cb.is_pushed(checkout, "feature", out["commit"])


def test_a_clean_pushed_head_is_built_as_it_is(checkout):
    """Falsified if a clean tree makes an empty commit, or is refused, instead of being built at HEAD."""
    head = _git(checkout, "rev-parse", "HEAD").strip()
    out = cb.commit_and_push(checkout, "")
    assert (out["commit"], out["committed"]) == (head, [])


@pytest.mark.parametrize("where", ["main", "detached"])
def test_main_and_a_detached_head_are_never_committed_to(checkout, where):
    """Falsified if the button commits to main (the integration branch) or to no branch at all."""
    _git(checkout, "checkout", "-q", "main" if where == "main" else "--detach")
    _dirty(checkout)
    before = _git(checkout, "rev-parse", "HEAD")
    with pytest.raises(ComposeDispatchError) as e:
        cb.commit_and_push(checkout, "x")
    assert e.value.status == 409 and e.value.body["reason"] == ("protected-branch" if where == "main" else "detached")
    assert _git(checkout, "rev-parse", "HEAD") == before


def test_a_template_layouts_generated_report_is_not_a_change_but_a_committed_result_is(checkout):
    """Falsified if the dashboard's own re-rendered report, where a template workspace's ``layout:`` puts it
    (``workspace/reports/index.html``, rewritten by every ``serve``), would be committed and built, or if a committed
    result next to it would be left out (the rule a remote run's cleanliness check uses, #1250)."""
    (checkout / "workspace.yaml").write_text("name: t\nlayout:\n  reports: workspace/reports\n")
    reports = checkout / "workspace" / "reports"
    reports.mkdir(parents=True)
    (reports / "index.html").write_text("starter\n")
    (reports / "model.html").write_text("a result v1\n")
    _git(checkout, "add", "-A")
    _git(checkout, "commit", "-q", "-m", "template layout")
    (reports / "index.html").write_text("re-rendered by serve\n")
    assert cb.changed_paths(checkout) == []
    (reports / "model.html").write_text("a result v2\n")
    assert cb.changed_paths(checkout) == ["workspace/reports/model.html"]


def test_a_repository_inside_the_workspace_is_refused_not_committed_as_a_broken_submodule(checkout):
    """Falsified if an untracked git repository inside the workspace is committed (as a gitlink with no .gitmodules,
    a submodule nobody can check out) instead of being refused with its path."""
    nested = checkout / "vendor" / "lib"
    nested.mkdir(parents=True)
    subprocess.run([*GIT, "-C", str(nested), "init", "-q"], check=True)
    (nested / "x.py").write_text("x = 1\n")
    subprocess.run([*GIT, "-C", str(nested), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(nested), "commit", "-q", "-m", "inner"], check=True)
    (checkout / "model.py").write_text("RATE = 3\n")
    assert cb._status_entries(checkout)[1] == ["vendor/lib/"]
    assert "vendor/lib/" not in cb.changed_paths(checkout)
    before = _git(checkout, "rev-parse", "HEAD")
    with pytest.raises(ComposeDispatchError) as e:
        cb.commit_and_push(checkout, "x")
    assert (e.value.status, e.value.body["reason"], e.value.body["paths"]) == (409, "nested-repository", ["vendor/lib/"])
    assert _git(checkout, "rev-parse", "HEAD") == before


def test_paths_are_taken_literally_never_as_patterns(checkout):
    """Falsified if a file named like a pattern (``*``) widens the commit: a report staged by hand must stay out."""
    (checkout / "*").write_text("a file named star\n")
    for generated in ("reports/r.html",):
        (checkout / generated).parent.mkdir(exist_ok=True)
        (checkout / generated).write_text("generated\n")
    _git(checkout, "add", "-f", "reports/r.html")
    out = cb.commit_and_push(checkout, "star")
    assert out["committed"] == ["*"]
    assert set(_git(checkout, "show", "--name-only", "--format=", "HEAD").split()) == {"*"}
    assert _git(checkout, "diff", "--cached", "--name-only") == "reports/r.html\n"


def test_a_merge_in_progress_is_refused_with_why(checkout):
    """Falsified if a partial commit is attempted in the middle of a merge (git refuses it: a 500 with git's words)
    instead of a 409 that says to finish or abort the merge."""
    _git(checkout, "checkout", "-q", "-b", "other")
    (checkout / "model.py").write_text("RATE = 10\n")
    _git(checkout, "commit", "-q", "-am", "other")
    _git(checkout, "checkout", "-q", "feature")
    (checkout / "model.py").write_text("RATE = 20\n")
    _git(checkout, "commit", "-q", "-am", "feature")
    subprocess.run([*GIT, "-C", str(checkout), "merge", "-q", "other"], capture_output=True)  # conflicts: in progress
    with pytest.raises(ComposeDispatchError) as e:
        cb.commit_and_push(checkout, "x")
    assert (e.value.status, e.value.body["reason"]) == (409, "operation-in-progress")
    assert "a merge" in e.value.body["error"]
    assert cb.changes(checkout)[0]["operation"] == "a merge"


def test_what_the_person_confirmed_is_what_is_committed_or_nothing_is(checkout):
    """Falsified if the commit takes files the confirmation did not list (they changed in between), or if the
    confirmation's list is not the commit's own (``changes`` reads the same rule)."""
    (checkout / "model.py").write_text("RATE = 4\n")
    listed = cb.changes(checkout)[0]
    assert (listed["branch"], listed["workstream"], listed["changed"], listed["nested"]) == (
        "feature", True, ["model.py"], [])
    (checkout / "late.py").write_text("late = 1\n")  # appears after the person looked
    before = _git(checkout, "rev-parse", "HEAD")
    with pytest.raises(ComposeDispatchError) as e:
        cb.commit_and_push(checkout, "x", expected=listed["changed"])
    assert (e.value.status, e.value.body["reason"], e.value.body["changed"]) == (
        409, "changes-moved", ["late.py", "model.py"])
    assert _git(checkout, "rev-parse", "HEAD") == before
    assert cb.commit_and_push(checkout, "x", expected=["model.py", "late.py"])["committed"] == ["late.py", "model.py"]


def test_on_main_the_confirmation_says_why_it_cannot_build(checkout):
    _git(checkout, "checkout", "-q", "main")
    out = cb.changes(checkout)[0]
    assert (out["workstream"], out["reason"], out["branch"]) == (False, "protected-branch", "main")


# -- GitHub Actions ---------------------------------------------------------------------------------------------------


class _GitHub:
    """``github_auth.api_request``, answered from the real captures by request path."""

    def __init__(self, answers: dict) -> None:
        self.answers = answers
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method, path, *, token, payload=None, timeout=15.0):
        assert token == "ghp_test"
        self.calls.append((method, path, payload))
        status, body = self.answers.get((method, path), (404, {"message": "Not Found"}))
        return status, body


def _runs_path(commit: str) -> str:
    return f"/repos/{REPO}/actions/runs?head_sha={commit}&per_page=50"


def _image_runs_path(commit: str) -> str:
    return f"/repos/{REPO}/actions/workflows/compose-image.yml/runs?head_sha={commit}&per_page=20"


def test_a_build_in_progress_is_read_step_by_step_from_githubs_answer(monkeypatch):
    """Falsified if the run that pushes the image is not told apart from the pull request's run of the same workflow
    (which only tests it) and from other CI, or if its steps are not counted from GitHub's answer."""
    gh = _GitHub({("GET", _runs_path(COMMIT)): (200, _fix("actions_runs_fe77184_midbuild.json")),
                  ("GET", f"/repos/{REPO}/actions/runs/46528356607/jobs?per_page=50"):
                      (200, _fix("actions_jobs_46528356607_midbuild.json"))})
    monkeypatch.setattr(github_auth, "api_request", gh)
    runs = cb.ci_runs(REPO, COMMIT, "ghp_test")
    by_id = {r["id"]: r for r in runs}
    build = next(r for r in runs if r["builds_image"])
    assert build["id"] == 46528356607 and build["event"] == "workflow_dispatch"
    assert (build["steps_done"], build["steps_total"], build["current_step"]) == (4, 14, "Build (linux/amd64)")
    assert by_id[46528329544]["builds_image"] is False  # compose-image.yml's pull_request run
    assert by_id[46528329483]["name"] == "biogears-engine-ci" and by_id[46528329483]["builds_image"] is False


def test_only_an_unfinished_image_build_is_asked_for_its_steps(monkeypatch):
    """Falsified if a poll asks GitHub for the jobs of a build that already succeeded, or of runs that decide nothing
    here (the pull request's run, other CI): one call per run per poll otherwise."""
    gh = _GitHub({("GET", _runs_path(COMMIT)): (200, _fix("actions_runs_fe77184_done.json"))})
    monkeypatch.setattr(github_auth, "api_request", gh)
    build = next(r for r in cb.ci_runs(REPO, COMMIT, "ghp_test") if r["builds_image"])
    assert build["conclusion"] == "success" and "steps_total" not in build
    assert [c[1] for c in gh.calls] == [_runs_path(COMMIT)]


def test_a_run_github_could_not_start_fails_the_build_and_says_so(monkeypatch):
    """Falsified if a failed run with no jobs at all (run 46220259002: GitHub never started the workflow) is shown as
    building, or with an empty reason."""
    commit = "c4e48826a" + "0" * 31
    gh = _GitHub({("GET", _runs_path(commit)): (200, _fix("actions_runs_c4e4882_failed.json")),
                  ("GET", f"/repos/{REPO}/actions/runs/46220259002/jobs?per_page=50"):
                      (200, _fix("actions_jobs_46220259002_failed.json"))})
    monkeypatch.setattr(github_auth, "api_request", gh)
    (build,) = [r for r in cb.ci_runs(REPO, commit, "ghp_test") if r["builds_image"]]
    assert build["steps_total"] == 0
    phase = cb._phase(_facts(build=build))
    assert phase["phase"] == "failed" and _stage(phase, "build") == "failed"
    assert "GitHub could not start the workflow" in phase["message"]


def test_a_failed_job_names_its_step_and_its_page(monkeypatch):
    """Falsified if a build that failed in a step is shown without that step or without its job's page. GitHub's real
    answer for run 46528356607 (it succeeded) with one step's conclusion set to failure, as a failed run reports it."""
    jobs = _fix("actions_jobs_46528356607_done.json")
    step = next(s for s in jobs["jobs"][0]["steps"] if s["name"] == "Job command in docker, as a non-root user")
    step["conclusion"] = "failure"
    runs = _fix("actions_runs_fe77184_done.json")
    for r in runs["workflow_runs"]:
        if r["id"] == 46528356607:
            r["conclusion"] = "failure"
    gh = _GitHub({("GET", _runs_path(COMMIT)): (200, runs),
                  ("GET", f"/repos/{REPO}/actions/runs/46528356607/jobs?per_page=50"): (200, jobs)})
    monkeypatch.setattr(github_auth, "api_request", gh)
    build = next(r for r in cb.ci_runs(REPO, COMMIT, "ghp_test") if r["builds_image"])
    assert build["failed_step"] == "Job command in docker, as a non-root user"
    assert build["failed_url"] == jobs["jobs"][0]["html_url"]
    phase = cb._phase(_facts(build=build))
    assert (phase["phase"], phase["retry"]) == ("failed", "start")
    assert phase["message"].endswith("Job command in docker, as a non-root user")


@pytest.mark.parametrize("status, reason", [(403, "github-forbidden"), (401, "github-error"), (500, "github-error")])
def test_a_refusal_from_github_is_answered_as_itself_and_a_failure_as_a_502(monkeypatch, status, reason):
    """Falsified if a 403 (no access, a rate limit, SAML) reads as a 502, which the page polls every 10 s forever and
    so keeps a rate limit exhausted; only GitHub failing (5xx) is worth asking again."""
    monkeypatch.setattr(github_auth, "api_request", lambda *a, **k: (status, {"message": "nope"}))
    with pytest.raises(ComposeDispatchError) as e:
        cb.ci_runs(REPO, COMMIT, "ghp_test")
    assert (e.value.status, e.value.body["reason"]) == ({403: 403, 401: 401, 500: 502}[status], reason)


def test_the_build_duration_never_fails_the_status(monkeypatch):
    """Falsified if the one cosmetic call (how long the last build took, for the bar's fill) failing fails the status."""
    monkeypatch.setattr(github_auth, "api_request", lambda *a, **k: (500, {"message": "boom"}))
    assert cb._typical_or_none(REPO, "ghp_test") is None


def test_a_busy_credential_store_is_a_503_the_page_asks_again_never_a_refusal(checkout, monkeypatch):
    """Falsified (found live, 2026-12-01): the compose-api client's credential store busy for a moment (another
    process holding the stored login past the client's 30 s) came back as the permanent 409 ``sign-in-setup``, which
    stops the page's polling in the middle of a build. It is a 503 the page asks again."""
    import contextlib

    from compose_api_client.ext import StorageError

    from vivarium_workbench.lib import remote_run_compose

    _git(checkout, "remote", "set-url", "origin", f"https://github.com/{REPO}.git")
    _signed_in_to_github()
    head = _git(checkout, "rev-parse", "HEAD").strip()
    monkeypatch.setattr(github_auth, "api_request", _GitHub({("GET", _runs_path(head)): (200, {"workflow_runs": []})}))

    @contextlib.contextmanager
    def busy(*a, **k):
        raise StorageError("the session is held by another process")
        yield
    monkeypatch.setattr(remote_run_compose, "_session", busy)
    body, status = cb.status(checkout)
    assert (status, body["reason"]) == (503, "credential-store-busy"), body


def test_github_that_cannot_be_reached_is_a_502_not_a_crash(monkeypatch):
    """Falsified if a network failure to GitHub escapes as an unhandled error (a plain-text 500 that stops the
    page's polling) instead of an answer that says GitHub could not be reached."""
    import urllib.error

    def down(*a, **k):
        raise urllib.error.URLError("no route to host")
    monkeypatch.setattr(github_auth, "api_request", down)
    with pytest.raises(ComposeDispatchError) as e:
        cb.ci_runs(REPO, COMMIT, "ghp_test")
    assert (e.value.status, e.value.body["reason"]) == (502, "github-unreachable")


def test_one_click_builds_once_and_a_failed_build_is_built_again(monkeypatch):
    """Falsified if a second click dispatches a second build of the same commit, or if a failed build blocks
    building it again. The dispatch asks GitHub to name the run it starts (``return_run_details``)."""
    example = _fix("github_dispatch_response_example.json")
    dispatch = ("POST", f"/repos/{REPO}/actions/workflows/compose-image.yml/dispatches")
    gh = _GitHub({("GET", _image_runs_path(COMMIT)): (200, {"workflow_runs": []}), dispatch: (200, example)})
    monkeypatch.setattr(github_auth, "api_request", gh)
    assert cb.dispatch_build(REPO, "feature", COMMIT, "ghp_test") == {
        "run_id": example["workflow_run_id"], "url": example["html_url"], "dispatched": True}
    assert gh.calls[-1] == ("POST", dispatch[1], {"ref": "feature", "return_run_details": True})

    going = _fix("actions_runs_fe77184_midbuild.json")
    gh.answers[("GET", _image_runs_path(COMMIT))] = (200, going)
    again = cb.dispatch_build(REPO, "feature", COMMIT, "ghp_test")
    assert (again["run_id"], again["dispatched"]) == (46528356607, False)
    assert [c for c in gh.calls if c[0] == "POST"] == [gh.calls[1]]

    failed = json.loads(json.dumps(going))
    for run in failed["workflow_runs"]:
        run.update(status="completed", conclusion="failure")
    gh.answers[("GET", _image_runs_path(COMMIT))] = (200, failed)
    assert cb.dispatch_build(REPO, "feature", COMMIT, "ghp_test")["dispatched"] is True


def test_a_repository_without_the_image_workflow_is_told_so(monkeypatch):
    """Falsified if a repository with no compose-image.yml reads as a GitHub failure rather than as what it lacks."""
    monkeypatch.setattr(github_auth, "api_request", _GitHub({}))
    with pytest.raises(ComposeDispatchError) as e:
        cb.dispatch_build(REPO, "feature", COMMIT, "ghp_test")
    assert (e.value.status, e.value.body["reason"]) == (409, "no-image-workflow")


def test_the_progress_fill_is_paced_by_the_last_real_build(monkeypatch):
    """Falsified if the build stage's time-based fill is not the last successful run's own duration."""
    gh = _GitHub({("GET", f"/repos/{REPO}/actions/workflows/compose-image.yml/runs?status=success&per_page=1"):
                  (200, _fix("actions_workflow_last_success.json"))})
    monkeypatch.setattr(github_auth, "api_request", gh)
    run = _fix("actions_workflow_last_success.json")["workflow_runs"][0]
    assert (run["run_started_at"], run["updated_at"]) == ("2026-11-30T17:59:34Z", "2026-11-30T18:09:37Z")
    assert cb.typical_build_ms(REPO, "ghp_test") == (10 * 60 + 3) * 1000
    cb.typical_build_ms(REPO, "ghp_test")
    assert len(gh.calls) == 1, "read once, then kept for TYPICAL_TTL"


def test_github_signed_out_is_a_401_that_says_how_to_sign_in():
    with pytest.raises(ComposeDispatchError) as e:
        cb._github_token()
    assert (e.value.status, e.value.body["reason"]) == (401, "github-unauthenticated")


# -- the registry -----------------------------------------------------------------------------------------------------


@pytest.fixture
def registry():
    r = OciRegistry(IMAGE_NAME).start()
    r.add_manifest(MANIFEST, DOCKER_V2, f"sha-{COMMIT}")
    r.add_blob(CONFIG)
    yield r
    r.stop()


def test_the_commits_image_is_found_by_its_tag_and_named_by_its_label(registry):
    """Falsified if the workbench does not answer ghcr.io's bearer challenge, names the image by anything but the
    manifest's digest, or reads the commit from anywhere but the image's own revision label."""
    found = cb.image_for_commit(registry.repository, COMMIT)
    assert found == {"ref": f"{registry.repository}@sha256:f40c0b2b9f9ffeca859d70c7221a3c98535d00f7bf133a4d6af7d905c7db813c",
                     "digest": "sha256:f40c0b2b9f9ffeca859d70c7221a3c98535d00f7bf133a4d6af7d905c7db813c",
                     "revision": COMMIT}
    assert digest_of(MANIFEST) == found["digest"], "the real manifest's sha256 is the digest ghcr.io answered"
    assert registry.calls[0] == (f"/v2/{IMAGE_NAME}/manifests/sha-{COMMIT}", None)  # unauthenticated first: 401
    assert registry.calls[1][0] == "/token"


def test_a_private_image_is_read_with_the_github_session_on_an_allowed_registry(monkeypatch):
    """Falsified if a private package on an allowed registry (ghcr.io; here a local one added to the allow-list)
    cannot be read with the GitHub session, or if the session is offered before an anonymous try."""
    r = OciRegistry(IMAGE_NAME, private=True, basic="tester:ghp_test").start()
    try:
        monkeypatch.setattr(cb, "CREDENTIAL_REGISTRIES", frozenset({r.host}))
        r.add_manifest(MANIFEST, DOCKER_V2, f"sha-{COMMIT}")
        r.add_blob(CONFIG)
        with pytest.raises(ComposeDispatchError) as refused:  # no credentials: the registry refuses, never "no image"
            cb.image_for_commit(r.repository, COMMIT)
        # a refusal does not pass by asking again: a 403 (the page stops polling), not a 502 it retries
        assert (refused.value.status, refused.value.body["reason"]) == (403, "registry-refused")
        _signed_in_to_github()
        found = cb.image_for_commit(r.repository, COMMIT, basic=cb._registry_basic(r.repository))
        assert found is not None and found["revision"] == COMMIT
        token_calls = [auth for path, auth in r.calls if path == "/token"]
        assert token_calls[0] is None, "an anonymous token is asked for first"
        assert any((auth or "").startswith("Basic ") for auth in token_calls)
    finally:
        r.stop()


def test_the_github_token_never_reaches_a_registry_or_realm_off_the_allow_list(monkeypatch):
    """Falsified if the GitHub session's token goes anywhere but ghcr.io. The registry comes from compose-api's
    environment image, so a hostile or mistyped one names any host, and its challenge names any realm."""
    _signed_in_to_github()
    assert cb._registry_basic("ghcr.io/o/i") == "tester:ghp_test"
    assert cb._registry_basic("evil.example/o/i") is None
    assert cb._registry_basic("ghcr.io.evil.example/o/i") is None
    r = OciRegistry(IMAGE_NAME, private=True, basic="tester:ghp_test").start()   # not on the allow-list
    try:
        r.add_manifest(MANIFEST, DOCKER_V2, f"sha-{COMMIT}")
        r.add_blob(CONFIG)
        with pytest.raises(ComposeDispatchError) as refused:
            cb.image_for_commit(r.repository, COMMIT, basic="tester:ghp_test")   # even when a caller passes it
        assert all(not (auth or "").startswith("Basic ") for _, auth in r.calls)
        # the credentialed attempt was reached (and sent no Basic), not cut short by an earlier error
        assert (refused.value.status, refused.value.body["reason"]) == (403, "registry-refused")
        assert [path for path, _ in r.calls].count("/token") == 2
    finally:
        r.stop()
    # a plain-http realm off this machine is never asked (no request is made at all)
    assert cb._challenge_token('Bearer realm="http://evil.example/token",service="x"', "tester:ghp_test") is None


def test_the_github_token_never_follows_a_redirect(monkeypatch):
    """Falsified if the Basic credential sent to an allowed token endpoint is forwarded when it redirects."""
    sink = OciRegistry("sink").start()
    r = OciRegistry(IMAGE_NAME, private=True, basic="tester:ghp_test",
                    redirect_token_to=f"http://{sink.host}/token").start()
    try:
        monkeypatch.setattr(cb, "CREDENTIAL_REGISTRIES", frozenset({r.host}))
        r.add_manifest(MANIFEST, DOCKER_V2, f"sha-{COMMIT}")
        with pytest.raises(ComposeDispatchError):
            cb.image_for_commit(r.repository, COMMIT, basic="tester:ghp_test")
        assert any(path == "/token" and (auth or "").startswith("Basic ") for path, auth in r.calls)
        assert [auth for path, auth in sink.calls if path == "/token"] and all(
            not (auth or "").startswith("Basic ") for _, auth in sink.calls)
    finally:
        r.stop()
        sink.stop()


def test_an_image_labelled_with_another_commit_is_never_kept(registry):
    """Falsified if an image whose label is not the commit is remembered, so a corrected image pushed again to the
    same tag would go unseen until the server restarts."""
    other = "c" * 40
    registry.add_manifest(MANIFEST, DOCKER_V2, f"sha-{other}")   # its label says COMMIT, not `other`
    assert cb.image_for_commit(registry.repository, other)["revision"] == COMMIT
    assert (registry.repository, other) not in cb._IMAGES
    assert cb.image_for_commit(registry.repository, COMMIT) and (registry.repository, COMMIT) in cb._IMAGES


def test_an_unreachable_registry_is_a_502(monkeypatch):
    with pytest.raises(ComposeDispatchError) as e:
        cb.image_for_commit("127.0.0.1:9/o/i", COMMIT)   # nothing listens on port 9
    assert (e.value.status, e.value.body["reason"]) == (502, "registry-unreachable")


@pytest.mark.parametrize("fault, reason", [
    ("drop", "registry-unreachable"), ("truncate", "registry-unreachable"), (503, "registry-error"),
    (429, "registry-error"), (408, "registry-error"), (200, "registry-error"),
], ids=["connection-dropped", "answer-cut-short", "token-service-5xx", "rate-limited", "request-timeout",
        "no-token-in-a-200"])
def test_a_token_service_that_cannot_answer_is_a_502_the_page_asks_again_never_a_refusal(fault, reason):
    """Falsified if a token request the registry drops, cuts short, limits, fails or answers without a token reads as
    "the image is private" (a 403, which stops the page polling) or escapes as an internal error, instead of a 502 the
    page asks again. Only a 401 or 403 from the token service is a refusal. Seen on 2026-12-02: ghcr.io's token
    service closed connections unanswered during a GitHub outage, and the status said the public image was private."""
    r = OciRegistry(IMAGE_NAME, token_fault=fault).start()
    try:
        r.add_manifest(MANIFEST, DOCKER_V2, f"sha-{COMMIT}")
        r.add_blob(CONFIG)
        with pytest.raises(ComposeDispatchError) as e:
            cb.image_for_commit(r.repository, COMMIT)
        assert (e.value.status, e.value.body["reason"]) == (502, reason)
        assert "token service" in e.value.body["error"]
        assert [path for path, _ in r.calls] == [f"/v2/{IMAGE_NAME}/manifests/sha-{COMMIT}", "/token"]
        r.token_fault = None   # the token service is back: the next poll finds the image
        assert cb.image_for_commit(r.repository, COMMIT)["revision"] == COMMIT
    finally:
        r.stop()


def test_a_manifest_answer_cut_short_is_a_502_the_page_asks_again():
    """Falsified if a manifest answer the registry cuts short escapes as an internal error (http.client's
    IncompleteRead is not an OSError) instead of the registry-unreachable 502 the page asks again."""
    r = OciRegistry(IMAGE_NAME, manifest_fault="truncate").start()
    try:
        r.add_manifest(MANIFEST, DOCKER_V2, f"sha-{COMMIT}")
        r.add_blob(CONFIG)
        with pytest.raises(ComposeDispatchError) as e:
            cb.image_for_commit(r.repository, COMMIT)
        assert (e.value.status, e.value.body["reason"]) == (502, "registry-unreachable")
        r.manifest_fault = None
        assert cb.image_for_commit(r.repository, COMMIT)["revision"] == COMMIT
    finally:
        r.stop()


def test_no_image_yet_is_none_and_the_status_sees_it_at_the_next_poll(registry):
    """Falsified if a commit whose build has not pushed yet errors, or if the status's next poll does not see the
    image once it is pushed. The readiness check (``remember_miss``) asks again only after MISS_TTL."""
    other = "a" * 40
    assert cb.image_for_commit(registry.repository, other, remember_miss=True) is None
    registry.add_manifest(MANIFEST, DOCKER_V2, f"sha-{other}")
    asked = len(registry.calls)
    assert cb.image_for_commit(registry.repository, other, remember_miss=True) is None   # within MISS_TTL: not asked
    assert len(registry.calls) == asked
    assert cb.image_for_commit(registry.repository, other)["revision"] == COMMIT  # the status asks; the label decides


def test_an_index_is_named_by_its_own_digest_and_read_through_its_linux_amd64_image(registry):
    """Falsified if a multi-platform image is registered by a platform's digest instead of the index's, or if the
    label is read from another platform than the cluster's (linux/amd64)."""
    index = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": [
        {"mediaType": DOCKER_V2, "digest": "sha256:" + "0" * 64, "size": 1,
         "platform": {"architecture": "arm64", "os": "linux"}},
        {"mediaType": DOCKER_V2, "digest": digest_of(MANIFEST), "size": len(MANIFEST),
         "platform": {"architecture": "amd64", "os": "linux"}}]}).encode()
    commit = "b" * 40
    index_digest = registry.add_manifest(index, "application/vnd.oci.image.index.v1+json", f"sha-{commit}")
    found = cb.image_for_commit(registry.repository, commit)
    assert found["digest"] == index_digest and found["revision"] == COMMIT


@pytest.mark.parametrize("image, repository", [
    ("ghcr.io/vivarium-collective/viva-biogears-compose@sha256:" + "c" * 64, "ghcr.io/vivarium-collective/viva-biogears-compose"),
    ("ghcr.io/biosimulations/registry_env:f10645d9", "ghcr.io/biosimulations/registry_env"),
    ("127.0.0.1:5000/o/name:tag", "127.0.0.1:5000/o/name"),
    ("127.0.0.1:5000/o/name@sha256:" + "d" * 64, "127.0.0.1:5000/o/name"),
])
def test_the_repository_is_the_environments_image_without_its_digest_or_tag(image, repository):
    assert cb.image_repository(image) == repository


# -- phases -----------------------------------------------------------------------------------------------------------


def _facts(**over) -> dict:
    base = {"commit": COMMIT, "pushed": True, "environment": "viva-biogears", "repository": "ghcr.io/" + IMAGE_NAME,
            "build": None, "image": None, "version": None, "can_register": False, "signed_in": True}
    return {**base, **over}


def _stage(phase: dict, key: str) -> str:
    return next(s["state"] for s in phase["stages"] if s["key"] == key)


BUILT = {"id": 46528356607, "name": "Compose image", "conclusion": "success", "builds_image": True}
IMAGE = {"ref": f"ghcr.io/{IMAGE_NAME}@sha256:f40c", "digest": "sha256:f40c", "revision": COMMIT}


READY = {"number": 3, "state": "ready", "read_back": True}


@pytest.mark.parametrize("over, phase, stages, runnable, retry", [
    ({"pushed": False}, "idle", ["pending"] * 5, False, None),
    ({"build": {**BUILT, "conclusion": None, "steps_done": 4, "steps_total": 14, "current_step": "Build"}},
     "building", ["done", "active", "pending", "pending", "pending"], False, None),
    ({"build": {**BUILT, "conclusion": "failure", "steps_total": 14, "failed_step": "Build"}},
     "failed", ["done", "failed", "pending", "pending", "pending"], False, "start"),
    ({"build": BUILT}, "failed", ["done", "done", "failed", "pending", "pending"], False, None),
    ({"build": BUILT, "image": {**IMAGE, "revision": "f" * 40}}, "failed",
     ["done", "done", "failed", "pending", "pending"], False, None),
    ({"build": BUILT, "image": IMAGE, "can_register": True}, "register",
     ["done", "done", "done", "active", "pending"], False, None),
    ({"build": BUILT, "image": IMAGE, "can_register": False}, "needs-admin",
     ["done", "done", "done", "failed", "pending"], False, None),
    ({"build": BUILT, "image": IMAGE, "version": {"number": 3, "state": "building"}}, "registering",
     ["done", "done", "done", "done", "active"], False, None),
    ({"build": BUILT, "image": IMAGE, "version": {"number": 3, "state": "ready", "read_back": False}}, "registering",
     ["done", "done", "done", "done", "active"], False, None),
    ({"build": BUILT, "image": IMAGE, "version": READY}, "ready", ["done"] * 5, True, None),
    ({"build": BUILT, "image": IMAGE, "version": {"number": 3, "state": "failed", "failure": "pull failed"}},
     "failed", ["done", "done", "done", "failed", "pending"], False, "register"),
    ({"build": BUILT, "image": IMAGE, "version": {"number": 3, "state": "retired"}, "can_register": True},
     "failed", ["done", "done", "done", "failed", "pending"], False, None),
    ({"build": None, "image": IMAGE, "version": READY}, "ready", ["done"] * 5, True, None),
    # the commit's image (label checked) decides over a newer run of the workflow: a re-run going, or one that failed
    ({"build": {**BUILT, "conclusion": None}, "image": IMAGE, "can_register": True}, "register",
     ["done", "done", "done", "active", "pending"], False, None),
    ({"build": {**BUILT, "conclusion": "failure"}, "image": IMAGE, "can_register": False}, "needs-admin",
     ["done", "done", "done", "failed", "pending"], False, None),
])
def test_each_phase_follows_from_the_facts_that_decide_it(over, phase, stages, runnable, retry):
    """Falsified if a phase is reached from facts that do not decide it: above all, if a commit is runnable before
    compose-api's version is ready with its classes read back (what a run then names), if an image whose label names
    another commit is registrable, or if a retired version is registered again (a loop: compose-api answers the
    retired one) or a failure offers a retry that cannot help."""
    out = cb._phase(_facts(**over))
    assert out["phase"] == phase
    assert [s["state"] for s in out["stages"]] == stages
    assert out["runnable"] is runnable and out["retry"] == retry
    assert out["environment_version"] == (3 if phase == "ready" else None)


def test_a_version_is_matched_on_its_exact_image_whoever_made_it_and_in_any_state():
    """Falsified if a version is taken for a commit by anything looser than ``<repository>@<digest>`` (the real
    listing's viva-biogears@2, made by an administrator's CLI with its own note), or if a retired one is hidden (the
    status must say it was retired, never register it again)."""
    from compose_api_client.models import EnvironmentVersions

    listed = EnvironmentVersions.from_dict(_fix("compose_versions_viva_biogears.json"))
    v2 = next(v for v in listed.versions if v.number == 2)
    assert not str(v2.note).startswith(cb.NOTE_PREFIX)
    assert cb.matching_version(listed, v2.image).number == 2
    assert cb.matching_version(listed, v2.image.replace("c1e8", "c1e9")) is None
    v2.state = type(v2.state)("retired")
    assert cb.matching_version(listed, v2.image).number == 2
    image = {"ref": v2.image, "revision": COMMIT}
    assert cb.commit_version(listed, image, COMMIT).number == 2
    assert cb.commit_version(listed, {**image, "revision": "f" * 40}, COMMIT) is None


def test_the_note_names_the_commit_a_version_was_built_from():
    assert cb.built_from(f"vivarium-workbench: {REPO}@{COMMIT}") == (REPO, COMMIT)
    for other in (None, "viva-biogears 0.1.1 (1a412b3)", f"vivarium-workbench: {REPO}@{COMMIT[:7]}",
                  f"vivarium-workbench: a/b/c@{COMMIT}"):
        assert cb.built_from(other) is None


# -- live (read-only) -------------------------------------------------------------------------------------------------


@pytest.mark.skipif(not os.environ.get("VIVARIUM_WORKBENCH_LIVE_COMPOSE"),
                    reason="live check: set VIVARIUM_WORKBENCH_LIVE_COMPOSE=<compose-api base URL>")
def test_live_the_built_commits_image_on_ghcr_and_the_versions_compose_api_lists():
    """GETs only: ghcr.io answers the branch image PR #27's dispatched run pushed, labelled with its commit, and
    compose-api's real listing matches viva-biogears@2 on its exact image."""
    from compose_api_client.ext import ComposeSession

    found = cb.image_for_commit("ghcr.io/" + IMAGE_NAME, COMMIT)
    assert found is not None and found["revision"] == COMMIT
    assert found["digest"] == "sha256:f40c0b2b9f9ffeca859d70c7221a3c98535d00f7bf133a4d6af7d905c7db813c"
    with ComposeSession(os.environ["VIVARIUM_WORKBENCH_LIVE_COMPOSE"], tokens=None, timeout=30) as session:
        listed = session.environment_versions("viva-biogears")
    v2 = "ghcr.io/vivarium-collective/viva-biogears-compose@sha256:c1e88cda89a5e22bc1c790849a3c079bbe17e729382b8e0a8497409fa5397bdd"
    assert cb.matching_version(listed, v2).number == 2


@pytest.mark.skipif(not (os.environ.get("VIVARIUM_WORKBENCH_LIVE_COMPOSE") and os.environ.get("LIVE_BUILD_CHECKOUT")
                         and os.environ.get("LIVE_GITHUB_TOKEN")),
                    reason="live check: set VIVARIUM_WORKBENCH_LIVE_COMPOSE, LIVE_BUILD_CHECKOUT (a viva-biogears "
                           "checkout at a built commit) and LIVE_GITHUB_TOKEN")
def test_live_the_status_of_a_built_commit_from_github_ghcr_and_compose_api(monkeypatch):
    """GETs only, against the real services: viva-biogears PR #27's head (built by dispatch run 46528356607) reads as
    built, its image found and labelled with the commit, no version for it on compose-api, and an anonymous caller
    told registering needs an administrator."""
    checkout = Path(os.environ["LIVE_BUILD_CHECKOUT"])
    assert cb.head(checkout) == COMMIT, "the checkout must be at viva-biogears PR #27's head"
    monkeypatch.setenv("VIVARIUM_WORKBENCH_BACKEND_BASE_URL", os.environ["VIVARIUM_WORKBENCH_LIVE_COMPOSE"])
    for k in ("VIVARIUM_WORKBENCH_BACKEND_ENVIRONMENT", "COMPOSE_API_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    github_auth._set_cached_session(github_auth.Session(login="live", token=os.environ["LIVE_GITHUB_TOKEN"],
                                                        source="device_flow"))
    st = cb.build_status(checkout)
    assert (st["environment"], st["repo"]) == ("viva-biogears", REPO)
    assert st["build"]["id"] == 46528356607 and st["build"]["conclusion"] == "success"
    assert st["image"]["digest"] == "sha256:f40c0b2b9f9ffeca859d70c7221a3c98535d00f7bf133a4d6af7d905c7db813c"
    assert st["image"]["revision"] == COMMIT and st["version"] is None
    assert (st["phase"], st["can_register"], st["environment_version"]) == ("needs-admin", False, None)
    assert st["typical_ms"] and st["typical_ms"] > 60_000
