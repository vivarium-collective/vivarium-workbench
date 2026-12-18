"""A run of a workspace whose registry entry has a mash-up of its own names that mash-up and the version that records
HEAD's commit when a ready one does; otherwise it goes exactly as before, naming no environment (compose-api then runs
the mash-up's default). lib/remote_run_compose.py ``resolve_environment``; lib/compose_build.py ``source_version``,
``mash_up_version``.

Evidence, kept apart:

* **git**: real repositories under the test's tmp dir; nothing about git is faked.
* **compose-api's answers**: ``FakeCompose``, a stand-in at the HTTP edge only (``httpx.MockTransport``): the real
  ``compose_api_client`` session and all of the workbench's code run against it. The registry, the mash-up's versions
  and a version's detail with its read-back are RECORDED production answers (``tests/_fixtures/compose_build/
  production_*.json``, compose-api 0.7.124, ``vivarium-tyssue``'s own mash-up standing in for v2ecoli's). Only the
  fields a test is about are set on copies of them (a version's ``number``, ``state``, its entry's commit).
* **Not proven here**: which versions compose-api lists to a particular caller (``runnable_by``). That is a live check,
  made with that caller's own sign-in.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
from email.parser import BytesParser
from email.policy import HTTP
from pathlib import Path

import httpx
import pytest
import yaml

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
        self.forbidden: set[int] = set()  # 404 when read: the caller may not use them (registry.py _version)
        self.broken: set[int] = set()  # compose-api answers 500 for them
        self.interfaces = _classes_manifest(ws)

    def pin(self, commit: str) -> None:
        """The registry's pin of the entry (``commit``), as an entry pinned by commit carries it."""
        for e in self.entries:
            if e["id"] == ENTRY:
                e["commit"] = commit

    def _detail(self, number: int) -> httpx.Response:
        found = next((v for v in self.versions if v["number"] == number), None)
        if number in self.broken:
            return httpx.Response(500, json={"detail": "internal error"})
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


def _listing(*versions: dict, default: int | None = None):
    from compose_api_client.models import EnvironmentVersions

    return EnvironmentVersions.from_dict({"environment": MASH, "kind": "mash-up", "default": default,
                                          "default_source": "api", "versions": list(versions)})


def _submitted(compose) -> tuple:
    [run] = compose.asked("/simulation/run")
    sent = dict(run.url.params)
    return sent.get("environment"), sent.get("environment_version")


def _dispatch(ws, *, emit_paths=(), **kw):
    with rc._session() as session:
        return rc._dispatch(session, ws, COMPOSITE, {}, 2.0, list(emit_paths), tags=["t"], description="probe", **kw)


# -- the rule -------------------------------------------------------------------------------------------------------


def test_the_ready_version_that_records_the_commit_is_chosen_the_default_first():
    """Falsified if a version recording another commit is chosen, if one that is not ready is, or if a newer version at
    the same commit is preferred to the default (an administrator's re-resolve at the pin must not move everyone)."""
    a, b, c = "a" * 40, "b" * 40, "c" * 40
    listing = _listing(_version(5, b, "failed"), _version(4, a), _version(3, a), _version(2, c), default=3)
    assert cb.source_version(listing, ENTRY, a).number == 3  # the default, though 4 is newer
    listing = _listing(_version(5, b, "failed"), _version(4, a), _version(3, a), _version(2, c), default=2)
    assert cb.source_version(listing, ENTRY, a).number == 4  # the newest ready, the default records another commit
    assert cb.source_version(listing, ENTRY, b) is None  # only a failed one records it
    assert cb.source_version(listing, ENTRY, "d" * 40) is None
    assert cb.source_version(listing, "another-entry", a) is None


# -- a checkout at a built commit -----------------------------------------------------------------------------------


