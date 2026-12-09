"""A run of a workspace whose registry entry has a mash-up of its own names that mash-up and the version that records
HEAD's commit, or is refused with the steps that make it runnable (lib/remote_run_compose.py: ``resolve_environment``,
``_recorded_version``; lib/compose_build.py: ``source_version``).

Evidence, kept apart:

* **git**: real repositories under the test's tmp dir. Nothing about git is faked: a refusal's ``git checkout`` step is
  run as written, and the workspace it leaves behind is resolved again.
* **compose-api's answers**: ``FakeCompose``, a stand-in at the HTTP edge only (``httpx.MockTransport``): the real
  ``compose_api_client`` session and all of the workbench's code run against it. The registry, the mash-up's versions
  and a version's detail with its read-back are RECORDED production answers (``tests/_fixtures/compose_build/
  production_*.json``, compose-api 0.7.124, ``vivarium-tyssue``'s own mash-up standing in for v2ecoli's). Only the
  fields a test is about are set on copies of them (a version's ``number``, ``state``, its entry's commit).
* **Not proven here**: that compose-api lists v2ecoli's ``mash-f3ae3f0e91@14`` to a particular caller. That is a live
  check, made with that caller's own sign-in.
"""
from __future__ import annotations

import copy
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from vivarium_workbench.lib import compose_build as cb
from vivarium_workbench.lib import github_auth
from vivarium_workbench.lib import remote_run_compose as rc

HERE = Path(__file__).parent
FIX = HERE / "_fixtures" / "compose_build"
FIXTURE_WS = HERE / "_fixtures" / "ws_increase_demo"
COMPOSITE = "pbg_ws_increase_demo.composites.increase-demo"
BASE = "https://compose.test"
ENTRY = "vivarium-tyssue"
MASH = "mash-66ce760a00"
REMOTE = "https://github.com/vivarium-collective/vivarium-tyssue.git"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
       "-c", "core.hooksPath=/dev/null"]


def _fix(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """No developer login, token or named environment decides anything here."""
    home = tmp_path / "home"
    home.mkdir()
    for k in ("GH_TOKEN", "GITHUB_TOKEN", rc.TOKEN_ENV_VAR, "XDG_CONFIG_HOME", "XDG_STATE_HOME",
              "VIVARIUM_WORKBENCH_BACKEND_ENVIRONMENT", "VIVARIUM_DASHBOARD_BACKEND_ENVIRONMENT",
              *[k for k in os.environ if k.startswith("COMPOSE_API_CLI_")]):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")
    monkeypatch.setenv("VIVARIUM_WORKBENCH_BACKEND_BASE_URL", BASE)
    github_auth._set_cached_session(None)
    yield
    github_auth._set_cached_session(None)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run([*GIT, "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def _head(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def ws(tmp_path) -> Path:
    """A workspace on branch ``main`` whose origin is the entry's GitHub repository, with two commits (``base`` then
    ``later``). The network is a local bare repository: git commands that reach the origin run with :func:`_network`,
    which sends the GitHub URL there (``insteadOf``, given in the environment, so the workspace's own config and
    ``git remote get-url origin`` still say GitHub, as the workbench reads them)."""
    dest = tmp_path / "ws"
    shutil.copytree(FIXTURE_WS, dest)
    (dest / ".gitignore").write_text("__pycache__/\n*.pyc\n.pbg/probe.pbg\n")
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(dest)], check=True)
    _git(dest, "remote", "add", "origin", REMOTE)
    _git(dest, "add", "-A")
    _git(dest, "commit", "-q", "-m", "base")
    (dest / "notes.txt").write_text("later\n")
    _git(dest, "add", "-A")
    _git(dest, "commit", "-q", "-m", "later")
    subprocess.run([*GIT, "-C", str(dest), "push", "-q", "origin", "main"], check=True, env=_network(tmp_path))
    return dest


def _network(tmp_path: Path) -> dict:
    """The environment of a git command that reaches the origin: the GitHub URL served by the local bare repository."""
    return {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{tmp_path / 'origin.git'}.insteadOf",
            "GIT_CONFIG_VALUE_0": REMOTE}


@pytest.fixture
def upstream(ws, tmp_path) -> str:
    """A commit that exists on the origin only (another person's, on a branch the workspace never fetched), as the
    commit a version records usually is."""
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], check=True)
    (other / "upstream.txt").write_text("upstream\n")
    _git(other, "add", "-A")
    _git(other, "commit", "-q", "-m", "upstream")
    _git(other, "push", "-q", "origin", "HEAD:refs/heads/elsewhere")
    commit = _head(other)
    assert subprocess.run(["git", "-C", str(ws), "cat-file", "-e", commit], capture_output=True).returncode != 0
    return commit


