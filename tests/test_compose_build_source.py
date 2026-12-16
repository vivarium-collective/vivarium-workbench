""""Commit and build" for an entry compose-api builds from source (lib/compose_build.py, lib/remote_run_compose.py;
docs/backend-compose-api.md, "Building a commit").

Evidence, kept apart:

* **git**: real repositories under the test's tmp dir, a bare ``origin`` that the workspace's GitHub URL pushes to
  (``pushInsteadOf``), and real ``git-lfs`` where a test is about what committing a file stores. Nothing about git is
  faked.
* **compose-api's answers**: ``FakeCompose``, a stand-in at the HTTP edge only (``httpx.MockTransport``): the real
  ``compose_api_client`` session and all of the workbench's code run against it. The registry (``/registry/entries``,
  ``/registry/environments``), the versions of a mash-up, a version's detail with its read-back, and its compliance
  report are the RECORDED production answers (``tests/_fixtures/compose_build/production_*.json``, anonymous GETs of
  compose-api 0.7.124 ``vivarium-tyssue``'s single-entry mash-up; ``created_by`` redacted), and only the fields a test
  is about are set on copies of them (an entry's ``bundles``, a version's ``number``, ``state``, its entry's commit,
  ``restricted_to``, ``created_at``, ``failure``).
* **What is NOT recorded**: compose-api 0.7.124 has neither ``POST /registry/mash-ups/versions`` for builders nor
  ``POST /registry/mash-ups/versions/check`` (both unreleased). The requests the workbench sends and the answers are
  checked against the installed client's OWN OpenAPI document (``NewMashUpVersion``, ``EnvironmentVersion``,
  ``MashUpVersionCheck``, ``CurrentPrincipalResponse``), and the refusals' status codes and ``detail`` strings are the
  routes' (compose_api/api/routers/registry.py, environments/lifecycle.py, compose_api/authorization.py). The check
  answers as the request does by default, as compose-api's own tests prove of the two routes
  (tests/api/test_mash_up_version_check.py). Whether a real compose-api locks, builds and runs a student's commit is
  proven by the live probe only.

The tests need a ``compose-api-client`` with ``ComposeSession.create_mash_up_version`` and
``ComposeSession.check_mash_up_version`` (the release that adds builder versions). Without it they are skipped, and
``test_the_client_carries_what_the_source_route_reads`` fails and says to raise the pin.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import jsonschema
import pytest

from vivarium_workbench.lib import compose_build as cb
from vivarium_workbench.lib import github_auth
from vivarium_workbench.lib import remote_run_compose as rc

HERE = Path(__file__).parent
FIX = HERE / "_fixtures" / "compose_build"
FIXTURE_WS = HERE / "_fixtures" / "ws_increase_demo"
COMPOSITE = "pbg_ws_increase_demo.composites.increase-demo"
BASE = "https://compose.test"
ENTRY = "vivarium-tyssue"  # the recorded single-entry mash-up, standing in for v2ecoli's
MASH = "mash-66ce760a00"
REMOTE = "https://github.com/vivarium-collective/vivarium-tyssue.git"
REPO = "vivarium-collective/vivarium-tyssue"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false",
       "-c", "core.hooksPath=/dev/null"]


def _client_ready() -> bool:
    try:
        from compose_api_client.ext import ComposeSession
    except ImportError:
        return False
    return all(hasattr(ComposeSession, m) for m in ("create_mash_up_version", "check_mash_up_version"))


def test_the_client_carries_what_the_source_route_reads():
    """Falsified (fails) when the locked ``compose-api-client`` lacks ``create_mash_up_version`` or
    ``check_mash_up_version``: the source route then cannot ask for a version, or cannot ask before the push whether
    compose-api would build it. The fix is raising the ``compose-api-client`` floor in pyproject.toml (and uv.lock) to
    the release that has both."""
    assert _client_ready(), "raise compose-api-client to the compose-api release with builder versions"


needs_client = pytest.mark.skipif(not _client_ready(), reason="the installed compose-api-client has no source route")


def _fix(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def _contract():
    import compose_api_client

    return json.loads((Path(compose_api_client.__file__).parent / "openapi.json").read_text(encoding="utf-8"))


def _valid(schema: str, instance: object) -> None:
    """``instance`` satisfies the installed client's own OpenAPI schema ``schema`` (nothing restated by hand)."""
    spec = _contract()
    jsonschema.Draft202012Validator({"$ref": f"#/components/schemas/{schema}",
                                     "components": spec["components"]}).validate(instance)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """No developer login, token or cached image decides anything here."""
    home = tmp_path / "home"
    home.mkdir()
    for k in ("GH_TOKEN", "GITHUB_TOKEN", "VIVARIUM_WORKBENCH_GH_TOKEN", "VIVARIUM_DASHBOARD_GH_TOKEN",
              rc.TOKEN_ENV_VAR, "XDG_CONFIG_HOME", "XDG_STATE_HOME", "VIVARIUM_WORKBENCH_BACKEND_ENVIRONMENT",
              *[k for k in os.environ if k.startswith("COMPOSE_API_CLI_")]):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GH_CONFIG_DIR", str(home / "gh"))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")
    monkeypatch.setenv("VIVARIUM_WORKBENCH_BACKEND_BASE_URL", BASE)
    github_auth._set_cached_session(None)
    yield
    github_auth._set_cached_session(None)


# -- git ------------------------------------------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    return subprocess.run([*GIT, "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def _head(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def ws(tmp_path) -> Path:
    """A workspace on a workstream branch whose origin is the entry's GitHub repository, and whose pushes land in a
    local bare repository (``pushInsteadOf``: ``git remote get-url origin`` still says GitHub, as it does for a
    student)."""
    dest = tmp_path / "ws"
    shutil.copytree(FIXTURE_WS, dest)
    (dest / ".gitignore").write_text("__pycache__/\n*.pyc\n")  # as any workspace has: importing its package is no change
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(dest)], check=True)
    for k, v in (("user.name", "t"), ("user.email", "t@example.org"), ("commit.gpgsign", "false"),
                 ("core.hooksPath", "/dev/null"), (f"url.{bare}.pushInsteadOf", REMOTE)):
        _git(dest, "config", k, v)
    _git(dest, "remote", "add", "origin", REMOTE)
    _git(dest, "add", "-A")
    _git(dest, "commit", "-q", "-m", "base")
    _git(dest, "push", "-q", "origin", "HEAD:main")
    _git(dest, "checkout", "-q", "-b", "feature")
    _git(dest, "push", "-q", "-u", "origin", "feature")
    return dest


def _edit(ws: Path, text: str = "a change\n") -> None:
    (ws / "notes.txt").write_text(text)


# -- compose-api at the HTTP edge -----------------------------------------------------------------------------------


def _recorded_versions() -> dict:
    return _fix("production_versions_mash_66ce760a00.json")


def _make_version(number: int, commit: str, state: str = "ready", *, restricted: bool = True, age: float = 60.0,
                  failure: str | None = None, locked: bool = True, builder: bool = False) -> dict:
    """A copy of the recorded version 2 of the mash-up with only what a test is about set (``builder``: the spec's
    ``builder`` record compose-api keeps for a builder version)."""
    v = copy.deepcopy(_recorded_versions()["versions"][0])
    v.update(number=number, database_id=1000 + number, state=state, failure=failure,
             lock_sha256=v["lock_sha256"] if locked else None,
             restricted_to="google-oauth2|student" if restricted else None,
             created_at=(datetime.now(timezone.utc) - timedelta(seconds=age)).replace(tzinfo=None).isoformat())
    v["spec"]["entries"][0]["install"]["commit"] = commit
    if builder:
        v["spec"]["builder"] = {"run_id": 4242}
    return v