def test_a_checkout_at_a_built_commit_names_the_mash_up_and_that_version(ws, compose):
    """Falsified if the run names no environment (compose-api then runs the mash-up's default, another commit's code)
    or a version other than the one recording HEAD."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    env = _env(ws)
    assert (env["name"], env["version"], env["image"]) == (MASH, 3, None)
    assert env["module_roots"] == ["pbg_ws_increase_demo"]
    sim, _ = _dispatch(ws)
    assert sim == 4706 and _submitted(compose) == (MASH, "3")


def test_the_readiness_check_and_a_launch_pinned_from_it_send_that_version(ws, compose):
    """Falsified if the card's readiness check does not report the version, or if a run launched from it (which pins
    only the number and the commit) is sent without the mash-up's name, or to another version."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    pf = rc.dispatch_preflight(ws)
    assert (pf["ok"], pf["environment"], pf["environment_version"]) == (True, MASH, 3)
    _dispatch(ws, pinned={"commit": _head(ws), "environment_version": pf["environment_version"]})
    assert _submitted(compose) == (MASH, "3")


def test_a_launch_whose_version_no_longer_runs_the_checkout_is_refused(ws, compose):
    """Falsified if a run launched with a version is sent to another one (or to the default) after that version
    stopped being ready."""
    compose.versions = [_version(3, _head(ws), "retired"), *compose.versions]
    with pytest.raises(rc.ComposeDispatchError) as e:
        _dispatch(ws, pinned={"commit": _head(ws), "environment_version": 3})
    assert (e.value.status, e.value.body["reason"]) == (409, "version-changed")
    assert not compose.asked("/simulation/run")


def test_a_launch_sends_its_version_while_it_still_runs_the_checkout_whatever_the_rule_now_picks(ws, compose):
    """Falsified if a launch pinned to a version that still runs HEAD is refused or moved because the rule would now
    pick another one (the default moved to another version of the same commit)."""
    compose.versions = [_version(4, _head(ws)), _version(3, _head(ws)), *compose.versions]
    compose.default = 3
    _dispatch(ws, pinned={"commit": _head(ws), "environment_version": 4})
    assert _submitted(compose) == (MASH, "4")


def test_a_launch_whose_version_cannot_be_read_is_a_backend_error_not_a_moved_checkout(ws, compose):
    """Falsified if compose-api failing to answer for the pinned version is reported as the checkout having moved."""
    from compose_api_client.ext import CliError

    compose.versions = [_version(3, _head(ws)), *compose.versions]
    compose.broken.add(3)
    with pytest.raises(CliError):
        _dispatch(ws, pinned={"commit": _head(ws), "environment_version": 3})
    assert not compose.asked("/simulation/run")


def _module(ws) -> str:
    """The module the workspace's composite takes its own classes from (a dotted sub-package, as v2ecoli's roots are)."""
    paths = {rc._split_address(c["address"])[1].lstrip("!") for c in _classes_manifest(ws)["components"]}
    [module] = {p.rsplit(".", 1)[0] for p in paths}
    assert "." in module
    return module


def test_an_entry_whose_roots_are_sub_packages_runs_its_classes_in_the_named_version(ws, compose):
    """Falsified if a class under a dotted module root (v2ecoli's are ``v2ecoli.bridge`` and the like) is refused as
    "not in this environment" when the run names the version: compose-api's rule is a root or anything under it."""
    for e in compose.entries:
        if e["id"] == ENTRY:
            e["module_roots"] = [_module(ws)]
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    _dispatch(ws)
    assert _submitted(compose) == (MASH, "3")


def test_a_document_the_version_cannot_run_is_sent_as_before(ws, compose):
    """Falsified if a composite with classes outside the entry's roots (another entry's) is refused, or sent to the
    version, rather than sent naming no environment, as before (compose-api then infers one that covers them)."""
    for e in compose.entries:
        if e["id"] == ENTRY:
            e["module_roots"] = [_module(ws) + "_elsewhere"]
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    sim, env = _dispatch(ws)
    assert sim == 4706 and _submitted(compose) == (None, None)


PARQUET_SINK = "local:viva_emitters.parquet_emitter.ParquetEmitter"


def _export_changed(monkeypatch, edit) -> None:
    """The real export of the fixture composite, its document then changed by ``edit(state)``: the export, the
    pruning and the check under test all run on a real document."""
    from vivarium_workbench.lib import pbg_export

    real = pbg_export.export_composite_pbg

    def exported(ws_root, composite_id, out, **kw):
        path = real(ws_root, composite_id, out, **kw)
        doc = json.loads(path.read_text())
        edit(rc._state(doc))
        path.write_text(json.dumps(doc))
        return path

    monkeypatch.setattr(pbg_export, "export_composite_pbg", exported)