def _run_step(command: str, tmp_path: Path) -> None:
    """A step's command, run as a person pastes it into a shell (whose git reaches the origin)."""
    subprocess.run(["bash", "-c", command], check=True, capture_output=True, text=True, env=_network(tmp_path))


def _version(number: int, commit: str, state: str = "ready") -> dict:
    """A copy of the recorded version 2 of the mash-up with its number, state and entry commit set."""
    v = copy.deepcopy(_fix("production_versions_mash_66ce760a00.json")["versions"][0])
    v.update(number=number, database_id=1000 + number, state=state)
    v["spec"]["entries"][0]["install"]["commit"] = commit
    return v


def _classes_manifest(ws: Path) -> dict:
    """The recorded read-back, its components replaced by the workspace's own classes (what compose-api's describe
    script lists for an image that has them): the shape is the recorded one."""
    from vivarium_workbench.lib.pbg_export import export_composite_pbg

    exported = json.loads(export_composite_pbg(ws, COMPOSITE, ws / ".pbg" / "probe.pbg").read_text())
    interfaces = copy.deepcopy(_fix("production_version_mash_66ce760a00_2.json")["interfaces"])
    template = interfaces["components"][0]
    interfaces["components"] = [{**template, "address": a} for a in sorted(set(rc._addresses(exported)))
                                if not a.startswith("local:!process_bigraph.")]
    return interfaces


class FakeCompose:
    """compose-api at the HTTP edge: the recorded registry, and the mash-up's versions (the recorded listing unless a
    test sets ``versions``). Every request is kept in ``calls``."""

    def __init__(self, ws: Path, *, own_mash_up: bool = True) -> None:
        self.calls: list[httpx.Request] = []
        self.entries = _fix("production_entries_0.7.124.json")
        for e in self.entries:
            if e["id"] == ENTRY:
                e["module_roots"] = ["pbg_ws_increase_demo"]  # the workspace's own classes, as other run tests do
        self.environments = [e for e in _fix("production_environments_0.7.124.json")
                             if own_mash_up or e["name"] != MASH]
        recorded = _fix("production_versions_mash_66ce760a00.json")
        self.versions: list[dict] = recorded["versions"]
        self.default: int | None = recorded["default"]
        self.not_read_back: set[int] = set()
        self.forbidden: set[int] = set()  # listed, but 404 when read: the caller may not use them (registry.py _version)
        self.interfaces = _classes_manifest(ws)

    def pin(self, commit: str) -> None:
        """The registry's pin of the entry (``commit``), as an entry pinned by commit carries it."""
        for e in self.entries:
            if e["id"] == ENTRY:
                e["commit"] = commit

    def _detail(self, number: int) -> httpx.Response:
        found = next((v for v in self.versions if v["number"] == number), None)
        if found is None or number in self.forbidden:
            return httpx.Response(404, json={"detail": f"no version {MASH}@{number}"})
        detail = {**copy.deepcopy(_fix("production_version_mash_66ce760a00_2.json")), **copy.deepcopy(found)}
        if number in self.not_read_back:
            detail.pop("interfaces", None)
            detail.pop("findings", None)
        else:
            detail["interfaces"] = self.interfaces
        return httpx.Response(200, json=detail)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        method, path = request.method, request.url.path
        versions = f"/registry/environments/{MASH}/versions"
        if (method, path) == ("GET", "/registry/environments"):
            return httpx.Response(200, json=self.environments)
        if (method, path) == ("GET", "/registry/entries"):
            return httpx.Response(200, json=self.entries)
        if (method, path) == ("GET", versions):
            return httpx.Response(200, json={"environment": MASH, "kind": "mash-up", "default": self.default,
                                             "default_source": "api", "versions": self.versions})
        if method == "GET" and path.startswith(versions + "/"):
            return self._detail(int(path.rsplit("/", 1)[1]))
        if (method, path) == ("POST", "/simulation/run"):
            return httpx.Response(200, json={"simulation_database_id": 4706, "simulator_database_id": 282})
        return httpx.Response(404, json={"detail": f"the fake compose-api has no {method} {path}"})

    def session(self):
        from compose_api_client.ext import ComposeSession, StaticToken

        return ComposeSession(BASE, tokens=StaticToken("a-token"), timeout=10,
                              transport=httpx.MockTransport(self.handle))

    def asked(self, path: str) -> list[httpx.Request]:
        return [c for c in self.calls if c.url.path == path]