def _classes_manifest(ws: Path) -> dict:
    """The recorded read-back, its components replaced by the workspace's own classes (what compose-api's describe
    script would list for an image that has them): the shape is the recorded one."""
    from vivarium_workbench.lib.pbg_export import export_composite_pbg

    exported = json.loads(export_composite_pbg(ws, COMPOSITE, ws / ".pbg" / "probe.pbg").read_text())
    interfaces = copy.deepcopy(_fix("production_version_mash_66ce760a00_2.json")["interfaces"])
    template = interfaces["components"][0]
    interfaces["components"] = [{**template, "address": a} for a in sorted(set(rc._addresses(exported)))
                                if not a.startswith("local:!process_bigraph.")]
    return interfaces


#: What ``GET /auth/me`` lists for a builder (compose_api/authorization.py ``CAPABILITIES``).
BUILDER = ["environments:build-own"]


class FakeCompose:
    """compose-api, answering at the HTTP edge: the recorded registry and versions (:func:`_recorded_versions`) with a
    test's own versions in the mash-up, ``POST /registry/mash-ups/versions`` as the route answers it, its ``/check``
    answering the same (``check_answer`` sets it apart), and ``GET /auth/me`` with ``capabilities``. Every request is
    kept in ``calls``."""

    def __init__(self, ws: Path | None = None, *, bundles: list[str] | None = None) -> None:
        self.calls: list[httpx.Request] = []
        entries = _fix("production_entries_0.7.124.json")
        for e in entries:
            if e["id"] == ENTRY:
                e["bundles"] = list(bundles or [])
                e["module_roots"] = ["pbg_ws_increase_demo"]  # as the existing run tests do, so the roots check passes
        self.entries = entries
        self.environments = _fix("production_environments_0.7.124.json")
        self.versions: list[dict] = []
        self.default: int | None = None
        self.not_read_back: set[int] = set()
        self.compliance = _fix("production_compliance_mash_66ce760a00_2.json")
        self.interfaces = _classes_manifest(ws) if ws is not None else _fix(
            "production_version_mash_66ce760a00_2.json")["interfaces"]
        self.create_answer: tuple[int, object] | None = None  # an override of the route's answer
        self.check_answer: tuple[int, object] | None = None  # the check's, when it is not the route's
        self.versions_answer: tuple[int, object] | None = None
        self.capabilities: list[str] = list(BUILDER)

    # -- the service ------------------------------------------------------------------------------------------------

    def _detail(self, number: int) -> httpx.Response:
        found = next((v for v in self.versions if v["number"] == number), None)
        if found is None:
            return httpx.Response(404, json={"detail": f"no version {MASH}@{number}"})
        detail = {**copy.deepcopy(_fix("production_version_mash_66ce760a00_2.json")), **copy.deepcopy(found)}
        if number in self.not_read_back:
            detail.pop("interfaces", None)
            detail.pop("findings", None)
        else:
            detail["interfaces"] = self.interfaces
        return httpx.Response(200, json=detail)

    def _create(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        _valid("NewMashUpVersion", body)
        if "authorization" not in request.headers:
            return httpx.Response(401, json={"detail": "sign in as an environment builder"})
        if self.create_answer is not None:
            status, answer = self.create_answer
            return httpx.Response(status, json=answer, headers={"retry-after": "30"} if status == 429 else {})
        commit = body["entries"][ENTRY]["commit"]
        made = _make_version(max([v["number"] for v in self.versions], default=2) + 1, commit, "resolving",
                             age=0.0, locked=False, builder=True)
        made["note"] = body.get("note")
        _valid("EnvironmentVersion", made)
        self.versions.insert(0, made)
        return httpx.Response(201, json=made)

    def _check(self, request: httpx.Request) -> httpx.Response:
        _valid("NewMashUpVersion", json.loads(request.content))
        if "authorization" not in request.headers:  # both routes: anyone not signed in (authorization.py)
            return httpx.Response(401, json={"detail": "sign in as an environment builder"})
        answer = self.check_answer or self.create_answer
        if answer is not None and answer[0] != 201:
            status, body = answer
            return httpx.Response(status, json=body, headers={"retry-after": "30"} if status == 429 else {})
        made = {"environment": MASH, "built_on": "github"}
        _valid("MashUpVersionCheck", made)
        return httpx.Response(200, json=made)

    def _me(self) -> httpx.Response:
        me = {"issuer": "https://compose-test.example.auth0.com/", "subject": "google-oauth2|student",
              "audience": ["compose-api"], "roles": [], "scopes": [], "permissions": [],
              "capabilities": self.capabilities}
        _valid("CurrentPrincipalResponse", me)
        return httpx.Response(200, json=me)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        method, path = request.method, request.url.path
        versions = f"/registry/environments/{MASH}/versions"
        if (method, path) == ("GET", "/registry/environments"):
            return httpx.Response(200, json=self.environments)
        if (method, path) == ("GET", "/registry/entries"):
            return httpx.Response(200, json=self.entries)
        if (method, path) == ("GET", versions):
            if self.versions_answer is not None:
                return httpx.Response(self.versions_answer[0], json=self.versions_answer[1])
            return httpx.Response(200, json={"environment": MASH, "kind": "mash-up", "default": self.default,
                                             "default_source": "api", "versions": self.versions})
        if method == "GET" and path.startswith(versions + "/") and path.endswith("/compliance"):
            number = int(path.split("/")[-2])
            cases = copy.deepcopy(self.compliance)
            cases["number"] = number
            return httpx.Response(200, json=cases)
        if method == "GET" and path.startswith(versions + "/"):
            return self._detail(int(path.rsplit("/", 1)[1]))
        if (method, path) == ("POST", "/registry/mash-ups/versions"):
            return self._create(request)
        if (method, path) == ("POST", "/registry/mash-ups/versions/check"):
            return self._check(request)
        if (method, path) == ("GET", "/auth/me"):
            return self._me()
        if (method, path) == ("POST", "/simulation/run"):
            return httpx.Response(200, json={"simulation_database_id": 4706, "simulator_database_id": 282})
        return httpx.Response(404, json={"detail": f"the fake compose-api has no {method} {path}"})

    # -- what a test reads ------------------------------------------------------------------------------------------

    def session(self, *, signed_in: bool = True):
        from compose_api_client.ext import ComposeSession, StaticToken

        return ComposeSession(BASE, tokens=StaticToken("student-token") if signed_in else None, timeout=10,
                              transport=httpx.MockTransport(self.handle))

    def posted(self, path: str) -> list[httpx.Request]:
        return [c for c in self.calls if c.method == "POST" and c.url.path == path]

    def asked(self, path: str) -> list[httpx.Request]:
        return [c for c in self.calls if c.url.path == path]


@pytest.fixture
def compose(ws, monkeypatch):
    fake = FakeCompose(ws)
    fake.signed_in = True
    monkeypatch.setattr(rc, "_session", lambda timeout=rc.SESSION_TIMEOUT: fake.session(signed_in=fake.signed_in))
    return fake


# -- which environment runs the workspace, and which version ------------------------------------------------------


def _env(compose, ws, **kw):
    with rc._session() as session:
        return rc.resolve_environment(session, ws, **kw)


@needs_client
@pytest.mark.parametrize("bundles, source", [([], True), (["viva-biogears"], False)])
def test_every_entry_with_no_image_of_its_own_takes_the_source_route_and_one_with_an_image_does_not(
        ws, monkeypatch, bundles, source):
    """Falsified if an entry with no prebuilt environment (most of the registry: one general route for all of them, no
    per-entry flag) cannot build its commits, or if an entry that runs in an image of its own is moved onto the source
    route (its commits are built by its image workflow)."""
    fake = FakeCompose(ws, bundles=bundles)
    monkeypatch.setattr(rc, "_session", lambda timeout=rc.SESSION_TIMEOUT: fake.session())
    env = _env(fake, ws, version=False)
    assert bool(env.get("source")) is source
    if not source:
        assert env["name"] == "viva-biogears" and env["image"]


@needs_client
def test_a_workspace_no_registry_entry_has_is_answered_as_it_was_and_is_offered_no_build(ws, compose):
    """Falsified if a workspace whose repository is in no registry entry is offered Commit and build (there is no entry
    to move to its commit), or if its environment or readiness answer carries a key the source route adds."""
    _git(ws, "remote", "set-url", "origin", "https://github.com/someone/elsewhere.git")
    env = _env(compose, ws, version=False)
    assert env["entry"] is None and not {"source", "mash_up"} & env.keys()
    assert cb.availability(ws, env) == {"available": False, "reason": "no-image-environment"}
    pf = rc.dispatch_preflight(ws)
    assert (pf["ok"], pf["reason"]) == (True, "inferred") and not {"build", "head"} & pf.keys()


@needs_client
def test_an_entry_with_no_image_runs_in_no_environment_it_names_and_knows_the_mash_up_its_builds_go_to(ws, compose):
    """Falsified if the run is named for the entry's mash-up before a version of HEAD is ready (it names none, as it did
    before the source route: compose-api chooses), if the mash-up Commit and build makes versions of is not found, or
    if the module roots are another entry's."""
    env = _env(compose, ws, version=False)
    assert (env["name"], env["image"], env["simulator"], env["source"], env["mash_up"]) == (None, None, None, True, MASH)
    assert (env["entry"].id, env["module_roots"]) == (ENTRY, ["pbg_ws_increase_demo"])


@needs_client
def test_a_version_listing_that_cannot_be_read_does_not_refuse_the_readiness_check(ws, compose):
    """Falsified if compose-api failing to list the mash-up's versions makes the readiness check refuse or hides the
    card (the run goes as before, test_compose_own_mash_up.py: a build nobody asked for is no reason to stop it)."""
    compose.versions_answer = (500, {"detail": "database is down"})
    pf = rc.dispatch_preflight(ws)
    assert (pf["ok"], pf["reason"], pf["environment"]) == (True, "inferred", None)
    assert pf["build"]["available"] is True and pf["build"]["route"] == "source"


@needs_client
def test_the_readiness_check_offers_the_build_with_no_workflow_and_no_capability_gate(ws, compose):
    """Falsified if the button is hidden for a workspace with no ``compose-image.yml`` (``build`` absent or unavailable),
    if the readiness check asks compose-api who the caller is and gates on administrator capabilities (a student has
    none), if it refuses a checkout nothing is built for (that run goes, with its warning), or if a built HEAD does not
    say which version runs it."""
    assert not (ws / cb.WORKFLOW_PATH).exists()
    pf = rc.dispatch_preflight(ws)
    assert (pf["ok"], pf["reason"], pf["environment"], pf["head"]) == (True, "inferred", None, _head(ws))
    assert pf["build"] == {"available": True, "reason": None, "route": "source", "dirty": False}
    compose.versions = [_make_version(3, _head(ws))]
    pf = rc.dispatch_preflight(ws)
    assert (pf["ok"], pf["environment"], pf["environment_version"], pf["head"]) == (True, MASH, 3, _head(ws))
    assert pf["build"]["route"] == "source"
    assert compose.asked("/auth/me") == []


@needs_client
def test_a_signed_out_caller_is_told_how_to_sign_in_not_to_ask_anyone(ws, compose):
    """Falsified if a signed-out workbench is given no way to sign in for the build, or is told to ask for access."""
    compose.signed_in = False
    pf = rc.dispatch_preflight(ws)
    assert (pf["ok"], pf["signed_in"]) == (True, False) and "sign in" in pf["message"].lower()
    assert "administrator" not in pf["message"].lower()


@needs_client
def test_an_entry_with_no_mash_up_yet_is_offered_the_build_and_still_runs_as_before(ws, compose):
    """Falsified if an entry whose first version is not made yet (no mash-up of its own: Commit and build makes it) is
    not offered the build, or stops running as it did (compose-api chooses or builds its environment)."""
    compose.environments = [e for e in compose.environments if e["name"] != MASH]
    pf = rc.dispatch_preflight(ws)
    assert (pf["ok"], pf["reason"], pf["environment"]) == (True, "inferred", None)
    assert pf["build"] == {"available": True, "reason": None, "route": "source", "dirty": False}


# -- Commit and build -----------------------------------------------------------------------------------------------


@needs_client
def test_commit_and_build_pushes_the_commit_then_asks_for_a_version_at_that_branch_and_commit(ws, compose):
    """Falsified if compose-api is asked for the version before the commit is on origin, or not first asked (the check)
    whether it would build that same commit, for another branch or commit than the one just pushed, in a request the
    contract does not accept, or if a workspace with no ``compose-image.yml`` and no GitHub sign-in cannot build
    (neither is needed on this route)."""
    _edit(ws)
    assert not (ws / cb.WORKFLOW_PATH).exists() and github_auth.current_session() is None
    body, status = cb.start(ws, {"message": "my change", "paths": ["notes.txt"]})
    assert status == 202, body
    head = _head(ws)
    assert (body["commit"], body["branch"], body["committed"]) == (head, "feature", ["notes.txt"])
    assert _git(ws, "log", "-1", "--format=%s").strip() == "my change"
    assert _git(ws, "rev-parse", "origin/feature").strip() == head and cb.is_pushed(ws, "feature", head)
    (check,) = compose.posted("/registry/mash-ups/versions/check")
    (post,) = compose.posted("/registry/mash-ups/versions")
    asked = {"entries": {ENTRY: {"branch": "feature", "commit": head}}, "note": f"vivarium-workbench: {REPO}@{head}"}
    assert json.loads(check.content) == json.loads(post.content) == asked
    assert compose.calls.index(check) < compose.calls.index(post)
    assert (body["environment"], body["number"], body["state"], body["dispatched"]) == (MASH, 3, "resolving", True)
    assert body["pushed"] is True
    assert cb.built_from(compose.versions[0]["note"]) == (REPO, head)
    assert compose.asked("/auth/me") == []


@needs_client
@pytest.mark.parametrize("state, again", [("resolving", False), ("building", False), ("ready", False),
                                          ("failed", True), ("retired", True)])
def test_one_click_builds_once_and_a_failed_or_retired_version_is_asked_for_again(ws, compose, state, again):
    """Falsified if a second click on the same commit asks compose-api for a second build while the first is being made
    or done, or if a failed or retired version of the commit is never asked for again."""
    head = _head(ws)
    compose.versions = [_make_version(3, head, state)]
    body, status = cb.start(ws, {})
    assert status == 202, body
    assert len(compose.posted("/registry/mash-ups/versions")) == (1 if again else 0)
    assert len(compose.posted("/registry/mash-ups/versions/check")) == (1 if again else 0)
    assert body["dispatched"] is again and body["commit"] == head


@needs_client
def test_the_shared_default_that_already_records_head_is_reused_not_built_again(ws, compose):
    """Falsified if a clean HEAD at the shared default's commit asks compose-api for a version of its own: the default
    already records HEAD (a version that is everyone's, not restricted)."""
    compose.versions = [_make_version(2, _head(ws), restricted=False)]
    compose.default = 2
    body, status = cb.start(ws, {})
    assert status == 202 and body["number"] == 2 and body["dispatched"] is False
    assert compose.posted("/registry/mash-ups/versions") == []


#: compose-api's refusals, as both routes give them: (code, answer, the workbench's status and reason, words it shows).
REFUSALS = [
    (409, {"detail": "that commit was built already by another user; commit a change and it builds separately"}, 409,
     "refused", "built already by another user; commit a change and it builds separately"),
    (422, {"detail": f"{ENTRY} is private: building a private entry is not open to builders yet"}, 422, "refused",
     "is private: building a private entry is not open to builders yet"),
    (404, {"detail": "no such branch 'feature'"}, 404, "refused", "no such branch 'feature'"),
    (401, {"detail": "not signed in"}, 401, "unauthenticated", "sign in"),
    (403, {"detail": "this needs the environment administrator role"}, 403, "forbidden",
     "does not build its builders' commits yet"),
    (429, {"detail": "2 of your versions are being made"}, 429, "too-many-building", "HTTP 429"),
]


@needs_client
@pytest.mark.parametrize("code, detail, status, reason, in_words", [r for r in REFUSALS if r[0] != 404])
def test_a_refusal_by_the_check_leaves_the_commit_here_unpushed_and_says_why(ws, compose, code, detail, status,
                                                                             reason, in_words):
    """Falsified if a commit compose-api would refuse is pushed anyway (the person must learn before the push), if the
    refusal loses which commit it is about or that it is made here and not pushed, drops compose-api's own words for
    the statuses where the client keeps them (404, 409, 422), or if the version is asked for after a refusal."""
    _edit(ws)
    before = _git(ws, "rev-parse", "origin/feature").strip()
    compose.check_answer = (code, detail)
    body, answered = cb.start(ws, {"paths": ["notes.txt"]})
    assert (answered, body["reason"]) == (status, reason), body
    head = _head(ws)
    assert head != before and body["commit"] == head and body["branch"] == "feature"
    assert body["pushed"] is False and not cb.is_pushed(ws, "feature", head)
    assert _git(ws, "rev-parse", "origin/feature").strip() == before
    assert in_words in body["error"]
    if code != 401:
        assert f"{head[:7]} is committed here and not pushed" in body["error"]
    assert compose.posted("/registry/mash-ups/versions") == []
    assert bool(compose.asked("/auth/me")) == (code == 403), "who the caller is is asked to word a 403, for no other"


@needs_client
@pytest.mark.parametrize("code, detail, status, reason, in_words", [
    *REFUSALS,
    (503, {"detail": "its private repositories cannot be read now"}, 502, "uncertain", "may exist"),
])
def test_a_refusal_after_the_push_is_shown_in_its_words_with_the_pushed_commit(ws, compose, code, detail, status,
                                                                             reason, in_words):
    """Falsified if a refusal of the request itself (compose-api's state moved between the check and the request)
    loses the pushed commit (the page must still know which commit it is about), is shown as an anonymous 502, or
    drops compose-api's own words for the statuses where the client keeps them (404, 409, 422)."""
    _edit(ws)
    compose.check_answer = (201, None)
    compose.create_answer = (code, detail)
    body, answered = cb.start(ws, {"paths": ["notes.txt"]})
    assert (answered, body["reason"]) == (status, reason), body
    assert body["commit"] == _head(ws) and body["branch"] == "feature"
    assert body["pushed"] is True and cb.is_pushed(ws, "feature", body["commit"])
    assert in_words in body["error"] and "not pushed" not in body["error"]
    assert bool(compose.asked("/auth/me")) == (code == 403), "who the caller is is asked to word a 403, for no other"


@needs_client
@pytest.mark.parametrize("capabilities, says, never", [
    (BUILDER, "does not build its builders' commits yet", "administrator"),
    ([], "not an environment builder there (or the service names no builder role, and only its environment "
         "administrators make versions)", None),
])
def test_a_403_says_which_of_its_two_causes_it_is_from_what_compose_api_says_the_caller_may_do(
        ws, compose, capabilities, says, never):
    """Falsified if a 403 (whose words the client drops) is not told apart by ``GET /auth/me``'s capabilities: a
    builder on a service with no builder repository is not told to get a role they hold, and an account without the
    role is told who grants it (once: the role vets the person, never each commit)."""
    _edit(ws)
    compose.capabilities = capabilities
    # what compose-api answers either way: require_environment_builder's or require_environment_admin's 403
    compose.check_answer = (403, {"detail": "this needs the environment administrator role"})
    body, answered = cb.start(ws, {"paths": ["notes.txt"]})
    assert (answered, body["reason"]) == (403, "forbidden") and says in body["error"]
    if never:
        assert never not in body["error"].lower()
    assert compose.asked("/auth/me")


@needs_client
def test_a_signed_out_workbench_commits_nothing_and_is_told_to_sign_in(ws, compose):
    """Falsified if a click while signed out commits and pushes first and fails after, or fails without saying how to
    sign in."""
    compose.signed_in = False
    _edit(ws)
    before = _head(ws)
    body, status = cb.start(ws, {})
    assert (status, body["reason"]) == (401, "unauthenticated") and "sign in" in body["error"]
    assert _head(ws) == before and compose.posted("/registry/mash-ups/versions") == []


@needs_client
@pytest.mark.parametrize("where", ["main", "detached"])
def test_main_and_a_detached_head_are_refused_before_anything_is_committed_or_asked(ws, compose, where):
    """Falsified if the source route commits to main or to no branch, or asks compose-api, before refusing."""
    _git(ws, "checkout", "-q", "main" if where == "main" else "--detach")
    _edit(ws)
    before = _head(ws)
    body, status = cb.start(ws, {})
    assert status == 409 and body["reason"] == ("protected-branch" if where == "main" else "detached")
    assert _head(ws) == before and compose.posted("/registry/mash-ups/versions") == []


@needs_client
def test_registering_an_image_is_not_a_step_of_the_source_route(ws, compose):
    """Falsified if the image route's registration answers for a source-built entry (it has no image to register)."""
    body, status = cb.register(ws, {"commit": _head(ws)})
    assert (status, body["reason"]) == (409, "source-route")


# -- one answer from compose-api decides the route, and the image route answers as it always did ----------------------


class _Stop(Exception):
    """Raised where the image route goes on to the image registry: by then everything it asks compose-api is asked."""


def _image_route(ws: Path, monkeypatch) -> None:
    """The workspace has the image workflow and a GitHub sign-in whose answers are empty: all the image route needs
    before it asks compose-api (and, past it, the image registry, which a test stops at)."""
    (ws / cb.WORKFLOW_PATH).parent.mkdir(parents=True, exist_ok=True)
    (ws / cb.WORKFLOW_PATH).write_text("name: compose-image\n")
    github_auth._set_cached_session(github_auth.Session(login="t", token="ghp_test", source="device_flow"))
    monkeypatch.setattr(github_auth, "api_request",
                        lambda method, path, *, token, payload=None, timeout=15.0: (200, {"workflow_runs": []}))


@needs_client
@pytest.mark.parametrize("bundles, image_route", [([], False), (["viva-biogears"], True)])
def test_the_status_asks_compose_apis_registry_once_whichever_route_builds_the_entry(ws, monkeypatch, bundles,
                                                                                     image_route):
    """Falsified if reading a workspace's status asks compose-api for the environments and the entries more than once
    (the source route's probe, then the image route's own request for the same two lists): the card asks every 10
    seconds while a build is going, and an entry with an image of its own is the proven flow."""
    fake = FakeCompose(ws, bundles=bundles)
    monkeypatch.setattr(rc, "_session", lambda timeout=rc.SESSION_TIMEOUT: fake.session())
    if image_route:
        _image_route(ws, monkeypatch)

        def stop(*a, **k):
            raise _Stop
        monkeypatch.setattr(cb, "image_for_commit", stop)
        with pytest.raises(_Stop):
            cb.build_status(ws)
    else:
        assert cb.build_status(ws)["route"] == "source"
    assert (len(fake.asked("/registry/environments")), len(fake.asked("/registry/entries"))) == (1, 1)


@needs_client
@pytest.mark.parametrize("workflow, github", [(False, False), (True, False), (True, True)])
def test_when_compose_api_cannot_be_asked_that_is_the_answer_of_start_and_status_on_either_route(
        ws, monkeypatch, workflow, github):
    """Falsified if, with compose-api failing, a workspace is answered with what only one of the two routes lacks: no
    image workflow (an entry built from source has none) or no GitHub sign-in (the source route needs none). The page
    would show a permanent refusal for a problem that is compose-api's and passes by itself (it asks again for a 5xx
    and for a busy credential store, and for nothing else); and nothing is committed on the way."""
    from compose_api_client.ext import ComposeSession

    down = httpx.MockTransport(lambda request: httpx.Response(503, json={"detail": "compose-api is down"}))
    monkeypatch.setattr(rc, "_session",
                        lambda timeout=rc.SESSION_TIMEOUT: ComposeSession(BASE, tokens=None, timeout=10, transport=down))
    _image_route(ws, monkeypatch)
    if not workflow:
        (ws / cb.WORKFLOW_PATH).unlink()
    if not github:
        github_auth._set_cached_session(None)
    _edit(ws)
    before = _head(ws)
    for body, status in (cb.start(ws, {"paths": ["notes.txt"]}), cb.status(ws)):
        assert status == 502 and body["reason"] not in ("no-image-workflow", "github-unauthenticated"), body
    assert _head(ws) == before


@needs_client
@pytest.mark.parametrize("make", [lambda p: p.write_bytes(b"\xff\xfe[submodule]\n"), lambda p: p.mkdir()],
                         ids=["not-utf8", "a-directory"])
def test_a_gitmodules_that_cannot_be_read_does_not_fail_the_readiness_check(ws, compose, make):
    """Falsified if the readiness check, which answered before the card existed, fails (a 500: the card then gets no
    answer at all) because the checkout's ``.gitmodules`` cannot be read: the card's dirty flag is unknown, nothing
    more."""
    make(ws / ".gitmodules")
    pf = rc.dispatch_preflight(ws)
    assert (pf["ok"], pf["reason"]) == (True, "inferred")
    assert pf["build"] == {"available": True, "reason": None, "route": "source", "dirty": None}


@needs_client
def test_a_listing_that_404s_is_compose_apis_refusal_not_a_compose_api_without_the_check(ws, compose):
    """Falsified if compose-api's 404 on the mash-up's versions (the listing, not the check route) is read as "no check
    route": the commit would then be pushed without compose-api having said it would build it."""
    _edit(ws)
    before = _git(ws, "rev-parse", "origin/feature").strip()
    compose.versions_answer = (404, {"detail": f"no environment {MASH}"})
    body, status = cb.start(ws, {"paths": ["notes.txt"]})
    assert (status, body["reason"], body["pushed"]) == (404, "refused", False), body
    assert _git(ws, "rev-parse", "origin/feature").strip() == before
    assert compose.posted("/registry/mash-ups/versions") == []


# -- where the version is, as the page reads it -----------------------------------------------------------------------

#: ``(version, read back, compliance states)`` -> ``(phase, stage states, runnable, retry)``; the stages are
#: pushed, locking, building, compliance, ready.
D, A, F, P = "done", "active", "failed", "pending"


def _status(ws: Path, compose, versions: list[dict], *, read_back: bool = True, cases: list[str] | None = None) -> dict:
    compose.versions = versions
    compose.not_read_back = set() if read_back else {v["number"] for v in versions}
    if cases is not None:
        compose.compliance["entries"][0]["cases"] = [{"case": f"c{i}", "state": s, "simulation_id": i, "failures": []}
                                                     for i, s in enumerate(cases)]
    return cb.build_status(ws)


def _stages(st: dict) -> list[str]:
    return [s["state"] for s in st["stages"]]


@needs_client
def test_with_no_version_of_the_commit_nothing_is_built(ws, compose):
    st = _status(ws, compose, [_make_version(2, "d" * 40, restricted=False)])
    assert (st["phase"], st["runnable"], st["version"], st["route"]) == ("idle", False, None, "source")
    assert [s["key"] for s in st["stages"]] == ["pushed", "locking", "building", "compliance", "ready"]
    assert st["head"] is True and st["pushed"] is True and st["environment"] == MASH
    assert st["check"] == {"would_build": True} and st["message"] == "nothing is built for this commit yet"
    (check,) = compose.posted("/registry/mash-ups/versions/check")
    assert json.loads(check.content) == {"entries": {ENTRY: {"branch": "feature", "commit": _head(ws)}}}


@needs_client
@pytest.mark.parametrize("code, detail, status, reason, in_words", [r for r in REFUSALS if r[0] in (403, 422)])
def test_before_anything_is_committed_the_status_says_compose_api_would_refuse_and_why(ws, compose, code, detail,
                                                                                     status, reason, in_words):
    """Falsified if a person whose Commit and build compose-api would refuse (no builder role, a private entry, too
    many building) learns it only after committing: the idle status carries the check's answer for HEAD, in the same
    words the click would give, and nothing is committed, pushed or made by reading it."""
    compose.check_answer = (code, detail)
    before = _head(ws)
    st = _status(ws, compose, [])
    assert st["phase"] == "idle" and st["check"]["would_build"] is False and st["check"]["reason"] == reason
    assert in_words in st["check"]["error"] and st["message"].startswith("Commit and build would be refused: ")
    assert _head(ws) == before and compose.posted("/registry/mash-ups/versions") == []
    assert bool(compose.asked("/auth/me")) == (code == 403), "who the caller is is asked to word a 403, for no other"


@needs_client
@pytest.mark.parametrize("code, detail", [
    (429, {"detail": "2 of your versions are being made"}),
    (503, {"detail": "its private repositories cannot be read now"}),
    (500, {"detail": "boom"}),
    (404, {"detail": "Not Found"}),
])
def test_an_answer_that_passes_or_a_failed_check_never_greys_the_build_out(ws, compose, code, detail):
    """Falsified if a check that failed (5xx, a compose-api without the route: 404) or an answer that passes by itself
    (429: versions still building) reads as a refusal: the page would grey Commit and build out, and an idle card is
    not asked again, so the button would stay off for a build compose-api would make."""
    compose.check_answer = (code, detail)
    st = _status(ws, compose, [])
    assert (st["phase"], st["check"], st["message"]) == ("idle", None, "nothing is built for this commit yet")


@needs_client
def test_a_compose_api_without_the_check_is_asked_for_the_version_after_the_push_as_before(ws, compose):
    """Falsified if every Commit and build fails against a compose-api that has the version route but not the check (a
    404 the check route never gives itself), instead of pushing and letting the request answer."""
    _edit(ws)
    compose.check_answer = (404, {"detail": "Not Found"})
    body, status = cb.start(ws, {"paths": ["notes.txt"]})
    assert status == 202 and body["dispatched"] is True and body["pushed"] is True, body
    assert cb.is_pushed(ws, "feature", body["commit"]) and len(compose.posted("/registry/mash-ups/versions")) == 1


@needs_client
def test_a_refusal_of_a_head_already_pushed_does_not_say_it_is_not_pushed(ws, compose):
    """Falsified if a click on a clean HEAD the person pushed themselves, refused by the check, says the commit is
    committed here and not pushed: it is on origin already."""
    _edit(ws)
    _git(ws, "add", "notes.txt")
    _git(ws, "commit", "-q", "-m", "mine")
    _git(ws, "push", "-q", "origin", "feature")
    compose.check_answer = (403, {"detail": "this needs the environment administrator role"})
    body, status = cb.start(ws, {})
    assert (status, body["pushed"]) == (403, True) and "not pushed" not in body["error"], body


@needs_client
def test_a_listing_that_fails_before_the_push_still_names_the_unpushed_commit(ws, compose):
    """Falsified if compose-api failing to list the versions, after the commit is made and before it is pushed, answers
    without the commit, or without saying it is committed here and not pushed."""
    _edit(ws)
    before = _git(ws, "rev-parse", "origin/feature").strip()
    compose.versions_answer = (500, {"detail": "database is down"})
    body, status = cb.start(ws, {"paths": ["notes.txt"]})
    head = _head(ws)
    assert status == 502 and body["commit"] == head and body["pushed"] is False, body
    assert f"{head[:7]} is committed here and not pushed" in body["error"]
    assert _git(ws, "rev-parse", "origin/feature").strip() == before


@needs_client
@pytest.mark.parametrize("where", ["main", "pinned", "built"])
def test_the_status_does_not_ask_the_check_where_it_cannot_apply(ws, compose, where):
    """Falsified if the status asks compose-api's check for a checkout Commit and build never builds (main), for the
    registry's own pinned commit (nothing moves: the check would refuse a click that is not needed), or for a commit
    that already has a version (it would be reused)."""
    versions = []
    if where == "main":
        _git(ws, "checkout", "-q", "main")
    elif where == "pinned":
        next(e for e in compose.entries if e["id"] == ENTRY)["commit"] = _head(ws)
    else:
        versions = [_make_version(3, _head(ws), "building")]
    st = _status(ws, compose, versions)
    assert st["check"] is None and compose.posted("/registry/mash-ups/versions/check") == []


@needs_client
@pytest.mark.parametrize("version, over, phase, stages, runnable, retry", [
    (dict(state="resolving", locked=False), {}, "building", [D, A, P, P, P], False, None),
    (dict(state="building"), {}, "building", [D, D, A, P, P], False, None),
    (dict(state="ready"), {"read_back": False}, "building", [D, D, D, P, A], False, None),
    (dict(state="ready"), {"cases": ["passed"]}, "ready", [D, D, D, D, D], True, None),
    (dict(state="ready"), {"cases": ["pending"]}, "ready", [D, D, D, A, D], True, None),
    (dict(state="ready"), {"cases": ["passed", "failed"]}, "ready", [D, D, D, D, D], True, None),
    (dict(state="failed", failure="no solution for numpy"), {}, "failed", [D, D, F, P, P], False, "start"),
    (dict(state="failed", failure="x", locked=False), {}, "failed", [D, F, P, P, P], False, "start"),
    (dict(state="retired"), {}, "failed", [D, D, F, P, P], False, "start"),
    (dict(state="failed", restricted=False), {}, "failed", [D, D, F, P, P], False, None),
    (dict(state="resolving", locked=False, age=cb.SOURCE_BUILD_TIMEOUT + 60), {}, "failed", [D, F, P, P, P], False, None),
    (dict(state="building", age=cb.SOURCE_BUILD_TIMEOUT + 60), {}, "failed", [D, D, F, P, P], False, None),
    (dict(state="ready", age=cb.SOURCE_BUILD_TIMEOUT + 60), {"read_back": False}, "failed", [D, D, D, P, F], False, None),
])
def test_each_state_of_the_version_is_one_phase_with_its_stages(ws, compose, version, over, phase, stages, runnable,
                                                                retry):
    """Falsified if a state is shown as another phase: a build still going shown as ready (a run would then name it), a
    ready version shown runnable before its classes are read back, a failed one that its maker can start again not
    offered again (and one they cannot, offered), or a build that never finishes followed forever instead of failing
    after :data:`cb.SOURCE_BUILD_TIMEOUT`."""
    st = _status(ws, compose, [_make_version(3, _head(ws), **version)], **over)
    assert (st["phase"], _stages(st), st["runnable"], st["retry"]) == (phase, stages, runnable, retry), st["message"]
    assert st["environment_version"] == (3 if runnable else None)
    assert st["timed"] is None and st["version"]["number"] == 3


@needs_client
def test_a_version_built_but_never_read_back_is_not_called_a_lost_build_or_promised_a_retry(ws, compose):
    """Falsified if a version compose-api says is ready, whose classes were never read back, is shown as a lost build
    that compose-api will end as failed and that Commit and build asks for again (it is built; asking again finds the
    same version, and the page offers no retry), or shown failing at the build stage."""
    st = _status(ws, compose, [_make_version(3, _head(ws), "ready", age=cb.SOURCE_BUILD_TIMEOUT + 60)],
                 read_back=False)
    assert (st["phase"], st["retry"], st["runnable"]) == ("failed", None, False)
    assert "is built, but compose-api has not read its classes back after 31 minutes" in st["message"]
    assert "lost" not in st["message"] and "asks for it again" not in st["message"]
    assert [g["key"] for g in st["stages"] if g["state"] == "failed"] == ["ready"]


@needs_client
@pytest.mark.parametrize("state, active, says", [
    ("resolving", "locking", "GitHub's runners are locking the packages and building the image"),
    ("building", "building", "compose-api is pulling the image GitHub built"),
])
def test_a_builder_versions_stages_say_github_builds_it_and_compose_api_pulls_it(ws, compose, state, active, says):
    """Falsified if a builder version (built on GitHub's runners, then pulled) is labelled as one compose-api builds
    itself, or is called stuck by the workbench's own clock: compose-api ends it itself when GitHub says its run ended,
    or at its deadline (hours, not minutes)."""
    version = _make_version(3, _head(ws), state, locked=state != "resolving", builder=True,
                            age=cb.SOURCE_BUILD_TIMEOUT + 600)
    st = _status(ws, compose, [version])
    assert [g["label"] for g in st["stages"]] == ["Pushed", "Built on GitHub", "Pulled", "Compliance", "Ready"]
    assert st["phase"] == "building" and says in st["message"]
    assert [g["key"] for g in st["stages"] if g["state"] == "active"] == [active]


@needs_client
def test_the_compliance_cases_are_shown_beside_a_ready_version_and_never_stop_it(ws, compose):
    """Falsified if a failing or still-running case makes the version not ready, or is not said."""
    st = _status(ws, compose, [_make_version(3, _head(ws))], cases=["passed", "failed", "error", "pending"])
    assert st["phase"] == "ready" and st["runnable"] is True
    assert st["compliance"] == {"cases": 4, "passed": 1, "failed": 1, "error": 1, "pending": 1}
    assert "1 of 4 cases still running" in st["message"]
    st = _status(ws, compose, [_make_version(3, _head(ws))], cases=["passed", "failed", "error"])
    assert "2 of 3 cases did not pass" in st["message"]


@needs_client
def test_the_status_of_the_commit_is_its_version_not_the_newest(ws, compose):
    """Falsified if the status shows another commit's newer version (or the newest of the commit's versions when a
    ready one exists)."""
    head = _head(ws)
    st = _status(ws, compose, [_make_version(5, "e" * 40), _make_version(4, head, "failed"),
                               _make_version(3, head), _make_version(2, "d" * 40)])
    assert (st["version"]["number"], st["phase"]) == (3, "ready")


@needs_client
def test_the_status_needs_no_github_and_no_capability(ws, compose, monkeypatch):
    """Falsified if reading the source route's status touches GitHub (a student with no GitHub sign-in must be able to
    follow a build) or asks who the caller is."""
    def forbidden(*a, **k):
        raise AssertionError("GitHub was asked")
    monkeypatch.setattr(github_auth, "api_request", forbidden)
    st, code = cb.status(ws)
    assert code == 200 and st["phase"] == "idle"
    assert compose.asked("/auth/me") == []


STATES = [dict(state="resolving", locked=False), dict(state="building"), dict(state="ready"),
          dict(state="ready", age=cb.SOURCE_BUILD_TIMEOUT + 60), dict(state="failed", failure="boom"),
          dict(state="failed", restricted=False), dict(state="retired"), dict(state="resolving", locked=False,
                                                                          age=cb.SOURCE_BUILD_TIMEOUT + 60)]


@needs_client
@pytest.mark.parametrize("version", STATES, ids=lambda v: "-".join(f"{k}={v[k]}" for k in sorted(v)))
@pytest.mark.parametrize("read_back", [True, False])
def test_the_students_loop_never_shows_an_administrator_only_state_or_asks_for_one(ws, compose, version, read_back):
    """Falsified (the student's loop must never need an administrator, Alex 2026-12-04) if any state of the version, on
    the way from Commit and build to Ready and on every way it can fail, is the ``register`` or ``needs-admin`` phase
    (those are the image route's), says an administrator or anyone else must act, or makes the status ask who the
    caller is (a capability gate)."""
    st = _status(ws, compose, [_make_version(3, _head(ws), **version)], read_back=read_back)
    assert st["phase"] in {"idle", "building", "ready", "failed"}
    assert st["retry"] in {None, "start"}
    text = " ".join([st["message"] or "", *[s["label"] for s in st["stages"]]]).lower()
    assert "administrator" not in text and "admin" not in text and "needs-admin" not in text
    assert compose.asked("/auth/me") == []


@needs_client
def test_the_whole_loop_from_the_students_click_to_a_run_that_names_their_version(ws, compose):
    """Falsified if any step of the loop (Commit and build, the build going, Ready, Run) does not hand the next step's
    input to it: the version the click asked for is the version the status shows ready for that commit, which is the
    version the run names, with its read-back checked, and the status never leaves the student waiting on anyone."""
    _edit(ws)
    started, code = cb.start(ws, {"paths": ["notes.txt"]})
    assert code == 202 and started["state"] == "resolving"
    head = started["commit"]
    assert cb.build_status(ws)["phase"] == "building"
    compose.versions[0]["state"] = "building"
    assert cb.build_status(ws)["message"].endswith("compose-api is pulling the image GitHub built")
    compose.versions[0]["state"] = "ready"
    st = cb.build_status(ws)
    assert (st["phase"], st["environment_version"], st["commit"]) == ("ready", started["number"], head)
    with rc._session() as session:
        _, env = rc._dispatch(session, ws, COMPOSITE, {}, 1.0, [], tags=["workbench"], description="d")
    assert (env["name"], env["version"]) == (started["environment"], started["number"])
    (run,) = compose.posted("/simulation/run")
    assert run.url.params["environment"] == MASH and run.url.params["environment_version"] == str(started["number"])


# -- Git LFS ------------------------------------------------------------------------------------------------------------

LFS_RULE = "models/parca/parca_state.pkl.gz filter=lfs diff=lfs merge=lfs -text"
POINTER = (b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"0e01a585" * 8 + b"\nsize 41803805\n")
LFS = "models/parca/parca_state.pkl.gz"
needs_git_lfs = pytest.mark.skipif(shutil.which("git-lfs") is None, reason="git-lfs is not installed")


@pytest.fixture
def lfs_repo(tmp_path) -> Path:
    """A repository like the students' at the time (v2ecoli's heads): the LFS rule is in ``.gitattributes`` and the
    parca state is committed as the 133-byte pointer, next to an ordinary small file and a pointer-like text."""
    repo = tmp_path / "lfs"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    for k, v in (("user.name", "t"), ("user.email", "t@example.org"), ("commit.gpgsign", "false")):
        _git(repo, "config", k, v)
    (repo / LFS).parent.mkdir(parents=True)
    (repo / LFS).write_bytes(POINTER)
    (repo / ".gitattributes").write_text(LFS_RULE + "\n")
    (repo / "models" / "small.txt").write_text("not a pointer\n")
    (repo / "models" / "looks_like.txt").write_text("version https://git-lfs.github.com/spec/v1\nno oid here\n")
    (repo / "model.py").write_text("RATE = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "config", "filter.lfs.clean", "git-lfs clean -- %f")  # a machine where ``git lfs install`` was run
    return repo


def test_the_students_pointer_is_133_bytes_as_the_plan_says():
    assert len(POINTER) == 133


def test_a_pointer_in_the_commit_is_found_and_nothing_else_is(lfs_repo):
    """Falsified if the tracked pointer (the 133-byte file that makes every run die on ``UnpicklingError``) is missed,
    or an ordinary small file, a text that only starts like a pointer, or a big file is named as one."""
    (lfs_repo / "big.bin").write_bytes(POINTER + b"x" * 5000)
    _git(lfs_repo, "add", "big.bin")
    _git(lfs_repo, "commit", "-q", "-m", "big")
    assert cb.lfs_pointers(lfs_repo) == [LFS]
    assert cb.lfs_pointers(lfs_repo / "nothing-here") == []


def test_a_path_the_gitattributes_sends_through_lfs_is_named_and_another_is_not(lfs_repo):
    """Falsified if the exact rule the students' repository has is not read by git's own attribute rules, or if a path
    it does not cover is named."""
    assert cb.lfs_filtered(lfs_repo, [LFS, "models/small.txt", "model.py", "models/parca/other.pkl.gz"]) == [LFS]
    assert cb.lfs_filtered(lfs_repo, []) == []


def test_the_warning_gives_both_halves_of_the_fix_for_a_pointer_and_for_a_path_about_to_be_committed(lfs_repo):
    """Falsified if a tracked pointer or a path matching the rule gets no warning, or a warning that names only one
    half (commit the real file AND drop the rule from .gitattributes)."""
    found = cb.lfs_findings(lfs_repo, ["model.py"])
    assert found["pointers"] == [LFS] and found["will_store_pointer"] == []
    (text,) = found["warnings"]
    assert LFS in text and "commit the real file" in text and "filter=lfs rule" in text and ".gitattributes" in text
    (lfs_repo / LFS).write_bytes(b"the real parca state")  # the person replaced the pointer, rule still in place
    found = cb.lfs_findings(lfs_repo, [LFS])
    assert found["pointers"] == [] and found["will_store_pointer"] == [LFS]
    (text,) = found["warnings"]
    assert LFS in text and "stores a pointer" in text and "remove the filter=lfs rule" in text
    assert "commit the real file" in text


def test_a_gitattributes_rule_warns_of_a_pointer_only_where_git_runs_the_lfs_filter(lfs_repo, monkeypatch):
    """Falsified if a person whose git has no LFS filter (git-lfs is not installed: ``git add`` stores the real file
    whatever ``.gitattributes`` says, shown here against git itself) is told that committing stores a pointer and to
    remove the rule from their ``.gitattributes`` for nothing, or if one whose git does run the filter is not told."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    _git(lfs_repo, "config", "--unset", "filter.lfs.clean")
    real = b"the real parca state"
    (lfs_repo / LFS).write_bytes(real)
    _git(lfs_repo, "add", LFS)
    stored = subprocess.run([*GIT, "-C", str(lfs_repo), "cat-file", "blob", f":{LFS}"], check=True,
                            capture_output=True).stdout
    assert stored == real, "with no LFS filter configured git stores the real file, the rule notwithstanding"
    assert cb.lfs_filter_runs(lfs_repo) is False
    assert cb.lfs_findings(lfs_repo, [LFS]) == {"pointers": [], "will_store_pointer": [], "warnings": []}
    _git(lfs_repo, "config", "filter.lfs.clean", "git-lfs clean -- %f")
    assert cb.lfs_filter_runs(lfs_repo) is True
    assert cb.lfs_findings(lfs_repo, [LFS])["will_store_pointer"] == [LFS]


def test_a_git_lfs_scan_that_does_not_finish_never_fails_the_confirmation(lfs_repo, monkeypatch):
    """Falsified if git timing out in the advisory LFS scan makes the confirmation (the image route's too, whose page
    never shows the scan) a 504, instead of a confirmation with no LFS warning."""
    def timed_out(*a, **k):
        raise rc.ComposeDispatchError({"error": "git cat-file did not finish within 60 s", "reason": "git-timeout"}, 504)
    monkeypatch.setattr(cb, "lfs_findings", timed_out)
    (lfs_repo / "model.py").write_text("RATE = 2\n")
    body, status = cb.changes(lfs_repo)
    assert status == 200 and body["changed"] == ["model.py"] and body["lfs"] is None


def test_the_warning_is_gone_when_the_real_file_replaces_the_pointer_and_the_rule_is_dropped(lfs_repo):
    """Falsified if a person who did both halves is still warned (a warning that never clears is one nobody reads)."""
    (lfs_repo / LFS).write_bytes(b"the real parca state")
    (lfs_repo / ".gitattributes").write_text("")
    assert cb.lfs_findings(lfs_repo, [LFS, ".gitattributes"]) == {"pointers": [], "will_store_pointer": [], "warnings": []}


def test_the_confirmation_carries_the_findings_before_anything_is_committed(lfs_repo):
    """Falsified if ``GET /api/compose-build/changes`` (what the person confirms, before the commit) leaves them out."""
    (lfs_repo / "model.py").write_text("RATE = 2\n")
    body, status = cb.changes(lfs_repo)
    assert status == 200 and body["changed"] == ["model.py"] and body["lfs"]["pointers"] == [LFS]
    assert len(body["lfs"]["warnings"]) == 1


@needs_git_lfs
def test_with_git_lfs_committing_the_file_does_store_a_pointer_and_dropping_the_rule_stores_the_file(
        lfs_repo, monkeypatch):
    """The proposition the warning rests on, against real git-lfs: with the rule in place committing the real file
    stores a 133-byte pointer (what the cluster, which installs from git with no LFS, would build), and after the rule
    is dropped committing it stores the real bytes. Falsified if either half of the advice is not what git does."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")  # a system-wide git-lfs install is not this repository's
    _git(lfs_repo, "config", "--unset", "filter.lfs.clean")
    assert cb.lfs_filter_runs(lfs_repo) is False
    subprocess.run(["git", "-C", str(lfs_repo), "lfs", "install", "--local"], check=True, capture_output=True)
    assert cb.lfs_filter_runs(lfs_repo) is True, "what ``git lfs install`` configures is what the warning looks for"
    real = b"the real parca state, not a pointer " * 100
    (lfs_repo / LFS).write_bytes(real)
    assert cb.lfs_filtered(lfs_repo, [LFS]) == [LFS]
    assert cb.lfs_findings(lfs_repo, [LFS])["will_store_pointer"] == [LFS]
    _git(lfs_repo, "add", LFS)
    stored = subprocess.run([*GIT, "-C", str(lfs_repo), "cat-file", "blob", f":{LFS}"], check=True,
                            capture_output=True).stdout
    assert stored.startswith(b"version https://git-lfs.github.com/spec/v1\n") and len(stored) < 200
    (lfs_repo / ".gitattributes").write_text("")
    assert cb.lfs_filtered(lfs_repo, [LFS]) == []
    _git(lfs_repo, "rm", "--cached", "-q", "-f", LFS)  # a fresh staging: git skips a file whose stat it has cached
    _git(lfs_repo, "add", LFS)
    stored = subprocess.run([*GIT, "-C", str(lfs_repo), "cat-file", "blob", f":{LFS}"], check=True,
                            capture_output=True).stdout
    assert stored == real


# -- the server's real answers, read by the page's real code (node) ----------------------------------------------------

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _bridge(payload: dict):
    done = subprocess.run(["node", str(HERE / "js" / "_compose_build_bridge.js")], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


@needs_client
@needs_node
@pytest.mark.parametrize("read_back", [True, False])
def test_the_page_shows_no_administrator_only_view_for_any_real_status_of_the_source_route(ws, compose, read_back):
    """Falsified (Alex, 2026-12-04: the student's loop must not wait on an administrator) if the page, given what the
    server really answers for every state of the version (and for no version), is ever in the image route's
    ``register`` or ``needs-admin`` view, names an administrator in its label, tooltips or markup, or greys out
    Commit and build for a state its maker can start again."""
    pf = rc.dispatch_preflight(ws)
    assert pf["build"]["route"] == "source"
    statuses = [_status(ws, compose, [_make_version(3, "d" * 40, restricted=False)])]  # nothing of this commit
    for version in STATES:
        statuses.append(_status(ws, compose, [_make_version(3, _head(ws), **version)], read_back=read_back))
    views = _bridge({"op": "views", "pf": pf, "statuses": statuses})
    assert len(views) == len(statuses)
    for st, v in zip(statuses, views):
        assert v["kind"] in {"build", "progress", "ready", "failed"}, (st["phase"], v["kind"])
        shown = (json.dumps(v["view"]) + " " + v["html"]).lower()  # every string the page holds for this state
        assert "admin" not in shown, (st["phase"], shown)
        if st["retry"] == "start":
            assert v["view"]["start"]["enabled"] is True, st["message"]
        if st["runnable"]:
            assert v["view"]["run"]["enabled"] is True and v["kind"] == "ready"


@needs_client
@needs_node
def test_a_signed_out_page_says_to_sign_in_and_a_signed_in_one_offers_the_build(ws, compose):
    """Falsified if the page, given the real readiness check of a signed-out caller, offers a build that is refused
    for a missing sign-in without saying so (or omits the sign-in once signed in)."""
    compose.signed_in = False
    (signed_out,) = _bridge({"op": "views", "pf": rc.dispatch_preflight(ws), "statuses": [None]})
    assert signed_out["kind"] == "blocked" and signed_out["view"]["title"].startswith("Sign in to compose-api")
    compose.signed_in = True
    (signed_in,) = _bridge({"op": "views", "pf": rc.dispatch_preflight(ws), "statuses": [None]})
    assert signed_in["kind"] == "build" and signed_in["view"]["start"]["enabled"] is True


@needs_node
def test_the_confirmation_the_person_reads_carries_the_real_lfs_warning_with_both_halves(lfs_repo):
    """Falsified if what the page shows before the commit leaves out the warning the server computed, or only one half
    of the fix (the real file AND dropping the rule), or shows it for the image route."""
    (lfs_repo / "model.py").write_text("RATE = 2\n")
    changes, _ = cb.changes(lfs_repo)
    text = _bridge({"op": "confirm", "changes": changes, "route": "source"})["text"]
    assert "⚠ These tracked files are Git LFS pointers" in text and LFS in text
    assert "commit the real file" in text
    assert "remove the filter=lfs rule for that path from .gitattributes" in text
    assert "⚠" not in _bridge({"op": "confirm", "changes": changes, "route": "image"})["text"]