def _sink_to_parquet(wires: "dict | None" = None):
    """The composite's own emitter is viva-emitters' ParquetEmitter on a directory of the author's machine (as
    v2ecoli's ecoli_baseline documents and vivarium-tyssue's composites declare theirs), wired to ``wires`` when given."""
    def edit(state: dict) -> None:
        state["emitter"]["address"] = PARQUET_SINK
        state["emitter"]["config"] = {**state["emitter"].get("config", {}), "out_dir": "/Users/someone/ws/.pbg/x"}
        if wires is not None:
            state["emitter"]["inputs"] = wires

    return edit


def _sent_document(compose) -> dict:
    """The document the run's upload carried."""
    [run] = compose.asked("/simulation/run")
    message = BytesParser(policy=HTTP).parsebytes(
        f"Content-Type: {run.headers['content-type']}\r\n\r\n".encode() + run.content)
    [part] = [p for p in message.iter_parts() if p.get_param("name", header="content-disposition") == "uploaded_file"]
    return json.loads(part.get_payload(decode=True))


def test_a_run_with_declared_observables_goes_to_the_version_without_the_composites_own_sink(ws, compose, monkeypatch):
    """Falsified if the study's RAM emitter being the record does not take the composite's ParquetEmitter out of what
    is checked against the version: its class (viva_emitters, in none of the entry's roots) then sent the run back to
    naming no environment, with the sink on the author's own directory still in the document."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    _export_changed(monkeypatch, _sink_to_parquet())
    _dispatch(ws, emit_paths=["stores/level"])
    assert _submitted(compose) == (MASH, "3")
    assert rc.top_level_emitters(_sent_document(compose)) == [rc.STUDY_EMITTER]


@pytest.mark.parametrize("wires, paths", [
    (None, {"stores": {"level": ["stores", "level"]}, "global_time": ["global_time"]}),
    ({"global_time": ["global_time"]}, {"global_time": ["global_time"]}),  # v2ecoli's batch document: the clock only
])
def test_a_run_with_no_observables_goes_to_the_version_recording_what_its_own_sink_read(
        ws, compose, monkeypatch, wires, paths):
    """Falsified if a study that declares nothing, whose composite's only emitter is a ParquetEmitter, is still sent
    with that sink (compose-api refuses its class, which no registry entry provides, so no such run could start), or
    is sent without any record: the study's emitter reads what the sink was wired to read."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    _export_changed(monkeypatch, _sink_to_parquet(wires))
    _dispatch(ws)
    assert _submitted(compose) == (MASH, "3")
    sent = _sent_document(compose)
    assert rc.top_level_emitters(sent) == [rc.STUDY_EMITTER]
    assert rc._state(sent)[rc.STUDY_EMITTER]["inputs"] == paths