@pytest.fixture
def compose(ws, monkeypatch):
    fake = FakeCompose(ws)
    monkeypatch.setattr(rc, "_session", lambda timeout=rc.SESSION_TIMEOUT: fake.session())
    return fake


def _env(ws, **kw):
    with rc._session() as session:
        return rc.resolve_environment(session, ws, **kw)


def _refusal(ws) -> dict:
    with pytest.raises(rc.ComposeDispatchError) as e:
        _env(ws)
    assert e.value.status == 409
    return e.value.body


# -- the rule -------------------------------------------------------------------------------------------------------


def test_the_version_that_records_head_is_the_one_and_the_newest_ready_wins():
    """Falsified if a version recording another commit is chosen, or if a failed or older version is preferred to a
    newer ready one recording the same commit."""
    from compose_api_client.models import EnvironmentVersions

    raw = {"environment": MASH, "kind": "mash-up", "default": 1, "default_source": "api",
           "versions": [_version(4, "b" * 40, "failed"), _version(3, "a" * 40), _version(2, "a" * 40),
                        _version(1, "c" * 40)]}
    listing = EnvironmentVersions.from_dict(raw)
    assert cb.source_version(listing, ENTRY, "a" * 40).number == 3
    assert cb.source_version(listing, ENTRY, "c" * 40).number == 1
    assert cb.source_version(listing, ENTRY, "b" * 40).number == 4  # the newest when none is ready
    assert cb.source_version(listing, ENTRY, "d" * 40) is None
    assert cb.source_version(listing, "another-entry", "a" * 40) is None


# -- which environment and version a run names ----------------------------------------------------------------------


def test_a_checkout_at_a_built_commit_names_the_mash_up_and_that_version(ws, compose):
    """Falsified if the run names no environment (compose-api then picks the mash-up's default, another commit's
    code) or a version other than the one recording HEAD."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    env = _env(ws)
    assert (env["name"], env["version"], env["image"]) == (MASH, 3, None)
    assert env["module_roots"] == ["pbg_ws_increase_demo"]


def test_the_run_sends_that_environment_and_version(ws, compose):
    """Falsified if the submission itself does not carry the mash-up and the version recording HEAD."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    with rc._session() as session:
        sim, env = rc._dispatch(session, ws, COMPOSITE, {}, 2.0, [], tags=["t"], description="probe")
    assert sim == 4706
    [run] = compose.asked("/simulation/run")
    sent = dict(run.url.params)
    assert (sent.get("environment"), sent.get("environment_version")) == (MASH, "3"), sent


def test_a_checkout_no_version_records_is_refused_with_steps_that_work(ws, compose, upstream, tmp_path):
    """Falsified if a checkout no version records is sent (to the default), or if the refusal's steps do not make it
    runnable: the offered commit exists on the origin only, its step is run as a person pastes it, the workspace then
    resolves to that version on a branch of its own, and the way-back step returns it to ``main``."""
    compose.versions = [_version(3, upstream), *compose.versions]
    body = _refusal(ws)
    assert body["reason"] == "not-built" and body["environment"] == MASH and body["head"] == _head(ws)
    q = shlex.quote(str(ws))
    commands = [s.get("command") for s in body["next_steps"]]
    recorded = [v["spec"]["entries"][0]["install"]["commit"] for v in _fix(
        "production_versions_mash_66ce760a00.json")["versions"]]
    # every ready version, newest first (at most three), then the way back, then the way to a version of this commit
    assert commands[:3] == [f"git -C {q} fetch origin {c} && git -C {q} switch -c {MASH}-v{n} {c}"
                            for n, c in ((3, upstream), (2, recorded[0]), (1, recorded[1]))]
    assert commands[3] == f"git -C {q} switch main"
    assert commands[4].startswith(f"compose-api environments create {MASH} --note ")
    assert "must first move" in body["next_steps"][4]["text"]
    assert "Next: " in body["error"] and commands[0] in body["error"]
    assert not compose.asked("/simulation/run")

    _run_step(commands[0], tmp_path)
    assert _git(ws, "symbolic-ref", "--short", "HEAD").strip() == f"{MASH}-v3"
    assert _env(ws)["version"] == 3
    _run_step(commands[3], tmp_path)
    assert _git(ws, "symbolic-ref", "--short", "HEAD").strip() == "main"


def test_uncommitted_changes_are_set_aside_first(ws, compose, upstream, tmp_path):
    """Falsified if the steps switch commits under uncommitted changes, which a run would then export with the other
    commit's code: the stash step comes first, and running the steps in order leaves the run's tree clean."""
    compose.versions = [_version(3, upstream), *compose.versions]
    (ws / "notes.txt").write_text("an edit\n")
    (ws / "new.txt").write_text("new\n")
    steps = _refusal(ws)["next_steps"]
    assert steps[0]["command"] == f"git -C {shlex.quote(str(ws))} stash --include-untracked"
    _run_step(steps[0]["command"], tmp_path)
    _run_step(steps[1]["command"], tmp_path)
    assert _git(ws, "status", "--porcelain").strip() == ""
    assert _env(ws)["version"] == 3


def test_a_detached_checkout_gets_no_way_back_step(ws, compose):
    """Falsified if a checkout on no branch is offered ``git switch`` to a branch that does not exist."""
    _git(ws, "switch", "-q", "--detach", "HEAD")
    commands = [s["command"] for s in _refusal(ws)["next_steps"]]
    assert all("switch -c" in c for c in commands if " switch " in c), commands


def test_a_head_the_registry_already_pins_needs_only_an_administrator(ws, compose):
    """Falsified if the refusal sends a person to move the registry's pin when it is already at this commit: an
    environment administrator's ``create`` (entries resolved at their pins) makes the version."""
    compose.pin(_head(ws))
    last = _refusal(ws)["next_steps"][-1]
    assert "already pins" in last["text"] and "must first move" not in last["text"]
    assert last["command"].startswith(f"compose-api environments create {MASH}")


def test_the_launch_refuses_before_anything_is_sent(ws, compose):
    """Falsified if the card's launch accepts a checkout no version records: the detached runner would then start."""
    from vivarium_workbench.lib.backends.compose_api import ComposeApiRuns

    out, status = ComposeApiRuns().dispatch_composite(ws, {}, spec_id=COMPOSITE, overrides={}, emit_paths=[],
                                                      steps=2.0)
    assert status == 409 and out["reason"] == "not-built" and out["next_steps"], out
    assert not compose.asked("/simulation/run")


def test_the_readiness_check_carries_the_steps_for_the_card(ws, compose):
    """Falsified if the card's readiness check says ready (or drops the steps) for a checkout no version records,
    or is not ready for one a ready version records."""
    pf = rc.dispatch_preflight(ws)
    assert pf["ok"] is False and pf["reason"] == "not-built" and pf["target"] == "deployment"
    assert pf["next_steps"] and pf["message"] == pf["error"]
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    pf = rc.dispatch_preflight(ws)
    assert pf["ok"] is True and (pf["environment"], pf["environment_version"]) == (MASH, 3), pf