def test_a_composite_whose_emitter_is_the_engines_keeps_it_and_gets_no_second_record(ws, compose):
    """Falsified if a composite that records through process_bigraph's own emitter (which every core resolves) is
    given a study emitter beside it, or loses it: nothing about such a run changes."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    _dispatch(ws)
    assert _submitted(compose) == (MASH, "3")
    assert rc.top_level_emitters(_sent_document(compose)) == ["emitter"]


def test_the_class_rule_takes_a_root_and_what_is_under_it_and_nothing_beside_it():
    """Falsified if a dotted root admits a sibling module, or refuses its own sub-module."""
    doc = {"state": {"a": {"_type": "process", "address": "local:v2ecoli.bridge.EcoliWCM", "config": {}},
                     "b": {"_type": "process", "address": "local:v2ecoli.processes.Other", "config": {}},
                     "c": {"_type": "process", "address": "local:v2ecoli.bridgex.Beside", "config": {}}}}
    problems = rc.manifest_violations(doc, ["local:v2ecoli.bridge.EcoliWCM"], ["v2ecoli.bridge"])
    assert sorted(problems) == [f"local:v2ecoli.{m}: module 'v2ecoli' is not in this environment (it provides "
                                "v2ecoli.bridge)" for m in ("bridgex.Beside", "processes.Other")]


def test_two_checkouts_at_two_built_commits_each_run_their_own_version(ws, compose, tmp_path):
    """Falsified if two people's checkouts, each at its own built commit, are not each sent to the version built from
    it (several people at once, each on their own commit, with the default left alone)."""
    first = _head(ws)
    other = tmp_path / "other-ws"
    shutil.copytree(ws, other)
    (other / "mine.txt").write_text("another person's change\n")
    _git(other, "add", "-A")
    _git(other, "commit", "-q", "-m", "theirs")
    compose.versions = [_version(4, _head(other)), _version(3, first), *compose.versions]
    assert (_env(ws)["name"], _env(ws)["version"]) == (MASH, 3)
    assert (_env(other)["name"], _env(other)["version"]) == (MASH, 4)


# -- everything else goes as before ---------------------------------------------------------------------------------


AS_BEFORE = {"name": None, "simulator": None, "image": None, "stale": False, "version": None}


def _as_before(env: dict) -> None:
    assert {k: env[k] for k in AS_BEFORE} == AS_BEFORE, env
    assert env["entry"].id == ENTRY


def test_a_checkout_no_version_records_runs_as_before(ws, compose):
    """Falsified if a commit no version records is refused, or named, rather than sent as before (no environment
    named: compose-api runs the mash-up's default)."""
    _as_before(_env(ws))
    sim, env = _dispatch(ws)
    assert sim == 4706 and _submitted(compose) == (None, None)


def test_a_checkout_at_the_registrys_pin_runs_as_before_and_lists_nothing(ws, compose):
    """Falsified if a checkout at the commit the registry pins (which the default runs) is named, or makes the extra
    calls: nothing changes for it."""
    compose.pin(_head(ws))
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    _as_before(_env(ws))
    assert not compose.asked(f"/registry/environments/{MASH}/versions")


@pytest.mark.parametrize("state", ["resolving", "building", "failed", "retired"])
def test_a_version_of_head_that_is_not_ready_runs_as_before(ws, compose, state):
    """Falsified if a version recording HEAD that is not ready is named."""
    compose.versions = [_version(3, _head(ws), state), *compose.versions]
    _as_before(_env(ws))


def test_a_version_of_head_not_yet_read_back_runs_as_before(ws, compose):
    """Falsified if a version whose classes compose-api has not read back is named (its class check cannot run)."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    compose.not_read_back.add(3)
    _as_before(_env(ws))


def test_a_listing_that_cannot_be_read_runs_as_before(ws, compose, monkeypatch):
    """Falsified if a failure to list the mash-up's versions refuses a run that ran before this lookup existed."""
    def broken(self, environment):
        raise RuntimeError("compose-api answered 500")

    from compose_api_client.ext import ComposeSession

    monkeypatch.setattr(ComposeSession, "environment_versions", broken)
    _as_before(_env(ws))


def test_without_a_version_lookup_nothing_is_listed(ws, compose):
    """Falsified if ``version=False`` (the launch's pinned path when it pinned none) lists the mash-up's versions."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    _as_before(_env(ws, version=False))
    assert not compose.asked(f"/registry/environments/{MASH}/versions")


def test_an_entry_with_no_mash_up_of_its_own_runs_as_before(ws, monkeypatch):
    """Falsified if an entry with neither a prebuilt environment nor a mash-up of its own is changed."""
    fake = FakeCompose(ws, own_mash_up=False)
    monkeypatch.setattr(rc, "_session", lambda timeout=rc.SESSION_TIMEOUT: fake.session())
    _as_before(_env(ws))
    assert not fake.asked(f"/registry/environments/{MASH}/versions")


def test_a_launch_pinned_to_a_version_of_another_commit_is_refused(ws, compose):
    """Falsified if a launch's pinned version is sent although it records another commit than the checkout's."""
    compose.versions = [_version(3, "f" * 40), *compose.versions]
    with pytest.raises(rc.ComposeDispatchError) as e:
        _dispatch(ws, pinned={"commit": _head(ws), "environment_version": 3})
    assert (e.value.status, e.value.body["reason"]) == (409, "version-changed")
    assert not compose.asked("/simulation/run")


def test_a_launch_whose_version_the_caller_may_no_longer_read_is_refused_as_changed(ws, compose):
    """Falsified if a pinned version compose-api answers 404 for (the caller may not use it) is reported as a backend
    failure, or sent."""
    compose.versions = [_version(3, _head(ws)), *compose.versions]
    compose.forbidden.add(3)
    with pytest.raises(rc.ComposeDispatchError) as e:
        _dispatch(ws, pinned={"commit": _head(ws), "environment_version": 3})
    assert (e.value.status, e.value.body["reason"]) == (409, "version-changed")


def test_a_launch_with_a_version_but_no_mash_up_of_its_own_any_more_is_refused(ws, compose):
    """Falsified if a version number is sent with no environment named (compose-api would read it as another
    environment's), after the checkout reached the registry's pin since the launch."""
    compose.pin(_head(ws))
    with pytest.raises(rc.ComposeDispatchError) as e:
        _dispatch(ws, pinned={"commit": _head(ws), "environment_version": 3})
    assert (e.value.status, e.value.body["reason"]) == (409, "version-changed")
    assert not compose.asked("/simulation/run")


# -- Commit and build's source route changes nothing about how such a workspace runs ----------------------------------
#
# ``tests/test_compose_build_source.py`` adds Commit and build for an entry with no image of its own. It is additive: a
# run, and the readiness check that precedes it, ask compose-api the same things and get the same answers as in the
# release before it. ``own_mash_up_run_as_released.json`` holds what that release sent and answered in each situation
# below; it was written by running this module's tests at that release's commit (tests/_fixtures/compose_build/
# README.md says how), so the expected values are not this code's own.


GOLDEN = FIX / "own_mash_up_run_as_released.json"
GOLDEN_WRITE = "OWN_MASH_UP_GOLDEN_WRITE"


def _fake(ws, monkeypatch, **kw) -> FakeCompose:
    fake = FakeCompose(ws, **kw)
    monkeypatch.setattr(rc, "_session", lambda timeout=rc.SESSION_TIMEOUT: fake.session())
    return fake


def _built(state: str = "ready", *, read_back: bool = True):
    def scenario(ws, monkeypatch) -> FakeCompose:
        fake = _fake(ws, monkeypatch)
        fake.versions = [_version(3, _head(ws), state), *fake.versions]
        if not read_back:
            fake.not_read_back.add(3)
        return fake
    return scenario


def _at_the_pin(ws, monkeypatch) -> FakeCompose:
    fake = _fake(ws, monkeypatch)
    fake.pin(_head(ws))
    fake.versions = [_version(3, _head(ws)), *fake.versions]
    return fake


def _listing_unreadable(ws, monkeypatch) -> FakeCompose:
    from compose_api_client.ext import ComposeSession

    def broken(self, environment):
        raise RuntimeError("compose-api answered 500")

    monkeypatch.setattr(ComposeSession, "environment_versions", broken)
    return _fake(ws, monkeypatch)


SCENARIOS = {
    "no version records HEAD": lambda ws, monkeypatch: _fake(ws, monkeypatch),
    "a ready version records HEAD": _built(),
    "a version of HEAD is resolving": _built("resolving"),
    "a version of HEAD is building": _built("building"),
    "a version of HEAD failed": _built("failed"),
    "a version of HEAD is ready but not read back": _built(read_back=False),
    "HEAD is the registry's pin": _at_the_pin,
    "the version listing cannot be read": _listing_unreadable,
    "the entry has no mash-up of its own": lambda ws, monkeypatch: _fake(ws, monkeypatch, own_mash_up=False),
}


def _study(ws: Path) -> None:
    study = ws / "studies" / "demo"
    study.mkdir(parents=True)
    (study / "study.yaml").write_text(yaml.safe_dump({
        "name": "demo", "schema_version": 3,
        "baseline": [{"name": "core", "composite": COMPOSITE, "params": {}}],
        "readouts": [{"name": "level", "store_path": "stores/level"}]}))


def _asked(fake: FakeCompose) -> list:
    """Every request compose-api got since the last call, in order: method, path, query, and the body's digest."""
    asked = [[c.method, c.url.path, sorted(map(list, c.url.params.multi_items())), hashlib.sha256(c.content).hexdigest()]
             for c in fake.calls]
    fake.calls.clear()
    return asked


def _transcript(ws: Path, fake: FakeCompose) -> dict:
    """A study run, then the readiness check, of ``ws``: what each asked of compose-api and what each answered, as plain
    data. The readiness check's ``build`` (and, for an environment it names none of, ``head``) is what the Commit and
    build card adds, so it is left out on both sides; nothing else of the answer may differ."""
    _study(ws)
    fake.calls.clear()
    body, status = rc.submit(ws, {"study": "demo"})
    run = {"requests": _asked(fake), "status": status, "answer": body}
    answer = rc.dispatch_preflight(ws)
    answer.pop("build", None)
    if answer.get("reason") == "inferred":
        answer.pop("head", None)
    text = json.dumps({"run": run, "readiness": {"requests": _asked(fake), "answer": answer}}, default=str,
                      sort_keys=True)
    head = _head(ws)  # a checkout's own commit and path differ with every test directory, a run's dispatch tag every run
    text = text.replace(head, "<HEAD>").replace(head[:7], "<head7>").replace(str(ws), "<workspace>")
    sent = json.loads(re.sub(r"workbench:dispatch:[0-9a-f]{32}", "workbench:dispatch:<id>", text))
    # The one request difference since the release that was recorded: every run now carries a ``workspace-commit:<HEAD>``
    # tag (its landing record says which commit's studies it used; tests/test_compose_build_content_only.py proves it).
    # It is checked there, and set apart here so this proof stays about the source route being additive.
    for request in sent["run"]["requests"]:
        request[2] = [q for q in request[2] if not (q[0] == "tags" and q[1].startswith(rc.WORKSPACE_COMMIT_TAG))]
    return sent


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_run_and_the_readiness_check_ask_and_answer_what_they_did_before_the_source_route(ws, monkeypatch, scenario):
    """Falsified if, for a workspace whose entry has a mash-up of its own, a run or the readiness check sends compose-api
    any other request (path, query or body), or answers differently, than the release before Commit and build's source
    route did in this situation (``own_mash_up_run_as_released.json``, recorded at that release): the source route
    would then not be additive."""
    got = _transcript(ws, SCENARIOS[scenario](ws, monkeypatch))
    if os.environ.get(GOLDEN_WRITE):  # recording the release: run this module there, see the fixtures' README
        recorded = json.loads(GOLDEN.read_text()) if GOLDEN.exists() else {}
        GOLDEN.write_text(json.dumps({**recorded, scenario: got}, indent=1, sort_keys=True) + "\n")
        return
    assert got == json.loads(GOLDEN.read_text())[scenario]


@pytest.mark.parametrize("state", [None, "resolving", "building", "failed"])
def test_a_run_before_the_build_is_ready_still_goes_and_says_it_does_not_run_this_checkout(ws, monkeypatch, state):
    """Falsified if a run of a checkout no ready version records is refused or held back until Commit and build has made
    one, or is sent naming a version that is not ready, or goes without the warning that it runs the environment
    compose-api has for the registry's pinned commit and not this checkout (as released)."""
    fake = _fake(ws, monkeypatch)
    if state:
        fake.versions = [_version(3, _head(ws), state), *fake.versions]
    _study(ws)
    body, status = rc.submit(ws, {"study": "demo"})
    pin = next(e["commit"] for e in fake.entries if e["id"] == ENTRY)
    assert (status, body["phase"], body["environment"], body["environment_version"]) == (202, "running", None, None)
    assert body["warning"] == (f"this checkout's HEAD is not commit {pin} that compose-api's registry pins for {ENTRY}: "
                               "the run uses the environment compose-api has for that commit, not this checkout")
    assert _submitted(fake) == (None, None)