@pytest.mark.parametrize("state", ["resolving", "building"])
def test_a_version_of_head_not_ready_yet_is_refused_until_it_is(ws, compose, state):
    """Falsified if a run is sent while the version of HEAD is still being made, or if the refusal points anywhere
    but at waiting for it."""
    compose.versions = [_version(3, _head(ws), state), *compose.versions]
    body = _refusal(ws)
    assert f"{MASH}@3" in body["error"] and state in body["error"]
    assert [s["command"] for s in body["next_steps"]] == [f"compose-api environments versions {MASH}"]


def test_a_ready_version_whose_classes_are_not_read_back_is_refused(ws, compose):
    """Falsified if a run names a version whose classes compose-api has not read back: its check would fail."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    compose.not_read_back = {3}
    body = _refusal(ws)
    assert "read back" in body["error"]


@pytest.mark.parametrize("state", ["failed", "retired"])
def test_a_failed_or_retired_version_of_head_is_refused_and_says_so(ws, compose, state):
    """Falsified if a failed or retired version of HEAD is named, if the refusal hides its state, or if it tells the
    person to wait for a version that will never be ready."""
    compose.versions = [_version(3, _head(ws), state), *compose.versions]
    body = _refusal(ws)
    assert f"{MASH}@3 is {state}" in body["error"]
    assert "Run again once it is ready" not in body["error"]
    assert body["next_steps"][-1]["command"].startswith(f"compose-api environments create {MASH}")


def test_a_listed_version_the_caller_may_not_use_is_a_refusal_with_a_step(ws, compose):
    """Falsified if a version compose-api lists but will not let this caller read (404) ends as a generic error, or is
    named: the refusal says so and how to check the account the calls sign in as."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    compose.forbidden = {3}
    body = _refusal(ws)
    assert body["reason"] == "not-built" and "does not let this caller use it" in body["error"]
    assert [s["command"] for s in body["next_steps"]] == ["compose-api auth status --verify"]


def test_a_launch_that_pinned_no_version_never_sends_the_default(ws, compose):
    """Falsified if a run whose launch found no mash-up of the entry's own (so pinned no version) is sent to the
    mash-up compose-api has made since, at its default: the run works the version out again, or is refused."""
    pinned = {"commit": _head(ws), "environment_version": None}
    with rc._session() as session, pytest.raises(rc.ComposeDispatchError) as e:
        rc._dispatch(session, ws, COMPOSITE, {}, 2.0, [], tags=["t"], description="probe", pinned=pinned)
    assert e.value.body["reason"] == "not-built"
    assert not compose.asked("/simulation/run")
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    with rc._session() as session:
        rc._dispatch(session, ws, COMPOSITE, {}, 2.0, [], tags=["t"], description="probe", pinned=pinned)
    [run] = compose.asked("/simulation/run")
    assert dict(run.url.params).get("environment_version") == "3"


def test_the_launchs_pinned_resolution_never_lists_versions(ws, compose):
    """Falsified if the detached run, which sends the version its launch decided, works the version out again (or is
    refused) in another process: ``version=False`` names the mash-up and asks nothing more."""
    env = _env(ws, version=False)
    assert (env["name"], env["version"]) == (MASH, None)
    assert not compose.asked(f"/registry/environments/{MASH}/versions")


def test_an_entry_without_a_mash_up_of_its_own_is_unchanged(ws, monkeypatch):
    """Falsified if an entry with no mash-up of its own stops leaving the choice to compose-api."""
    fake = FakeCompose(ws, own_mash_up=False)
    monkeypatch.setattr(rc, "_session", lambda timeout=rc.SESSION_TIMEOUT: fake.session())
    env = _env(ws)
    assert (env["name"], env["version"]) == (None, None)
    assert not fake.asked(f"/registry/environments/{MASH}/versions")
