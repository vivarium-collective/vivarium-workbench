"""The study-run remote routes on compose-api (contract: docs/backend-compose-api.md).

Used only when the operator named a backend (``serve --backend-base-url``) that is compose-api
(:func:`server_capabilities.compose_dispatch_active`) and neither a session build nor the pinned config chose
the simulator-keyed path (``backends.select(ws) is backends.COMPOSE``). Every function answers the shape the
legacy ``remote_run_views`` route answers, so the panel and poll code are unchanged.

The workspace's code is not shipped: it runs in an environment compose-api builds or already has. When the
workspace's registry entry (``GET /registry/entries``, matched by its repository) has an owner-published prebuilt
image, the run names that environment and the composite is checked against its interface manifest before anything is
sent: for a prebuilt image, compose-api itself does not look classes up. When it has none, the run names no
environment: compose-api infers one that covers the document's classes, or builds one from the registry for a
signed-in caller, and checks the classes itself. The composite is exported with ``local:<module>.<Class>`` addresses
(the only form compose-api accepts), with one emitter recording what a local run of the study records. A file inside
the workspace that the composite names, such as a mesh, is sent with it (:func:`workspace_files`).

Run ids are ``compose-<simulation id>``: compose-api's ids are integers, which the other routes read as legacy
simulation ids. The Composites-tab remote run (``remote_run.run_remote`` -> ``ComposeApiRuns.run_composite``) takes the
same dispatch through :func:`run_composite`.
"""

from __future__ import annotations

import datetime
import json
import logging
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from vivarium_workbench.lib import study_spec
from vivarium_workbench.lib.investigations import load_spec
from vivarium_workbench.lib.remote_run import RemoteRunStopped

if TYPE_CHECKING:
    from collections.abc import Callable

    from compose_api_client.ext import ComposeSession

log = logging.getLogger(__name__)

RUN_ID_PREFIX = "compose-"
BACKEND = "compose-api"
#: The engine's own classes. Every process-bigraph core registers them under their dotted names, and no
#: environment's interface manifest lists them (a manifest describes the environment's own module roots).
ENGINE_MODULE_ROOT = "process_bigraph"
#: The emitter the compose mode adds to record the study (composite_runs.inject_emitter_for_declared_paths names
#: it so); landing takes it by name when the composite has emitters of its own.
STUDY_EMITTER = "user_emitter"
#: compose-api's bearer token for calls that need a signed-in caller (cancel), as its own CLI reads it. When set, it
#: signs every call in, ahead of a CLI sign-in (:func:`_session`).
TOKEN_ENV_VAR = "COMPOSE_API_TOKEN"
#: The workbench extra that signs calls in as the person who ran ``compose-api auth login`` (:func:`_session`).
SIGNIN_EXTRA = "compose-api-signin"
#: The prefix of the tag that names one dispatch, so a submission whose answer was lost can be found again.
DISPATCH_TAG_PREFIX = "workbench:dispatch:"
#: The tag a run carries naming the checkout's HEAD it was launched from (``workspace-commit:<40 hex>``): compose-api keeps
#: it on its own record of the run, so landing can say which commit's studies and investigations the run used when the
#: version that ran it was built from an earlier commit (:func:`stamp_manifest`).
WORKSPACE_COMMIT_TAG = "workspace-commit:"
#: How often, and how far apart in seconds, a submission whose answer was lost is looked up by its dispatch tag.
LOOKUP_ATTEMPTS = 5
LOOKUP_INTERVAL = 3.0
#: What :func:`run_composite` names its results archive after the run (``compose-4706-results.zip``).
ARCHIVE_SUFFIX = "-results.zip"
#: A session's timeout in seconds for each request: long enough for an upload or a slow answer from a run.
SESSION_TIMEOUT = 120.0
#: The timeout for the environment check the composite card makes before it launches (:func:`check_environment`),
#: which runs inside the launch request: two small listings (environments, registry entries), and, for a checkout of
#: an entry with a mash-up of its own away from the registry's pin, that mash-up's versions and one version's detail.
#: The client caps each read at ``min(timeout, 60)`` and adds a 5 s connect, so the card waits at most about 40 s for a
#: hung compose-api (two GETs; up to about 80 s in that case, accepted for it), where the readiness check (:func:`dispatch_preflight`, the session's own timeout) waits up to 60 s per
#: read. A compose-api slower than 15 s but under 60 s can therefore show a ready badge while the card refuses with
#: 502 "backend unreachable"; accepted (a launch must not hold the request for a minute).
CHECK_TIMEOUT = 15.0

_TERMINAL_OK = {"completed"}
_TERMINAL_BAD = {"failed", "cancelled", "out_of_memory", "timeout"}
_QUEUED = {"submitting", "waiting", "queued", "pending"}


def _deployment_name() -> str:
    """The configured deployment name (``backends.config.deployment_name``), read at call time. Imported lazily:
    ``lib.backends`` imports this module (compose-api's adapter)."""
    from vivarium_workbench.lib.backends import config

    return config.deployment_name()


class ComposeDispatchError(Exception):
    """The workspace cannot be run on this compose-api; ``body`` and ``status`` are the route's answer."""

    def __init__(self, body: dict, status: int) -> None:
        super().__init__(body.get("error"))
        self.body = body
        self.status = status


def is_run_id(value: object) -> bool:
    """A compose-api run id (``compose-4706``)."""
    text = str(value or "").strip()
    n = text[len(RUN_ID_PREFIX):]
    return text.startswith(RUN_ID_PREFIX) and n.isascii() and n.isdigit()


def run_id_of(simulation_id: int) -> str:
    return f"{RUN_ID_PREFIX}{int(simulation_id)}"


def simulation_id_of(run_id: str) -> int:
    if not is_run_id(run_id):
        raise ValueError(f"{run_id!r} is not a compose-api run id")
    return int(str(run_id).strip()[len(RUN_ID_PREFIX):])


#: The file :func:`run_composite` writes in a run's directory once compose-api has accepted the run, holding its id
#: (``compose-4706``). The card's Stop reads it to cancel that run (:func:`submitted_run_id`); the id is otherwise
#: known only to the detached runner, which prints it to its log.
SUBMITTED_FILE = "compose-run-id"


def record_submitted(run_dir: Path, run_id: str) -> None:
    """Name the compose-api run ``run_dir``'s runner submitted. Written in one step, so a reader sees all of it or
    none. Best-effort: a run that is already sent must not fail because its note could not be written (the card's
    Stop then falls back to ending the runner only)."""
    try:
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        tmp = run_dir / f".{SUBMITTED_FILE}.tmp"
        tmp.write_text(run_id, encoding="utf-8")
        tmp.replace(run_dir / SUBMITTED_FILE)
    except OSError as e:
        print(f"  could not record {run_id} in {run_dir}: {e}", flush=True)


def submitted_run_id(run_dir: Path) -> "str | None":
    """The compose-api run ``run_dir``'s runner submitted (``compose-4706``), None before it was sent."""
    try:
        text = (Path(run_dir) / SUBMITTED_FILE).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):  # missing, unreadable or not text
        return None
    return text if is_run_id(text) else None


def _text(value: object) -> "str | None":
    """A client field that is a string, else None (an optional field the service left out is ``UNSET``)."""
    return value if isinstance(value, str) else None


def _session(timeout: float = SESSION_TIMEOUT) -> "ComposeSession":
    """A session on the named backend, each request bounded by ``timeout`` seconds, carrying the first credential
    that applies (docs/backend-compose-api.md, "Signing in"):

    1. ``COMPOSE_API_TOKEN`` when it is set and not blank, sent to the named backend as it always was;
    2. with the ``compose-api-signin`` extra, the login ``compose-api auth login`` stored for the CLI's profile
       (``COMPOSE_API_CLI_PROFILE``, else ``production``), and only when that profile's ``api_base_url`` is the named
       backend: the client's ``signed_in_session`` reads it from the OS credential store and renews it as the CLI
       does. It reads the login on an event loop of its own, which the sync routes and the detached runner allow;
    3. none (anonymous), which compose-api allows for everything but cancelling a run and building an environment.
    """
    from compose_api_client.ext import ComposeSession, EnvironmentToken

    from vivarium_workbench.lib.backend_config import explicit_backend_base_url

    base = explicit_backend_base_url()
    if base is None:
        raise ComposeDispatchError({"error": "this is a compose-api run, but no backend was named "
                                             "(serve --backend-base-url) to ask about it", "reason": "no-backend"}, 409)
    if os.environ.get(TOKEN_ENV_VAR, "").strip():
        return ComposeSession(base, tokens=EnvironmentToken(), timeout=timeout)
    signed_in_session = _signed_in_session()
    if signed_in_session is None:
        return ComposeSession(base, tokens=None, timeout=timeout)
    # The client's rules apply from here (_backend_error answers each): a CLI configuration it refuses is a ConfigError
    # whichever backend is named (the profile is loaded before it is matched); a profile for another API gets no
    # credential (an anonymous session); for this backend's profile, an unreadable credential store is a
    # StorageError, and a set but blank COMPOSE_API_TOKEN a UsageError (the CLI's rule; without the extra, or for
    # another API's profile, a blank token is still ignored).
    return signed_in_session(url=base, timeout=timeout)


def _signed_in_session() -> "Callable[..., ComposeSession] | None":
    """``compose_api_client.auth.signed_in_session``, or None without the ``compose-api-signin`` extra: the client's
    ``auth`` package imports its ``[auth]`` dependencies, and releases before 0.7.100 have no such function."""
    try:
        from compose_api_client.auth import signed_in_session
    except ImportError:
        return None
    return signed_in_session


def _carries_credential(session: "ComposeSession") -> bool:
    """Whether the session's next request is signed in: what its credential source answers for it (the client's
    ``TokenSource.current``, which each request asks first). For a stored login that reads the credential store, and
    renews the login with Auth0 when it is about to expire, as the next request would."""
    return session.tokens is not None and session.tokens.current() is not None


def _sign_in_advice() -> str:
    """How to sign this workbench's compose-api calls in, for an answer that says they are not
    (docs/backend-compose-api.md, "Signing in"). It names the credential that applies: none without the extra, the
    CLI profile's login (none stored, expired, or refused: all fixed by signing in) or another API's profile."""
    if _signed_in_session() is None:
        return (f"set {TOKEN_ENV_VAR}, or install vivarium-workbench[{SIGNIN_EXTRA}] and sign in with "
                "`compose-api auth login`")
    from compose_api_client.auth import load_profile
    from compose_api_client.ext import ConfigError
    from compose_api_client.profiles import PROFILE_ENV

    try:
        profile = load_profile().settings
    except ConfigError as e:
        return f"set {TOKEN_ENV_VAR}, or fix the compose-api CLI's configuration ({e})"
    base = _named_base()
    if profile.matches_url(base):
        return (f"sign in, or sign in again, with `compose-api --profile {profile.profile} auth login` (CLI profile "
                f"{profile.profile!r}, {profile.api_base_url}), or set {TOKEN_ENV_VAR}")
    return (f"the compose-api CLI's profile {profile.profile!r} is for {profile.api_base_url}, not this backend "
            f"({base}), so its login is not sent here; set {PROFILE_ENV} to a profile whose api_base_url is {base} and "
            f"sign in with `compose-api --profile <that profile> auth login`, or set {TOKEN_ENV_VAR}")


# -- which environment runs the workspace --------------------------------------------------------------------------


def _canonical_repo(url: str) -> str:
    """``github.com/owner/repo`` for any spelling of a git remote (https, ssh, ``.git``, trailing slash), or of a registry
    entry's ``source`` (an entry pinned by commit links ``…/repo/tree/<commit>``)."""
    text = url.strip()
    text = re.sub(r"^git@([^:]+):", r"\1/", text)
    text = re.sub(r"^[a-z+]+://", "", text)
    text = re.sub(r"^[^@/]+@", "", text)  # credentials in an https remote
    text = re.sub(r"^([^/]+/[^/]+/[^/]+)/tree/.*$", r"\1", text)  # a link to host/owner/repo at a commit or branch
    return text.removesuffix("/").removesuffix(".git").lower()


def _origin(ws_root: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(ws_root), "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip()


def _head(ws_root: Path) -> str:
    try:
        out = subprocess.run(["git", "-C", str(ws_root), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip()


def resolve_environment(session: "ComposeSession", ws_root: Path, *, version: bool = True) -> dict:
    """The environment that runs this workspace: ``{name, simulator, image, entry, module_roots, stale, version}``.

    ``VIVARIUM_WORKBENCH_BACKEND_ENVIRONMENT=name:<environment>`` names a prebuilt one outright. Otherwise the
    workspace's git origin is matched to a registry entry's ``source``, and the entry's prebuilt environment is the one.
    An entry with no prebuilt environment has ``name`` None: the run names none and compose-api chooses one that covers
    the document's classes, or builds one from the registry for a signed-in caller. ``GET /registry/entries`` does not
    say whether an entry can be composed, so the service decides, and its refusal is shown as it gives it.
    A repository no registry entry has, or a workspace with no git origin, is run the same way, with ``entry`` None.
    compose-api admits a document by its classes, each under a registered entry, not by where it came from, so a
    workspace that composes other entries' classes needs no entry of its own. compose-api decides each class: it
    refuses one no entry provides, except when it sends the run to a prebuilt image that covers the document's other
    classes, whose own classes it does not look up.
    ``version`` is the prebuilt environment's version registered for HEAD's commit, which a run then names
    (``environment_version``; docs/backend-compose-api.md, "Building a commit"), else None and the run gets the
    environment's default (:func:`compose_build.head_version`; not looked up with ``version=False``).
    An entry with no prebuilt environment but a mash-up of its own (compose-api's environment of exactly that entry),
    checked out at a commit other than the registry's pin, runs in that mash-up when a ready version of it records
    HEAD's commit as the entry's, naming that version (:func:`compose_build.mash_up_version`); otherwise as above, with
    ``name`` None and ``own_mash_up`` the mash-up's name. :func:`_dispatch` goes back to ``name`` None when the
    document is not that version's to run (another entry's classes).
    A registry entry with no prebuilt environment also has ``source`` True, and ``mash_up`` the name of its own mash-up
    (None before the first version makes it), whether or not this run names it: Commit and build makes the entry's
    commits versions of that mash-up (``compose_build._start_source``), which a run then names as above. Neither key
    changes which environment a run names.
    Raises :class:`ComposeDispatchError` (409) for a named environment compose-api lacks.
    """
    from vivarium_workbench.lib.env_compat import get_env

    def with_version(env: dict) -> dict:
        from vivarium_workbench.lib import compose_build

        return {**env, "version": compose_build.head_version(session, ws_root, env) if version else None}

    environments = {e.name: e for e in session.environments()}
    entries = session.catalog()
    named = (get_env("BACKEND_ENVIRONMENT", "") or "").strip()
    if named:
        name = named.removeprefix("name:")
        env = environments.get(name)
        if env is None or env.kind != "prebuilt" or not env.simulator:
            raise ComposeDispatchError({
                "error": f"compose-api has no prebuilt environment {name!r} (it has: "
                         f"{', '.join(sorted(n for n, e in environments.items() if e.kind == 'prebuilt')) or 'none'})",
                "reason": "unknown-environment"}, 409)
        entry = next((x for x in entries if name in (x.bundles or [])), None)
        return with_version({"name": name, "simulator": env.simulator, "image": env.image, "entry": entry,
                             "module_roots": _module_roots(entries, name), "stale": bool(env.stale)})

    origin = _origin(ws_root)
    repo = _canonical_repo(origin) if origin else None
    entry = next((x for x in entries if repo and x.source and _canonical_repo(x.source) == repo), None)
    prebuilt = [environments[b] for b in (entry.bundles or [])
                if b in environments and environments[b].kind == "prebuilt" and environments[b].simulator] if entry else []
    if not prebuilt:
        own = _own_mash_up(environments, entry)
        inferred = {"name": None, "simulator": None, "image": None, "entry": entry,
                    "module_roots": list(entry.module_roots or []) if entry else [], "stale": False, "version": None}
        if entry is not None:  # Commit and build's source route (above); a workspace no entry has is unchanged
            inferred |= {"source": True, "mash_up": own.name if own else None}
        if own is None or head_matches_entry(ws_root, entry) is not False:
            return inferred  # at the registry's pin, the run already gets that commit's code
        inferred["own_mash_up"] = own.name
        if version:
            from vivarium_workbench.lib import compose_build

            number = compose_build.mash_up_version(session, ws_root, own.name, entry.id)
            if number is not None:
                return _named_mash_up(inferred, number)
        return inferred
    env = prebuilt[0]
    return with_version({"name": env.name, "simulator": env.simulator, "image": env.image, "entry": entry,
                         "module_roots": _module_roots(entries, env.name), "stale": bool(env.stale)})


def _named_mash_up(inferred: dict, number: int) -> dict:
    """``inferred`` (a run naming no environment) naming its entry's own mash-up at version ``number`` instead."""
    return {**inferred, "name": inferred["own_mash_up"], "version": number}


def _pinned_mash_up(session: "ComposeSession", ws_root: Path, inferred: dict, number: int) -> dict:
    """``inferred`` naming the version ``number`` of its entry's own mash-up that a launch pinned, when that version is
    still ready, read back and built from HEAD's commit or from an ancestor that differs in content only
    (:func:`build_inputs.content_only_commits`); 409 (``version-changed``) otherwise. The client's errors
    propagate: a version that cannot be read is a backend error, never a moved checkout."""
    from vivarium_workbench.lib import build_inputs, compose_build

    from compose_api_client.ext import NotFoundError

    name = inferred["own_mash_up"]
    try:
        detail = session.environment_version(name, number)
    except NotFoundError:
        detail = None
    if (detail is None or compose_build._value(detail.state) != "ready"
            or not (built := compose_build.entry_commit(detail, inferred["entry"].id))
            or built not in build_inputs.content_only_commits(ws_root, _head(ws_root), among=[built])
            or not hasattr(detail.interfaces, "to_dict")):
        raise ComposeDispatchError({
            "error": f"version {name}@{number}, which the run was launched with, no longer runs this checkout's commit: "
                     "launch it again", "reason": "version-changed"}, 409)
    return _named_mash_up(inferred, number)


def _own_mash_up(environments: "dict[str, Any]", entry: Any) -> Any:
    """The mash-up of exactly ``entry`` (compose-api keeps one environment per set of entries), else None."""
    if entry is None:
        return None
    return next((e for e in environments.values()
                 if e.kind == "mash-up" and sorted(r.id for r in (e.entries or [])) == [entry.id]), None)


def _module_roots(entries: "list[Any]", environment: str) -> list[str]:
    """Every module root an environment provides: the union over each registry entry it bundles (an environment
    such as ``registry_env`` bundles several)."""
    roots: list[str] = []
    for entry in entries:
        if environment in (entry.bundles or []):
            roots.extend(r for r in (entry.module_roots or []) if r not in roots)
    return roots


# -- the document --------------------------------------------------------------------------------------------------


def _addresses(node: Any) -> list[Any]:
    """Every process address in a document, in string or ``{protocol, data}`` form, as compose-api collects them
    (``registry.validation``): a dict under ``address`` without a ``protocol`` is a type declaration, not one."""
    found: list[Any] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "address" and (isinstance(value, str) or (isinstance(value, dict) and "protocol" in value)):
                found.append(value)
            else:
                found.extend(_addresses(value))
    elif isinstance(node, list):
        for v in node:
            found.extend(_addresses(v))
    return found


def _split_address(address: Any) -> "tuple[str, str | None]":
    """``(protocol, target)`` of an address in either form; a bare string is ``local``, as compose-api reads it."""
    if isinstance(address, dict):
        target = address.get("data")
        return str(address.get("protocol")), target if isinstance(target, str) else None
    if ":" in address:
        protocol, target = address.split(":", 1)
        return protocol, target
    return "local", address


def _address_text(address: Any) -> str:
    protocol, target = _split_address(address)
    return f"{protocol}:{target}" if target is not None else json.dumps(address, sort_keys=True)


def _class_path(address: str) -> str:
    """``<module>.<Class>`` of a ``local:`` address in either form (``local:!x.Y`` or ``local:x.Y``)."""
    return address.removeprefix("local:").removeprefix("!")


def _form_problem(address: str) -> "str | None":
    """Why compose-api accepts no such address, whatever the registry holds: only ``local:<module>.<Class>`` runs."""
    protocol, path = _split_address(address)
    if protocol != "local" or path is None or path.startswith("!"):
        return f"{address}: compose-api accepts only local:<module>.<Class> addresses"
    return None


def document_addresses(document: dict) -> list[str]:
    """Every distinct process address in ``document``, as ``protocol:target`` text, sorted."""
    return sorted({_address_text(a) for a in _addresses(document)})


def manifest_violations(document: dict, components: "list[str] | None", module_roots: "list[str]") -> list[str]:
    """Why each address in ``document`` would not run in the environment, if any would not.

    A class under one of the environment's module roots must be one its manifest lists (``components``, the
    manifest's addresses); an engine class (``process_bigraph.*``) is resolved by every core; anything else is
    not in the environment at all. With ``components`` None the environment is one compose-api infers and may not have
    built yet, so there is no manifest to read: only the address form is checked, and the service answers for the classes.
    """
    listed = {_class_path(c) for c in components or []}
    problems = []
    for address in document_addresses(document):
        problem = _form_problem(address)
        if problem:
            problems.append(problem)
            continue
        protocol, path = _split_address(address)
        if components is None:
            continue
        root = path.split(".", 1)[0]
        if root == ENGINE_MODULE_ROOT:
            continue
        if not any(path == r or path.startswith(r + ".") for r in module_roots):  # compose-api's rule: a root or under it
            problems.append(f"{address}: module {root!r} is not in this environment (it provides "
                            f"{', '.join(module_roots) or 'nothing registered'})")
        elif path not in listed:
            problems.append(f"{address}: not in the environment's interface manifest")
    return problems


def _state(document: dict) -> dict:
    """The state of a document: a static spec exports ``{schema, state}``, a generator the state itself."""
    return document["state"] if isinstance(document.get("state"), dict) else document


def _with_state(document: dict, state: dict) -> dict:
    return {**document, "state": state} if isinstance(document.get("state"), dict) else state


def top_level_emitters(document: dict) -> list[str]:
    """The keys of the state's top-level nodes whose class is a process-bigraph ``Emitter`` (each one is a key
    of the run's ``results_*.pber``)."""
    import importlib

    from process_bigraph.emitter import Emitter

    found = []
    for key, node in _state(document).items():
        address = node.get("address") if isinstance(node, dict) else None
        if not isinstance(address, (str, dict)):
            continue
        protocol, path = _split_address(address)
        if protocol != "local" or path is None:
            continue
        module, _, name = path.removeprefix("!").rpartition(".")
        try:
            cls = getattr(importlib.import_module(module), name)
        except (ImportError, AttributeError, ValueError):
            continue
        if isinstance(cls, type) and issubclass(cls, Emitter):
            found.append(key)
    return found


def _own_sinks(document: dict) -> list[str]:
    """The keys of the composite's own top-level emitters that are not the study's and not the engine's
    (``process_bigraph.*``, which every core resolves): sinks that write to the author's own directory, in the classes
    of whatever package declared them."""
    state = _state(document)
    return [key for key in top_level_emitters(document) if key != STUDY_EMITTER
            and _split_address(state[key]["address"])[1].split(".", 1)[0] != ENGINE_MODULE_ROOT]


def _read_paths(wires: Any) -> "list[str] | None":
    """The ``/``-joined store paths an ``inputs`` wiring of a top-level node reads: a wire is a list of keys, relative
    to the state's root, and a port may nest wires. None when a wire reads something the study's emitter cannot be
    given as such a path: the whole state (``[]``), a path above the root, a wildcard, a list index, or a key that is
    empty or holds a ``/``."""
    from bigraph_schema.schema import resolve_path

    if isinstance(wires, dict):
        found = [_read_paths(wire) for wire in wires.values()]
        return None if None in found else [p for paths in found for p in paths]
    if not isinstance(wires, list):
        return None
    try:
        keys = resolve_path(wires)
    except Exception:  # noqa: BLE001 - bigraph-schema's own refusal of a path that climbs above the root
        return None
    if not keys or not all(isinstance(k, str) and k not in ("", "*") and "/" not in k for k in keys):
        return None
    return ["/".join(keys)]


def own_sink_paths(document: dict) -> list[str]:
    """The store paths the composite's own sinks (:func:`_own_sinks`) are wired to read, without repeats: what they
    record, which a run that drops them records instead through the study's RAM emitter. Empty when any of their wires
    cannot be one of those paths (:func:`_read_paths`): the sinks are then kept, never replaced by less."""
    state = _state(document)
    paths: list[str] = []
    for key in _own_sinks(document):
        read = _read_paths(state[key].get("inputs") or {})
        if read is None:
            return []
        paths.extend(p for p in read if p not in paths)
    return paths


def without_unread_emitters(document: dict) -> dict:
    """``document`` without the composite's own top-level emitters that nothing reads, when the study's RAM emitter
    (:data:`STUDY_EMITTER`) is its record. Landing takes that emitter by name and leaves the others alone
    (``land_composite_results``), so the others only add classes: compose-api infers an environment from every class a
    document names, and refuses the run when one of them (``viva_emitters.parquet_emitter.ParquetEmitter``, the
    composite's default sink, which also writes to the author's own directory) is in no environment it can make.
    An engine emitter (``process_bigraph.*``) is kept, as every core resolves it. Unchanged without the study's emitter."""
    if STUDY_EMITTER not in top_level_emitters(document):
        return document
    unread = set(_own_sinks(document))
    return _with_state(document, {key: node for key, node in _state(document).items() if key not in unread})


def _exported(ws_root: Path, composite_id: str, params: dict, emit_paths: "list[str]", *,
              mirrored: bool = True) -> dict:
    """One export of the composite, with the study's RAM emitter (:data:`STUDY_EMITTER`) added at ``emit_paths``
    (``mirrored``: as :func:`composite_runs.inject_emitter_for_declared_paths` takes it)."""
    from vivarium_workbench.lib import composite_runs as cr
    from vivarium_workbench.lib.pbg_export import export_composite_pbg

    hook = ((lambda doc: _with_state(
                doc, cr.inject_emitter_for_declared_paths(_state(doc), emit_paths, mirrored=mirrored)))
            if emit_paths else None)
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "composite.pbg"
        export_composite_pbg(ws_root, composite_id, out, overrides=params, address_form="registry",
                             document_hook=hook)
        return json.loads(out.read_text(encoding="utf-8"))


def export_document(ws_root: Path, composite_id: str, params: dict, emit_paths: "list[str]", *,
                    record_own_sinks: bool = False) -> dict:
    """The composite as compose-api runs it: ``local:<module>.<Class>`` addresses, and a RAM emitter recording
    ``emit_paths`` (:data:`STUDY_EMITTER`), whose history landing reads. Without paths, the composite's own
    emitter is the record, if it has exactly one. With ``record_own_sinks`` (the run drops the composite's own
    emitters: see :func:`without_unread_emitters`) and no paths, the RAM emitter records what those sinks are wired to
    read (:func:`own_sink_paths`), so what those sinks read is still recorded, whoever declared them; where that
    cannot be done for every wire, the document keeps the composite's emitters as declared. The paths come from
    the exported document, whose addresses are the classes' own (the export rewrites the composite's link names after
    its hook has run), so the composite is exported again with the emitter at them, as for a study that declares them."""
    document = _exported(ws_root, composite_id, params, emit_paths)
    if not emit_paths and record_own_sinks:
        emit_paths = own_sink_paths(document)
        if emit_paths:
            document = _exported(ws_root, composite_id, params, emit_paths, mirrored=False)
    if not emit_paths and len(top_level_emitters(document)) != 1:
        raise ComposeDispatchError({
            "error": "the study declares nothing to record (no observables) and its composite has "
                     f"{len(top_level_emitters(document))} emitters, not one, so a compose-api run would have no "
                     "single history to land",
            "reason": "nothing-to-emit"}, 422)
    return document


#: Names an archive member may not take: compose-api's runner runs the archive's first ``.pbg``, and reads a nested
#: ``.omex`` as part of a batch.
_RESERVED_SUFFIXES = (".pbg", ".omex")


def workspace_files(document: dict, ws_root: Path) -> "tuple[dict, dict[str, Path]]":
    """The files inside the workspace that the document names, by the name each travels under, and the document with
    each such path replaced by that name.

    compose-api's runner unpacks an archive beside its document and makes every bare file name in the document point
    at the unpacked file (``compose_api/environments/runner.py``, ``load_document``), so a mesh or model file the
    composite reads from the workspace goes in the upload. A string counts when it names an existing file inside the
    workspace, relative to it as a local run reads it, or absolute. Any other string, and any path outside the
    workspace, is left as it is. Raises :class:`ComposeDispatchError` (422) for two different files with one name,
    which the archive cannot hold side by side, and for a file named like a document or an archive.
    """
    root = ws_root.resolve()
    files: dict[str, Path] = {}

    def named_file(text: str) -> "Path | None":
        if "/" not in text and not Path(text).suffix:
            return None
        candidate = Path(text) if Path(text).is_absolute() else root / text
        try:
            path = candidate.resolve()
            return path if path.is_file() and path.is_relative_to(root) else None
        except (OSError, RuntimeError, ValueError):
            # a string that cannot name a file (longer than a file name, or holding a NUL) is not one
            return None

    def visit(node: Any) -> Any:
        if isinstance(node, dict):
            return {key: visit(value) for key, value in node.items()}
        if isinstance(node, list):
            return [visit(value) for value in node]
        if not isinstance(node, str) or (path := named_file(node)) is None:
            return node
        if path.suffix.lower() in _RESERVED_SUFFIXES:
            raise ComposeDispatchError({
                "error": f"the composite names {node!r}, a {path.suffix} file, which compose-api would read as a "
                         "document or an archive rather than as data; rename it to send it",
                "reason": "file-name-reserved"}, 422)
        if files.setdefault(path.name, path) != path:
            raise ComposeDispatchError({
                "error": f"the composite names two different files called {path.name!r} "
                         f"({files[path.name].relative_to(root)} and {path.relative_to(root)}); compose-api receives "
                         "them side by side under their names, so one must be renamed",
                "reason": "file-name-collision"}, 422)
        return path.name

    return visit(document), files


def write_upload(target: Path, document: dict, files: "dict[str, Path]") -> Path:
    """Write what compose-api is sent for a document: ``target`` (a ``.pbg``) itself, or, when the document names
    workspace files (:func:`workspace_files`), ``<target>.omex`` holding it beside them. Returns the path written."""
    if not files:
        target.write_text(json.dumps(document), encoding="utf-8")
        return target
    archive = target.with_suffix(".omex")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as omex:
        omex.writestr(target.name, json.dumps(document))
        for name, path in sorted(files.items()):
            omex.write(path, name)
    return archive


# -- the routes ----------------------------------------------------------------------------------------------------


def _backend_error(e: Exception) -> tuple[dict, int]:
    """A route's answer for a compose-api call that failed. Only a network failure is "unreachable"; a signed-out
    or refused caller is told so, a sign-in this host cannot set up is a 409 (``sign-in-setup``), and any other
    answer is compose-api's own error (still being polled)."""
    from compose_api_client.ext import (
        ApiError,
        AuthError,
        ConfigError,
        ForbiddenError,
        NetworkError,
        RateLimitedError,
        StorageError,
        UsageError,
    )

    # An answer is checked before NetworkError: ServiceUnavailableError (502/503/504) and RateLimitedError (429) are
    # both NetworkErrors in the client's hierarchy, yet compose-api (or its proxy) did answer.
    if isinstance(e, RateLimitedError):
        return {"phase": "backend_error", "reachable": True, "reason": "rate limited", "error": str(e)}, 502
    if isinstance(e, ApiError):
        return {"phase": "backend_error", "reachable": True, "reason": "backend error", "error": str(e)}, 502
    if isinstance(e, NetworkError):
        return {"phase": "unreachable", "reachable": False, "reason": "backend unreachable", "error": str(e)}, 502
    if isinstance(e, AuthError):
        # The workbench's own advice, not the client's: which credential applies here, and how to give it one
        # (_session). The client cannot say whether a CLI login was sent; when none was, its words ("rejected this
        # session's credentials") would describe credentials that never left the machine.
        why = (f"compose-api rejected the token in {TOKEN_ENV_VAR} ({e})" if os.environ.get(TOKEN_ENV_VAR, "").strip()
               else f"compose-api needs a signed-in caller: {_sign_in_advice()}")
        return {"phase": "error", "reachable": True, "reason": "unauthenticated", "error": why}, 401
    if isinstance(e, ForbiddenError):
        return {"phase": "error", "reachable": True, "reason": "forbidden", "error": str(e)}, 403
    if isinstance(e, (ConfigError, StorageError, UsageError)):
        # Only signing in raises these here: the CLI's profile or config file, the OS credential store (a locked
        # keychain is never read as "signed out"), or a blank COMPOSE_API_TOKEN. Nothing was sent.
        return {"phase": "error", "reason": "sign-in-setup",
                "error": f"the workbench cannot sign in to compose-api: {e}"}, 409
    return {"phase": "backend_error", "reachable": True, "reason": "backend error", "error": str(e)}, 502


def _refusal_text(e: Exception) -> str:
    """compose-api's own words for a refused submission. ``detail`` is a string for a problem with the request, and an
    object with a ``message`` and a ``violations`` list (each an ``address`` and its ``reason``) for one with the
    document's contents, which is what a run in an inferred environment is mostly refused with."""
    detail = getattr(e, "detail", None)
    if detail is None:
        return str(e)
    if not isinstance(detail, dict):
        return str(detail)
    violations = detail.get("violations")
    if not isinstance(violations, list):
        violations = [] if violations in (None, "") else [violations]
    lines = [f"{v.get('address')}: {v.get('reason')}" if isinstance(v, dict) else str(v) for v in violations if v]
    message = str(detail.get("message") or "refused")
    return f"{message}: " + "; ".join(lines) if lines else message


def _is_refusal(e: Exception) -> bool:
    """compose-api answered by refusing this run: a document it will not take (400, 422) or a conflict (409: a lock pixi
    could not solve, or an environment for this set of entries that already failed). Its words are on ``detail``; the
    client's own message names only the operation and the status."""
    from compose_api_client.ext import ApiError, InvalidRequestError

    return isinstance(e, InvalidRequestError) or (isinstance(e, ApiError) and e.status_code == 409)


#: How long the card's run waits for compose-api, at least: the remote run poller's default (2 h) is a stall guard,
#: and a long run must not outlast it. compose-api limits a run's SLURM job to 30 minutes per 1,000 steps (production:
#: slurm_time_limit_minutes / max_interval_time, capped at 12 h), i.e. 1.8 s per step; the card waits for
#: WAIT_PER_STEP seconds per step on top of the guard's base, which covers the queue.
WAIT_PER_STEP = 2.0


def wait_timeout(steps: float, poll_timeout: float) -> "float | None":
    """How long :func:`run_composite` waits for a run of ``steps`` before giving up on it (``None``: no deadline, when
    the poller's is off). Never less than ``poll_timeout``, and at least ``poll_timeout`` plus
    :data:`WAIT_PER_STEP` per step, so the card does not mark a long run failed while compose-api is still running it."""
    if not poll_timeout or poll_timeout <= 0:
        return None
    return poll_timeout + WAIT_PER_STEP * float(steps)


def checked_steps(value: object) -> float:
    """A run's step count as compose-api takes it (``interval_time``): a positive number, or a 400
    (:class:`ComposeDispatchError`, ``bad-steps``). How long a run may be is compose-api's to say, per caller: up to
    its ``max_interval_time`` for anyone and up to ``max_long_run_interval_time`` with its ``long_run_role``. Its
    400 names the limit and the role, and reaches the person as it is (:func:`_backend_error`)."""
    try:
        steps = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ComposeDispatchError({"error": f"n_steps must be a number, got {value!r}", "reason": "bad-steps"},
                                   400) from None
    if not (math.isfinite(steps) and steps > 0):
        raise ComposeDispatchError({"error": f"n_steps must be a positive number, got {value!r}",
                                    "reason": "bad-steps"}, 400)
    return steps


def _tag(text: str) -> str:
    """``text`` as a compose-api tag (``labels.clean_tags``: 64 characters of letters, digits, `` _.:/+-``)."""
    cleaned = re.sub(r"[^A-Za-z0-9 _.:/+-]", "_", text).strip()[:64]
    return cleaned if cleaned and cleaned[0].isalnum() else f"x{cleaned}"[:64]


def _workspace_tag(ws_root: Path) -> "list[str]":
    """``[workspace-commit:<HEAD>]``, or nothing outside a git checkout. ``+dirty`` follows the commit when the checkout
    has uncommitted changes (:func:`compose_build.changed_paths`: a run exports the working tree, so HEAD alone would
    claim studies that were never committed); 17 + 40 + 6 characters fit compose-api's 64."""
    from vivarium_workbench.lib import compose_build

    head = _head(Path(ws_root))
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        return []
    try:
        dirty = bool(compose_build.changed_paths(Path(ws_root)))
    except Exception:  # noqa: BLE001 - not knowing is "dirty": the record must never overstate what was committed
        dirty = True
    return [f"{WORKSPACE_COMMIT_TAG}{head}{'+dirty' if dirty else ''}"]


def _find_dispatched(session: "ComposeSession", dispatch_tag: str) -> "int | None":
    """The simulation a submission tagged ``dispatch_tag`` created, if compose-api has one (None when it has none
    or cannot be asked)."""
    from compose_api_client.ext import CliError

    for attempt in range(LOOKUP_ATTEMPTS):
        if attempt:
            time.sleep(LOOKUP_INTERVAL)  # the request may still be committing the run it created
        try:
            page = session.simulations(tags=[dispatch_tag], limit=1)
        except CliError:
            continue
        if page.simulations:
            return page.simulations[0].simulation_id
    return None


def _dispatch(session: "ComposeSession", ws_root: Path, composite_id: str, params: dict, steps: float,
              emit_paths: "list[str]", *, tags: "list[str]", description: str,
              pinned: "dict | None" = None, settings: "dict | None" = None,
              refuse_unbuilt: bool = False) -> "tuple[int, dict]":
    """Export, check and submit one composite: ``(simulation id, environment)``. The launch's ``settings`` (in
    ``pinned``, when it had any; a study run, which launches and dispatches in one call, passes them as
    ``settings``) become the document's top-level ``environment``.

    Raises :class:`ComposeDispatchError` for a run that cannot be sent (409 no environment, a class not in it, or with ``refuse_unbuilt`` a HEAD with no ready build (:func:`unbuilt_head`),
    422 a composite that cannot be exported) and for a submission whose answer was lost and whose run cannot be
    found by its dispatch tag (502, ``may_exist``). Other client errors propagate.
    """
    from compose_api_client.ext import NotFoundError, UncertainOutcomeError

    if pinned is None:
        env = resolve_environment(session, ws_root)
        refused = unbuilt_head(ws_root, env) if refuse_unbuilt else None
        if refused is not None:  # a study run (``refuse_unbuilt``) of a HEAD with no ready build: never another commit
            raise ComposeDispatchError(refused, 409)
    else:
        # The launch decided the version (the card's readiness check, in the server): send exactly that one. A checkout
        # that moved since then would export another commit's composite against that commit's version, so it is
        # refused; a version no longer usable fails below (its classes cannot be read), never a quiet default.
        if pinned.get("commit") and _head(ws_root) != pinned["commit"]:
            raise ComposeDispatchError({
                "error": f"the checkout moved since the run was launched (HEAD was {str(pinned['commit'])[:7]}): "
                         "launch it again", "reason": "checkout-moved"}, 409)
        env = {**resolve_environment(session, ws_root, version=False), "version": pinned.get("environment_version")}
        if env["name"] is None and env["version"] is not None:
            if not env.get("own_mash_up"):  # the mash-up, or the checkout's distance from the pin, changed since
                raise ComposeDispatchError({
                    "error": "the environment the run was launched with no longer runs this checkout: launch it again",
                    "reason": "version-changed"}, 409)
            env = _pinned_mash_up(session, ws_root, env, int(env["version"]))
    # compose-api infers the environment from the classes the document names, and the entry's own mash-up (named, or
    # the one the run goes back to when its version cannot run the document) is checked by the same classes: in both,
    # the composite's own top-level sinks (every emitter outside process_bigraph, whether or not a registry entry has
    # its class) are replaced by the study's emitter.
    infers = env["name"] is None or bool(env.get("own_mash_up"))
    try:
        document = export_document(ws_root, composite_id, params, emit_paths, record_own_sinks=infers)
    except ComposeDispatchError:
        raise
    except Exception as e:  # noqa: BLE001 - the export's own reason (an unregistered process) IS the answer
        raise ComposeDispatchError({"error": f"could not export composite {composite_id!r} as a document: {e}",
                                    "reason": "export-failed"}, 422) from e
    if infers:
        document = without_unread_emitters(document)
    document, files = workspace_files(document, ws_root)
    if env["name"] is None:
        problems = manifest_violations(document, None, [])
    else:
        try:
            components = _components(session, env)
        except NotFoundError as e:
            raise ComposeDispatchError({
                "error": f"compose-api has no interface manifest for environment {env['name']!r}, so composite "
                         f"{composite_id!r} cannot be checked against it ({e})",
                "reason": "no-manifest", "environment": env["name"]}, 409) from e
        problems = manifest_violations(document, components, env["module_roots"])
        if problems and env.get("own_mash_up"):
            # Not the version's to run (another entry's classes, say): sent as it would be without that version.
            env = {**env, "name": None, "version": None, "stale": False}
            problems = manifest_violations(document, None, [])
    if problems:
        raise ComposeDispatchError({
            "error": (f"environment {env['name']!r}" if env["name"] else "compose-api")
                     + f" cannot run composite {composite_id!r}: " + "; ".join(problems),
            "reason": "not-in-environment", "violations": problems, "environment": env["name"]}, 409)
    settings = settings or (pinned or {}).get("settings")
    if settings:
        # The launch's settings (lib.run_environment), as the document's top-level ``environment``, beside ``state``:
        # compose-api's runner sets them before the model is imported. A generator's bare state tree is wrapped as
        # ``{"state": ...}`` first, as compose-api's ``load_document`` would wrap it, or the mapping would be read as
        # a node of the state and none applied. Added after workspace_files, so the workbench uploads no file for a
        # value and rewrites none (compose-api replaces a whole name of a file the archive carries, anywhere).
        from viva_core import run_environment

        base = document if "state" in document else {"state": document}
        document = {**base, "environment": run_environment.checked(settings)}
    dispatch_tag = f"{DISPATCH_TAG_PREFIX}{uuid.uuid4().hex}"
    with tempfile.TemporaryDirectory() as td:
        stem = re.sub(r"[^A-Za-z0-9_.-]", "_", composite_id)
        upload = write_upload(Path(td) / f"{stem}.pbg", document, files)
        try:
            experiment = session.submit(upload, environment=env["name"], environment_version=env.get("version"),
                                        interval=steps, tags=[*tags, dispatch_tag, *_workspace_tag(ws_root)],
                                        description=description)
        except UncertainOutcomeError as e:
            # The answer was lost after the request may have arrived: never resubmit, find the run by its tag.
            found = _find_dispatched(session, dispatch_tag)
            if found is None:
                raise ComposeDispatchError({
                    "error": f"compose-api failed while accepting the run, so it may exist: find it on compose-api "
                             f"by tag {dispatch_tag!r} before running again ({e})",
                    "reason": "uncertain", "may_exist": True, "dispatch_tag": dispatch_tag,
                    "reachable": True}, 502) from e
            return found, env
    # compose-api's contract (compose_api/api/routers/simulations.py): the id POST /simulation/run returns as
    # simulation_database_id is the simulation_id every other route takes (_find_dispatched reads the same one back).
    return int(experiment.simulation_database_id), env


def _components(session: "ComposeSession", env: dict) -> list[str]:
    """The class addresses the environment that runs the document provides: the read-back of the version HEAD's
    commit made (``GET …/versions/{n}``, its ``interfaces``) when the run names one, since that commit may add classes
    the default lacks; otherwise the default version's (``GET …/manifest``, which serves only the default). Raises the
    client's ``NotFoundError`` when there is none, and also when the named version has no read-back yet."""
    from compose_api_client.ext import NotFoundError
    from compose_api_client.models import InterfaceManifest

    if env.get("version") is None:
        return [c.address for c in session.environment_manifest(env["name"]).components]
    interfaces = session.environment_version(env["name"], env["version"]).interfaces
    if not hasattr(interfaces, "to_dict"):
        raise NotFoundError(404, f"{env['name']}@{env['version']} has no interface read-back yet")
    return [c.address for c in InterfaceManifest.from_dict(interfaces.to_dict()).components]


def check_environment(ws_root: Path, *, timeout: float = SESSION_TIMEOUT) -> dict:
    """The environment that runs this workspace (:func:`resolve_environment`), asked of compose-api in a session of its
    own whose requests wait at most ``timeout`` seconds. The readiness check (:func:`dispatch_preflight`) and the
    composite card's launch (``ComposeApiRuns.dispatch_composite``) both ask it, so they refuse the same workspaces.
    ``signed_in`` says whether the session's calls carry a credential (:func:`_session`).
    Raises :class:`ComposeDispatchError` (409: a named environment compose-api lacks, or no backend named) and the
    client's ``CliError`` for a call that failed (:func:`_backend_error` reads it)."""
    with _session(timeout=timeout) as session:
        return {**resolve_environment(session, Path(ws_root)), "signed_in": _carries_credential(session)}


def dispatch_preflight(ws_root: Path) -> dict:
    """``/api/remote-dispatch-preflight`` on compose-api: ``{target, dispatch, ok, reason, message, environment?}``,
    ready when a prebuilt environment runs this workspace, or (``reason`` ``inferred``) when compose-api will choose or
    build one (:func:`resolve_environment`), whether or not a registry entry has the workspace's repository; its
    reason when a named environment does not exist. An answer for an entry compose-api builds from source (no image of
    its own) also carries ``head`` and ``build`` (:func:`compose_build.availability`), which draw the Commit and build
    card; it is otherwise the answer it was before that card existed."""
    from compose_api_client.ext import CliError

    out: dict = {"target": "deployment", "dispatch": BACKEND}
    try:
        env = check_environment(Path(ws_root))
    except ComposeDispatchError as e:
        return {**out, **e.body, "ok": False, "message": e.body.get("error")}
    except CliError as e:
        body, _ = _backend_error(e)
        return {**out, **body, "ok": False, "message": body["error"]}
    if env["name"] is None:
        from vivarium_workbench.lib import compose_build

        entry, signed_in = env["entry"], env["signed_in"]
        level = getattr(entry.level, "value", entry.level) if entry else None
        which = (f"compose-api has no prebuilt environment for this workspace (registry entry {entry.id!r}, "
                 f"level {level})" if entry else
                 "No registry entry has this workspace's repository, and none is needed when its composite uses "
                 "registered classes: compose-api admits each class under its own registry entry and runs that "
                 "entry's pinned code, not this checkout")
        return {**out, "ok": True, "reason": "inferred", "environment": None,
                "registry_entry": entry.id if entry else None, "registry_level": level, "signed_in": signed_in,
                **({"head": _head(Path(ws_root)) or None, "build": compose_build.availability(Path(ws_root), env)}
                   if env.get("source") else {}),
                "message": f"{which}. It runs the composite in an environment that covers its classes, or builds "
                           "one from their registry entries' pinned commits: a build needs a signed-in caller"
                           + ("" if signed_in else f" ({_sign_in_advice()})")
                           + ", and later runs reuse it. The checkout is not shipped, so nothing needs pushing."}
    from vivarium_workbench.lib import compose_build

    built = env.get("version")
    ready = {**out, "ok": True, "reason": "environment", "environment": env["name"], "environment_version": built,
             "head": _head(Path(ws_root)) or None, "build": compose_build.availability(Path(ws_root), env)}
    if built is not None:
        return {**ready, "message": f"compose-api runs this workspace in {env['name']}@{built}, the version built "
                                    "from this checkout's commit (HEAD)."}
    head = (ready["head"] or "")[:7]
    note = (f"runs {env['name']}'s default version, not this checkout's commit {head}: 'Commit and build' "
            "makes a version from it" if ready["build"]["available"] else None)
    return {**ready, **({"warnings": [note]} if note else {}),
            "message": f"compose-api runs this workspace in environment {env['name']!r} ({env['image']}): "
                       "its image runs, not this checkout, so nothing needs pushing."}


#: The emitters the engine registers under short names, which compose-api accepts as process-bigraph's own classes.
_EMITTER_SHORT_NAMES = frozenset({"RAMEmitter", "JSONEmitter", "ConsoleEmitter"})


def registry_violations(addresses: "list[str]", entries: "list[Any]") -> list[str]:
    """What compose-api's registry check refuses in ``addresses``, worded as it words it.

    For an environment compose-api infers, a class is admitted only when some entry's module root contains its module
    (``Manifest.entry_for_module``; ``process_bigraph.emitter`` is the one engine root an entry holds, so a class
    elsewhere in ``process_bigraph`` has no entry either) and its address is ``local:<module>.<Class>``.
    ``GET /registry/entries`` carries every root, so that rule can be read before a run is sent. The rest of the
    decision (the entry's level in the environment's own compliance standing, whether it is installed there) depends on
    the environment version the run will use and is left to the service.
    """
    roots = [root for entry in entries for root in (entry.module_roots or [])]
    problems = []
    for address in addresses:
        problem = _form_problem(address)
        if problem:
            problems.append(problem)
            continue
        path = _split_address(address)[1] or ""
        if path in _EMITTER_SHORT_NAMES:
            continue
        module = path.rpartition(".")[0]
        if not module:
            problems.append(f"{address}: short names are ambiguous across packages; use the qualified form "
                            "`local:<module>.<Class>`")
        elif not any(module == root or module.startswith(root + ".") for root in roots):
            problems.append(f"{address}: module `{module}` is not provided by any registered simulator")
    return problems


#: How long a composite's answer is kept (seconds): it costs a build of the composite and a read of the registry, and
#: the card asks on every render.
COMPOSITE_PREFLIGHT_TTL = 60.0
_composite_preflights: "dict[tuple[str, str], tuple[float, dict | None]]" = {}


def composite_preflight(ws_root: Path, composite_id: str) -> "dict | None":
    """What :func:`dispatch_preflight` cannot say for one composite: ``{ok: False, reason: "not-in-environment",
    violations, message}`` when compose-api would refuse its classes before running anything, else None.

    The caller has established that the environment is one compose-api infers and that the caller is signed in (an
    anonymous ``GET /registry/entries`` omits the entries that need a role, so a class under one would read as
    missing). The composite's addresses are read on the workspace's own interpreter (the ``composite_addresses`` worker
    method), as the run exports them. Anything that stops the check (the service or worker cannot be asked, the
    composite does not export) returns None: the workspace-level answer already says why, and a run reports the rest.
    Answers are kept for :data:`COMPOSITE_PREFLIGHT_TTL` seconds.
    """
    from compose_api_client.ext import CliError

    from vivarium_workbench.lib.env_worker_client import EnvWorkerError
    from vivarium_workbench.lib.env_worker_pool import get_pool

    key = (str(Path(ws_root).resolve()), composite_id)
    hit = _composite_preflights.get(key)
    if hit is not None and time.monotonic() - hit[0] < COMPOSITE_PREFLIGHT_TTL:
        return hit[1]
    try:
        reply = get_pool().call(Path(ws_root), "composite_addresses", {"ref": composite_id})
        with _session() as session:
            entries = session.catalog()
    except (EnvWorkerError, CliError, ComposeDispatchError):
        return None  # not kept: the next ask may find the service or worker back
    addresses = reply.get("addresses") if isinstance(reply, dict) else None
    problems = registry_violations(addresses, entries) if isinstance(addresses, list) else []
    answer = ({"ok": False, "reason": "not-in-environment", "violations": problems, "composite": composite_id,
               "message": f"compose-api cannot run composite {composite_id!r}: " + "; ".join(problems)}
              if problems else None)
    _composite_preflights[key] = (time.monotonic(), answer)
    return answer


def unbuilt_head(ws_root: Path, env: dict) -> "dict | None":
    """The refusal of a study run on compose-api whose checkout's HEAD has no ready version where one is made for it:
    ``{error, reason: "no-build-for-head", head}``, or ``None`` when the run may go. ``env`` is
    :func:`resolve_environment`'s answer (``version``: the ready version built from HEAD, or None).

    Refused only where Commit and build makes versions of this workspace (:func:`compose_build.availability`) and the
    run would not run HEAD's commit: no ready version of it, and HEAD is not the commit the registry entry pins (at
    the pin, the entry's own code is HEAD's). A workspace Commit and build does not apply to runs its environment's
    image, as the composite card's ▶ Run does, with the warning :func:`submit` gives."""
    from vivarium_workbench.lib import compose_build

    if env.get("version") is not None or not compose_build.availability(ws_root, env, dirty=False)["available"]:
        return None
    entry = env.get("entry")
    at_pin = head_matches_entry(ws_root, entry) if entry is not None else None
    # At the registry's pin the entry's own code is HEAD's (either route); a source entry that pins nothing is run
    # from its source as resolve_environment decides.
    if at_pin is True or (env.get("source") and entry is not None and at_pin is None):
        return None
    head = _head(ws_root) or ""
    return {"error": f"this checkout's commit {head[:7] or '(none)'} has no ready compose-api build, so the run would "
                     "not run this branch's model: use Commit and build, on the study page or the composite card (or wait "
                     "for the build in progress to be ready), then run again",
            "reason": "no-build-for-head", "head": head or None, "run_target": "deployment"}


def submit(ws_root: Path, body: dict) -> tuple[dict, int]:
    """``POST /simulation/run`` for a study's composite. ``({run_id, phase: "running", backend}, 202)``; 400 for a
    step count that is not a positive number (how many compose-api runs is its to refuse: 409, below), 401 for a first run that needs a signed-in caller, 409 when a named
    environment does not exist, a class is not in its environment, or compose-api refuses the run (its words are
    shown), 422 for a composite that cannot be exported, 502 when compose-api cannot be reached or failed (never
    retried: a retry could submit twice, or start a second environment build; a submission whose answer was lost is
    looked up by its dispatch tag).

    ``environment`` (optional) is the study arm's run settings (``study_spec.arm_run_settings``): checked as
    compose-api's runner checks them (400 ``invalid-environment``) and sent as the document's ``environment``
    (:func:`_dispatch`), as the composite card's are.

    The run names the version built from HEAD's commit, resolved as the composite card's launch resolves it
    (:func:`resolve_environment`, in :func:`_dispatch`'s one resolution). With ``require_head_build`` (a study
    launch: ``study_runs`` sets it; it can only refuse more), where Commit and build makes versions for this
    workspace and HEAD has none ready, the run is refused (409 ``no-build-for-head``, :func:`unbuilt_head`): it would
    otherwise run the registry's pinned commit or the environment's default, not this branch's model. Without it, or
    where Commit and build does not apply, the run goes as released, with its warning."""
    from compose_api_client.ext import CliError

    from viva_core import run_environment
    from vivarium_workbench.lib.study_runs import study_emit_paths

    study = (body.get("study") or "").strip()
    if not study:
        return {"error": "study is required"}, 400
    spec_path = study_spec.study_spec_path(ws_root, study)
    if spec_path is None or not spec_path.is_file():
        return {"error": f"study {study!r} not found"}, 404
    spec = load_spec(spec_path)
    baseline = (spec.get("baseline") or [{}])[0]
    composite_id = (body.get("composite") or baseline.get("composite") or "").strip()
    if not composite_id:
        return {"error": f"study {study!r} declares no baseline composite"}, 400
    params = dict(body["params"] if body.get("params") is not None else (baseline.get("params") or {}))
    n_steps = body.get("n_steps") or params.get("n_steps") or 1
    params.pop("n_steps", None)
    try:
        settings = run_environment.checked(body.get("environment"))
    except run_environment.InvalidEnvironment as e:
        return {"error": str(e), "reason": "invalid-environment"}, 400

    try:
        steps = checked_steps(n_steps)
        with _session() as session:
            simulation_id, env = _dispatch(
                session, ws_root, composite_id, params, steps, study_emit_paths(study_spec.study_dir(ws_root, study)),
                tags=["workbench", _tag(f"study:{study}")],
                description=f"vivarium-workbench: study {study}, {composite_id}", settings=settings,
                refuse_unbuilt=bool(body.get("require_head_build")))
    except ComposeDispatchError as e:
        return e.body, e.status
    except CliError as e:
        if _is_refusal(e):
            return {"error": f"compose-api refused the run: {_refusal_text(e)}", "reason": "refused", "reachable": True}, 409
        return _backend_error(e)
    run_id = run_id_of(simulation_id)
    _record_pending(ws_root, study, composite_id, run_id, _named_base(), _declared_generations(params))
    out = {"run_id": run_id, "phase": "running", "backend": BACKEND, "environment": env["name"],
           "environment_version": env.get("version")}
    if env["stale"]:
        out["manifest_warning"] = (f"compose-api's interface manifest for {env['name']!r} was read from another image "
                                   "than the one it runs, so the class check may be out of date")
    if env.get("version") is None and head_matches_entry(ws_root, env["entry"]) is False:
        where = (f"the environment's image ({env['image']})" if env["image"]
                 else "the environment compose-api has for that commit")
        out["warning"] = (f"this checkout's HEAD is not commit {env['entry'].commit} that compose-api's registry pins "
                          f"for {env['entry'].id}: the run uses {where}, not this checkout")
    return out, 202


#: How long the card's runner keeps reading a sent run through the client's credential store when that store keeps
#: refusing (``StorageError``): a session another process holds (a renewal holds it across its Auth0 round trip, and
#: the client waits 30 s for it), or a locked keychain. Consecutive refusals only; the run's own deadline still applies.
STORE_RETRY_SECONDS = 600.0
#: The first wait between those retries, doubled after each refusal up to :data:`STORE_RETRY_MAX_DELAY`.
STORE_RETRY_FIRST_DELAY = 1.0
STORE_RETRY_MAX_DELAY = 30.0
#: How long a run that was cancelled or hit its time limit is waited on for its ``results`` dataset to be listed, and how
#: often it is asked again. Its runner writes the results on SIGTERM as the job ends, and compose-api can list the
#: dataset after the status says the run stopped: 55.3 s (simulations 12970 and 12971), 40 s (12972, BioGears) and 0.04 s
#: (12973) after the stop in production on 28-29 Nov 2026. The cause of the delay is not measured.
STOPPED_RESULTS_WAIT_SECONDS = 150.0
STOPPED_RESULTS_POLL_SECONDS = 5.0
#: The stops a runner answers by writing its results (compose-api's job passes SIGTERM on: a cancel, the time limit).
#: A run killed outright (out of memory) or failed has no such write to wait for.
_STOP_WRITES_RESULTS = frozenset({"cancelled", "timeout"})


def _through_store_failures(call: "Callable[[], Any]", *, label: str, ends_at: "float | None" = None) -> Any:
    """``call()``, retried while the client's credential store refuses it (``StorageError``), with backoff, until it
    succeeds or the refusals have gone on for :data:`STORE_RETRY_SECONDS` (counted from the first, however long each
    refusal took: the client waits 30 s for a held session before refusing) or reach ``ends_at`` (``time.monotonic``);
    then the last refusal is raised. One call to this is one streak: its caller's next call starts a new one."""
    from compose_api_client.ext import StorageError

    first: "float | None" = None
    delay = STORE_RETRY_FIRST_DELAY
    while True:
        try:
            return call()
        except StorageError as e:
            now = time.monotonic()
            if first is None:
                first = now
            stop_at = first + STORE_RETRY_SECONDS if ends_at is None else min(first + STORE_RETRY_SECONDS, ends_at)
            if now >= stop_at:
                raise
            print(f"  {label}: the compose-api credential store refused ({e}); retrying in {delay:.0f}s", flush=True)
            time.sleep(min(delay, max(0.0, stop_at - now)))
            delay = min(delay * 2, STORE_RETRY_MAX_DELAY)


def _partial_results(session: "ComposeSession", simulation_id: int, archive: Path) -> "Path | None":
    """A stopped run's results up to its last snapshot, written to ``archive`` in the shape :func:`land_composite_results`
    reads, or None when it kept none. compose-api (0.7.108) keeps no ``results.zip`` for a run that did not complete,
    but its runner writes the results file every few minutes and on SIGTERM and announces it as a ``results``
    dataset. Nothing marks that file as partial: the run's status does."""
    run_id = run_id_of(simulation_id)
    page = _through_store_failures(lambda: session.datasets(simulation_id=simulation_id, kind="results"),
                                   label=f"listing {run_id}'s results")
    files = [d for d in page.datasets if d.path.endswith(".pber")]
    if not files:
        return None
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for d in files:
            content = _through_store_failures(lambda d=d: session.dataset_content(d.id),
                                              label=f"downloading {run_id}'s {d.path}")
            z.writestr(PurePosixPath(d.path).name, content)
    return archive


def _stopped_results(session: "ComposeSession", simulation_id: int, archive: Path, *, status: str,
                     ends_at: "float | None") -> "Path | None":
    """:func:`_partial_results` for a run that has just stopped. One that was cancelled or timed out is asked again every
    :data:`STOPPED_RESULTS_POLL_SECONDS` while it finds none, for up to :data:`STOPPED_RESULTS_WAIT_SECONDS` (and not
    past ``ends_at``, the run's own deadline), because compose-api can list its results after it reports the run
    stopped. Any other stop is asked once. A run cancelled while still queued wrote nothing and waits the bound out."""
    run_id = run_id_of(simulation_id)
    first = time.monotonic()
    while True:
        found = _partial_results(session, simulation_id, archive)
        if found is not None or status not in _STOP_WRITES_RESULTS:
            return found
        stop_at = first + STOPPED_RESULTS_WAIT_SECONDS if ends_at is None else min(
            first + STOPPED_RESULTS_WAIT_SECONDS, ends_at)
        left = stop_at - time.monotonic()
        if left <= 0:
            return None
        print(f"  {run_id}: no results listed yet; asking again in {STOPPED_RESULTS_POLL_SECONDS:.0f}s", flush=True)
        time.sleep(min(STOPPED_RESULTS_POLL_SECONDS, left))


def run_composite(ws_root: Path, composite_id: str, *, dest: Path, n_steps: float, overrides: "dict | None",
                  emit_paths: "list[str] | None", poll_interval: float, poll_timeout: float,
                  pinned: "dict | None" = None) -> Path:
    """The Composites-tab remote run on compose-api (``ComposeApiRuns.run_composite``): dispatch the composite,
    wait for it, and save its results archive in ``dest``. Raises ``RuntimeError`` naming why a run could not be
    sent or did not complete, and ``TimeoutError`` past ``poll_timeout`` (the run may still be going). Once the run
    is sent, a credential store that keeps refusing is retried (:func:`_through_store_failures`); if it never yields,
    the error names the run on compose-api, which may finish it all the same. ``pinned`` (the launch's
    ``{environment_version, commit}``) fixes the version sent, and its ``settings``, when it has any, the document's
    (:func:`_dispatch`)."""
    from compose_api_client.ext import CliError

    run_id = None
    try:
        steps = checked_steps(n_steps)
        with _session() as session:
            simulation_id, env = _dispatch(
                session, Path(ws_root), composite_id, dict(overrides or {}), steps, list(emit_paths or []),
                tags=["workbench", _tag(f"composite:{composite_id}")],
                description=f"vivarium-workbench: composite {composite_id}", pinned=pinned)
            run_id = run_id_of(simulation_id)
            record_submitted(Path(dest), run_id)
            print(f"Submitted to compose-api ({env['name'] or 'environment chosen by compose-api'}). Run id: {run_id}",
                  flush=True)
            deadline = wait_timeout(steps, poll_timeout)
            ends_at = None if deadline is None else time.monotonic() + deadline
            # The client's own wait (``ComposeSession.wait``) in the open: the same status polls, but each one through
            # _through_store_failures, so a store that refuses for a while does not end the wait, and a poll that
            # succeeds ends a streak of refusals.
            last = None
            while True:
                state = _through_store_failures(lambda: session.status(simulation_id),
                                                label=f"waiting for {run_id}", ends_at=ends_at)
                if last is None or state.status != last.status:
                    print(f"  status: {state.status}", flush=True)
                last = state
                if state.terminal:
                    break
                if ends_at is not None and time.monotonic() >= ends_at:
                    raise TimeoutError(f"compose-api run {run_id} did not finish within {deadline:.0f}s; it may "
                                       "still be running there")
                time.sleep(poll_interval)
            Path(dest).mkdir(parents=True, exist_ok=True)
            if not state.ok:
                error = state.record.error_message if state.record is not None else None
                detail = f": {error}" if isinstance(error, str) and error else ""
                ended = f"compose-api run {run_id} ended {state.status}{detail}"
                try:
                    archive = _stopped_results(session, simulation_id, Path(dest) / f"{run_id}{ARCHIVE_SUFFIX}",
                                               status=state.status, ends_at=ends_at)
                except CliError as e:
                    # The run has ended: its status, not the backend's error, is the reason (and it may not finish).
                    raise RuntimeError(f"{ended}; its results so far could not be read: "
                                       f"{_backend_error(e)[0]['error']}") from e
                if archive is None:
                    raise RuntimeError(ended)
                raise RemoteRunStopped(f"compose-api run {run_id} stopped ({state.status}{detail})",
                                       status=state.status, archive=archive)
            return _through_store_failures(
                lambda: session.download(simulation_id, Path(dest) / f"{run_id}{ARCHIVE_SUFFIX}"),
                label=f"downloading {run_id}")
    except ComposeDispatchError as e:
        raise RuntimeError(str(e.body.get("error"))) from e
    except CliError as e:
        if _is_refusal(e):
            raise RuntimeError(f"compose-api refused the run: {_refusal_text(e)}") from e
        reason = str(_backend_error(e)[0]["error"])
        if run_id is not None:
            reason += f" (the run was sent: it is {run_id} on compose-api, which may finish it all the same)"
        raise RuntimeError(reason) from e


def land(ws_root: Path, body: dict) -> tuple[dict, int]:
    """Land a finished run's results as a study run: ``({run_id}, 200)``, the shape the legacy route answers.

    A run that stopped (cancelled, timed out, out of memory, failed) lands its results up to the last snapshot
    (:func:`_partial_results`), is recorded with the stop's status and answers ``partial: true`` with it.

    409 for a run that has not finished, or stopped and kept nothing (nothing is landed), 404 when compose-api does
    not know it, 422 for
    an archive that is not one emitter's history, 502 when compose-api cannot be reached. Provenance is the
    backend's record of the run (its simulation, image and the registry entry's commit), never the checkout.

    A run that lists a parquet store (a batch run) is copied file by file instead (:func:`_land_store`): until the
    copy is complete the answer is ``({landing: true, files, files_done, bytes, bytes_done}, 202)``, and the same
    request asked again carries it on.
    """
    from compose_api_client.ext import CliError, NotFoundError

    from vivarium_workbench.lib import composite_runs as cr
    from vivarium_workbench.lib import remote_run_store_landing as store
    from vivarium_workbench.lib.remote_run_landing import land_composite_results

    study = (body.get("study") or "").strip()
    run_id = str(body.get("simulation_id") or body.get("run_id") or "").strip()
    if not study or not is_run_id(run_id):
        return {"error": "study and a compose-api run id are required"}, 400
    spec_path = study_spec.study_spec_path(ws_root, study)
    if spec_path is None or not spec_path.is_file():
        return {"error": f"study {study!r} not found"}, 404
    baseline = (load_spec(spec_path).get("baseline") or [{}])[0]
    spec_id = baseline.get("composite") or study
    simulation_id = simulation_id_of(run_id)

    db_file = study_spec.study_dir(ws_root, study) / "runs.db"
    if (already := _landed_as(db_file, run_id)) is not None:
        _settle_pending(ws_root, db_file, run_id)
        return {"run_id": already, "already_landed": True}, 200

    try:
        with _session() as session:
            state = session.status(simulation_id)
            if not state.terminal:
                return {"error": f"run {run_id!r} is {state.status}; it has not finished",
                        "phase": _phase(state.status), "run_id": run_id}, 409
            if (plan := store.plan_store(store.list_run_files(session, simulation_id), ok=state.ok)) is not None:
                return _land_store(session, ws_root, study, run_id, spec_id, state, plan)
            with tempfile.TemporaryDirectory() as td:
                archive = Path(td) / "results.zip"
                if state.ok:
                    archive.write_bytes(session.results(simulation_id))
                elif _partial_results(session, simulation_id, archive) is None:
                    return {"error": f"run {run_id!r} is {state.status} and kept no results to land",
                            "phase": _phase(state.status), "run_id": run_id}, 409
                provenance, image, built, workspace = _provenance(session, simulation_id, run_id, state)
                if not zipfile.is_zipfile(archive):
                    return {"error": f"simulation {simulation_id} served something other than a results archive",
                            "run_id": run_id}, 422
                landed = cr.generate_run_id(spec_id, params=provenance)
                # step 1c: where the run went, kept out of the id's hash (added after it is derived)
                provenance["remote"] = _remote_record("compose-api", run_id, _named_base())
                try:
                    n_steps = land_composite_results(archive, db_file, landed, emitter=STUDY_EMITTER)
                except ValueError as e:
                    return {"error": f"simulation {simulation_id}'s results cannot be landed: {e}",
                            "run_id": run_id}, 422
    except ComposeDispatchError as e:
        return {**e.body, "run_id": run_id}, e.status
    except store.StoreLandingError as e:
        return {"error": f"simulation {simulation_id}'s results cannot be landed: {e}", "run_id": run_id}, e.status
    except NotFoundError as e:
        return {"error": str(e), "run_id": run_id}, 404
    except CliError as e:
        return {**_backend_error(e)[0], "run_id": run_id}, _backend_error(e)[1]

    _record_landed(ws_root, db_file, spec_id=spec_id, run_id=run_id, landed=landed, provenance=provenance,
                   image=image, built=built, workspace=workspace, n_steps=n_steps, state=state, emitter="sqlite")
    return _landed_answer(landed, state), 200


def _landed_as(db_file: Path, run_id: str) -> "str | None":
    """The local run id compose run ``run_id`` is landed as in this study, or None. Landing is idempotent: a run is
    landed once per study, and asking again answers that landing."""
    from vivarium_workbench.lib import composite_runs as cr

    if not db_file.is_file():
        return None
    conn = cr.connect(db_file)
    try:
        found = conn.execute(
            "SELECT run_id FROM runs_meta WHERE json_extract(params_json, '$.compose.run_id') = ?",
            (run_id,)).fetchone()
    finally:
        conn.close()
    return found[0] if found is not None else None


def _landed_answer(landed: str, state: Any) -> dict:
    return {"run_id": landed} if state.ok else {"run_id": landed, "partial": True, "status": state.status}


def _record_landed(ws_root: Path, db_file: Path, *, spec_id: str, run_id: str, landed: str, provenance: dict,
                   image: "str | None", built: "tuple[str, str] | None", n_steps: int, state: Any, emitter: str,
                   label: str = "", workspace: "str | None" = None) -> None:
    """Record a landed compose run in the study's run store, replacing its pending row. When the record fails, the
    history rows landed for it go too."""
    from vivarium_workbench.lib import composite_runs as cr

    manifest = cr.build_run_manifest(
        spec_id=spec_id, params=provenance, n_steps=n_steps, emitter=emitter, emit_paths=[], runtime={},
        origin="remote", study=None, generation_id=None, ws_root=None)
    stamp_manifest(manifest, image, built, workspace)
    conn = cr.connect(db_file)
    try:
        try:
            cr.save_metadata(conn, spec_id=spec_id, run_id=landed, params=provenance,
                             label=f"Remote run ({_deployment_name()})" + (f", {label}" if label else ""),
                             started_at=time.time(), n_steps=n_steps, workspace=ws_root, manifest=manifest)
            cr.complete_metadata(conn, run_id=landed, n_steps=n_steps, status="completed" if state.ok
                                 else "cancelled" if state.status == "cancelled" else "failed", workspace=ws_root)
        except Exception:
            # No history rows without the run they belong to, and no half-written row to answer "already landed".
            with conn:
                cr.ensure_history_table(conn)
                conn.execute("DELETE FROM history WHERE simulation_id = ?", (landed,))
            cr.delete_run(conn, run_id=landed, workspace=ws_root)
            raise
    finally:
        conn.close()
    _settle_pending(ws_root, db_file, run_id)


def _settle_pending(ws_root: Path, db_file: Path, run_id: str) -> None:
    """Remove the Runs-tab placeholder of a run that is landed. A stop after the landing was recorded can leave it
    behind, so asking again settles it."""
    from vivarium_workbench.lib import composite_runs as cr

    pending = f"remote-pending-{run_id}"
    conn = cr.connect(db_file)
    try:
        if conn.execute("SELECT 1 FROM runs_meta WHERE run_id = ?", (pending,)).fetchone() is not None:
            cr.delete_run(conn, run_id=pending, workspace=ws_root)
    finally:
        conn.close()


def _land_store(session: "ComposeSession", ws_root: Path, study: str, run_id: str, spec_id: str, state: Any,
                plan: Any) -> "tuple[dict, int]":
    """Copy a run's parquet store into ``<study>/parquet-runs/<landed run>/`` and record it
    (:mod:`remote_run_store_landing`). The folder name is the run's id, so the Runs table shows one row for it. The
    files are staged under ``.pbg/`` and the folder moves into the study only when every file is there."""
    from viva_core.workspace_paths import WorkspacePaths

    from vivarium_workbench.lib import composite_runs as cr
    from vivarium_workbench.lib import remote_run_landing
    from vivarium_workbench.lib import remote_run_store_landing as store

    study_dir = study_spec.study_dir(ws_root, study)
    db_file = study_dir / "runs.db"
    stage = WorkspacePaths.load(ws_root).pbg / "landing" / study / run_id
    parquet_runs = study_dir / "parquet-runs"

    def progress(files_done: int, bytes_done: int) -> "tuple[dict, int]":
        return {"landing": True, "run_id": run_id, "files": len(plan.files), "files_done": files_done,
                "bytes": plan.bytes, "bytes_done": bytes_done}, 202

    lock = store.lock_for(stage)
    if not lock.acquire(blocking=False):
        return progress(*store.staged(stage, plan))
    try:
        if (already := _landed_as(db_file, run_id)) is not None:
            _settle_pending(ws_root, db_file, run_id)
            return {"run_id": already, "already_landed": True}, 200
        # A try that stopped after the folder moved, and before the run was recorded, left it in the study: it is
        # checked against the run's files like any other, and what is missing is fetched.
        folder = store.moved_folder(parquet_runs, run_id) or stage
        files_done, bytes_done = store.fetch(session, plan, folder, seconds=store.SLICE_SECONDS)
        if files_done < len(plan.files):
            return progress(files_done, bytes_done)
        found = store.read_store(folder, complete=state.ok)
        provenance, image, built, workspace = _provenance(session, simulation_id_of(run_id), run_id, state)
        provenance["compose"].update(found.batch)
        if left_out := [*plan.not_copied, *found.unreadable]:
            provenance["compose"]["not_copied"] = left_out
        # The name an earlier try chose stays the name: one folder and one row for a run, however often it stopped.
        landed = store.chosen_name(folder) or cr.generate_run_id(spec_id, params=provenance)
        dest = parquet_runs / landed
        provenance["remote"] = _remote_record("compose-api", run_id, _named_base())
        provenance["store_path"] = str(dest)
        store.write_marker(folder, run_id, landed)
        if (states := store.emitter_states(folder)) is not None:
            with tempfile.TemporaryDirectory() as td:
                archive = Path(td) / "results.zip"
                with zipfile.ZipFile(archive, "w") as z:
                    z.write(states, states.name)
                try:
                    remote_run_landing.land_composite_results(archive, db_file, landed, emitter=STUDY_EMITTER)
                except ValueError as e:
                    provenance["compose"]["history_error"] = str(e)
        if folder != dest:
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(folder, dest)
        try:
            _record_landed(ws_root, db_file, spec_id=spec_id, run_id=run_id, landed=landed, provenance=provenance,
                           image=image, built=built, workspace=workspace, n_steps=found.rows, state=state, emitter="parquet",
                           label=store.seed_label(found.seeds))
        except Exception:
            if folder != dest and _landed_as(db_file, run_id) is None:
                os.replace(dest, folder)  # nothing was recorded: keep the files out of sight for the next try
            raise
    finally:
        lock.release()
    answer = _landed_answer(landed, state)
    if left_out:
        answer["not_copied"] = left_out
    return answer, 200


def _provenance(session: "ComposeSession", simulation_id: int, run_id: str,
                state: Any) -> "tuple[dict, str | None, tuple[str, str] | None, str | None]":
    """compose-api's record of one finished run, ``(provenance, image, built)``: the simulation, the environment
    version it ran in, that version's image and the SLURM job, under ``compose`` (the deployment is ``source``); and
    ``(owner/repo, commit)`` the version says it was built from when "Commit and build" registered it
    (``compose_build.built_from``, its note; written only after the image's revision label was checked), and the
    checkout's commit the run was launched from (its ``workspace-commit:`` tag, :data:`WORKSPACE_COMMIT_TAG`; None for
    a run launched before the tag). Both are kept out of the provenance dict: a study run's id is derived from its
    params."""
    from vivarium_workbench.lib import compose_build

    detail = session.simulation(simulation_id)
    version = _version_of(detail)
    image, note = _image_of(session, version, _text(detail.simulator))
    return {
        "source": _deployment_name(), "backend": BACKEND,
        "compose": {"run_id": run_id, "simulation_id": simulation_id,
                    "experiment_id": detail.experiment_id, "image": image,
                    "environment_version": f"{version[0]}@{version[1]}" if version else None,
                    "slurm_job_id": state.slurm_job},
    }, image, compose_build.built_from(note), _launched_from(detail)


def _launched_from(detail: Any) -> "str | None":
    """The commit in a run's ``workspace-commit:`` tag, None when it has none (``tags`` may be unset)."""
    tags = getattr(detail, "tags", None)
    for tag in tags if isinstance(tags, list) else []:
        if isinstance(tag, str) and tag.startswith(WORKSPACE_COMMIT_TAG):
            return tag[len(WORKSPACE_COMMIT_TAG):] or None
    return None


def stamp_manifest(manifest: dict, image: "str | None", built: "tuple[str, str] | None" = None,
                   workspace: "str | None" = None) -> None:
    """The code that ran is the image's, named by its digest; the checkout is not what ran, so ``code_version`` and
    the primary ``environments`` entry carry none of its identity (``image`` is None until the run is landed). When the
    version was built from a commit by "Commit and build" (``built``: ``(owner/repo, commit)``), that commit is
    what ran, so it is ``git_sha`` (with its repository as ``remote_url``), as the SMS path records an image's installed
    commit; the Runs table's Source column shows it. ``workspace`` (the checkout's commit the run was launched from, with ``+dirty`` after it when
    the tree had uncommitted changes: :func:`_launched_from`), when the code that ran is another's (a commit that changed
    content only is run by the version built before it; at the registry's pin no commit is known), is kept as
    ``workspace_git_sha``, and ``workspace_git_dirty`` when it was dirty. The manifest's ``env`` fingerprint is left as launched: it is the
    local environment a re-run is compared against (``rerun``'s ``env_id`` drift check), not a claim about what ran."""
    sha, url = (built[1], f"https://github.com/{built[0]}") if built else (None, None)
    manifest["code_version"] = {"git_sha": sha, "package": None, "repo": None, "remote_url": url, "image": image}
    launched, dirty = (workspace or "").removesuffix("+dirty"), bool(workspace) and workspace.endswith("+dirty")
    if launched and launched != sha:
        # the checkout's commit the run was launched from (its studies and investigations), when the code that ran is
        # another's (a version built from an earlier commit, or the registry's pin): the pair is the run's record;
        # absent when they are one. ``workspace_git_dirty``: the checkout had uncommitted changes, which it also used
        manifest["code_version"]["workspace_git_sha"] = launched
    if launched and dirty:
        manifest["code_version"]["workspace_git_dirty"] = True
    manifest["environments"] = [
        {**e, "repo": None, "commit": None, "remote_url": None, "lockfile_hash": None} if e.get("role") == "primary" else e
        for e in manifest.get("environments") or []]


def record_provenance(conn: Any, run_id: str, archive: Path) -> None:
    """Complete the manifest of a Composites-tab run with compose-api's record of the run whose results ``archive``
    is (:func:`run_composite`'s), as :func:`land` does for a study run. A run's params stay the composite's inputs,
    which a re-run sends back, so the record is ``manifest["compose"]``, not the params. Any other archive: nothing."""
    name = archive.name.removesuffix(ARCHIVE_SUFFIX)
    if name == archive.name or not is_run_id(name):
        return
    simulation_id = simulation_id_of(name)
    with _session() as session:
        provenance, image, built, workspace = _provenance(session, simulation_id, name, session.status(simulation_id))
    row = conn.execute("SELECT manifest_json FROM runs_meta WHERE run_id = ?", (run_id,)).fetchone()
    if row is None or not row[0]:
        return
    manifest = json.loads(row[0])
    manifest["compose"] = provenance["compose"]
    stamp_manifest(manifest, image, built, workspace)
    conn.execute("UPDATE runs_meta SET manifest_json = ? WHERE run_id = ?", (json.dumps(manifest), run_id))
    conn.commit()


def _version_of(detail: Any) -> "tuple[str, int] | None":
    """The ``(environment, number)`` a run ran in, from its own record; None for a run from before versions (the
    client's field is ``None | Unset | VersionRef``)."""
    v = detail.environment_version
    return (v.environment, v.number) if hasattr(v, "environment") and hasattr(v, "number") else None


def _image_of(session: "ComposeSession", version: "tuple[str, int] | None",
              simulator: "str | None") -> "tuple[str | None, str | None]":
    """The image a run ran in. The run's own environment version names it exactly (a prebuilt version's image, by
    digest; a composed version has none): the environment's current listing cannot, because its default version
    moves. A run from before versions has no version; its ``simulator`` is a prebuilt simulator's NAME when the
    deployment lists its image (``simulations._simulator_label``), else the image itself, and the name resolves to
    the image through ``GET /registry/environments``. ``(image, note)``: the version's ``note`` too (None without a
    version), which says the commit a version "Commit and build" registered was built from."""
    if version is not None:
        from compose_api_client.ext import NotFoundError

        try:
            record = session.environment_version(*version)
        except NotFoundError:
            return None, None  # the version's record is gone; its label is still the run's provenance
        return _text(record.image), _text(record.note)
    if simulator is None:
        return None, None
    env = next((e for e in session.environments() if e.simulator == simulator and e.image), None)
    return (env.image if env is not None else simulator), None


def _named_base() -> str:
    from vivarium_workbench.lib.backend_config import explicit_backend_base_url

    return explicit_backend_base_url() or ""


def _remote_record(kind: str, remote_id: Any, base_url: str) -> dict:
    """``params["remote"]`` for a run of this backend (lazy import: lib.backends imports this module)."""
    from vivarium_workbench.lib.backends.records import remote_record

    return remote_record(kind, remote_id, base_url)


def _declared_generations(params: Any) -> "int | None":
    """How many generations a run declares: ``n_seeds`` (absent means 1) times ``n_generations`` (study_runs' declared
    scale). ``None`` when ``n_generations`` is not a positive whole number: a composite without generations has no
    total to count towards."""
    def whole(v: Any) -> "int | None":
        return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None

    p = params if isinstance(params, dict) else {}
    gens = whole(p.get("n_generations"))
    if gens is None:
        return None
    seeds = whole(p.get("n_seeds")) if p.get("n_seeds") is not None else 1
    return gens * (seeds or 1)


def _record_pending(ws_root: Path, study: str, spec_id: str, run_id: str, base_url: str,
                    n_generations: "int | None" = None) -> None:
    """A Runs-tab placeholder from the moment compose-api accepted the run (best-effort: a visibility row must
    never fail an already-dispatched run). Same id scheme as the other routes, so landing can replace it."""
    try:
        from vivarium_workbench.lib import composite_runs as cr

        deployment = _deployment_name()
        conn = cr.connect(study_spec.study_dir(ws_root, study) / "runs.db")
        try:
            cr.save_metadata(
                conn, spec_id=spec_id, run_id=f"remote-pending-{run_id}",
                params={"source": deployment, "simulation_id": run_id, "backend": BACKEND,
                        "remote": _remote_record("compose-api", run_id, base_url),
                        # what the dispatch asked for: the progress bar's total, a fact rather than a guess
                        **({"n_generations": n_generations} if n_generations else {})},
                label=f"Remote dispatch ({deployment}) — in progress",
                started_at=time.time(), n_steps=0, workspace=ws_root,
            )
        finally:
            conn.close()
        # The runs index is cached for 15 s: a page that redraws its table the moment the dispatch returns (the study
        # page does) would be handed the list from before this row existed, and nothing would redraw it again.
        from vivarium_workbench.lib import simulations_index

        simulations_index.clear_build_cache()
    except Exception:  # noqa: BLE001
        pass


# "submitting" is everything before a run has a SLURM job (compose-api's requested, preparing, submitting), and compose-api
# ends that itself: its submission worker resumes a run after a restart and fails one it cannot send, with a reason
# (compose-api's docs/plan-durable-submission.md). Before compose-api 0.7.9 a lost submission stayed there for good (compose-api#238).
def _phase(raw: str) -> str:
    raw = str(raw or "").lower()
    return ("done" if raw in _TERMINAL_OK else "failed" if raw in _TERMINAL_BAD
            else "queued" if raw in _QUEUED else "running")


def status(run_id: str) -> tuple[dict, int]:
    """``GET /results/simulation/status`` in the ``remote_run_status`` shape (``submitting`` while compose-api
    has not created the SLURM job yet)."""
    return _status(run_id, with_detail=False)


def _status(run_id: str, *, with_detail: bool) -> tuple[dict, int]:
    from compose_api_client.ext import CliError, NotFoundError

    detail: "dict | None" = None
    try:
        with _session() as session:
            state = session.status(simulation_id_of(run_id))
            if state.status == "submitting":
                # The status route answers 404 both before SLURM has the job and for no such simulation (the client
                # reads either as "submitting"); the simulation itself tells them apart.
                session.simulation(simulation_id_of(run_id))
            elif with_detail:
                detail = _run_detail(session, simulation_id_of(run_id), _phase(state.status))
    except ComposeDispatchError as e:
        return {**e.body, "phase": "error", "run_id": run_id}, e.status
    except NotFoundError as e:
        return {"phase": "not_found", "error": str(e), "run_id": run_id}, 404
    except CliError as e:
        body, code = _backend_error(e)
        return {**body, "run_id": run_id}, code
    error = state.record.error_message if state.record is not None and state.record.error_message else None
    body = {"kind": "run", "phase": _phase(state.status), "raw_status": state.status,
            "error": error if isinstance(error, str) else None, "run_id": run_id}
    if detail is not None:
        body["detail"] = detail
    return body, 200


#: What the bar reads of a run's events: compose-api's server-side ``event`` filter keeps each answer to a handful.
_EVENT_PAGE = 500


class _Seen:
    """What the events of one run have shown so far. Derived entirely from the run's events, so losing it (a restart,
    the cache's bound) only costs a re-read from the first event."""

    def __init__(self) -> None:
        self.after: "dict[str, int | None]" = {"job.start": None, "span.start": None, "span.end": None, "job.end": None,
                                               "run.end": None}
        self.updates = 0                                           # run.end events: one per ~30 s slice of the run
        self.job_start: "str | None" = None
        self.job_end: "str | None" = None
        self.generation_spans: "dict[str, list[str | None]]" = {}  # span id -> [start ts, end ts]
        self.latest_ts: "float | None" = None                      # the newest timestamp any of these events carried
        self.lock = threading.Lock()                               # one read of this run at a time: counts are not idempotent


_SEEN: "dict[int, _Seen]" = {}
_SEEN_MAX = 64
_SEEN_LOCK = threading.Lock()


def _read_events(session: Any, simulation_id: int, seen: _Seen, name: str, apply: "Callable[[Any], None]") -> None:
    """Hand every event called ``name`` that arrived since the last read to ``apply``, page by page. A page is applied
    BEFORE the cursor moves past it, so a later page that fails leaves the read to resume where it stopped."""
    while True:
        page = session.events(simulation_id, after=seen.after[name], limit=_EVENT_PAGE, event=name)
        for ev in page.events:
            apply(ev)
        last = page.events[-1].cursor if page.events and isinstance(page.events[-1].cursor, int) else None
        nxt = page.next_cursor if page.next_cursor is not None else last
        if nxt is not None:
            seen.after[name] = nxt
        if page.next_cursor is None or not page.events:
            return


def _event_payload(ev: Any) -> dict:
    """An event's payload as a dict: the compose client gives a model object (``to_dict``), a test a plain dict."""
    payload = getattr(ev, "payload", None)
    if isinstance(payload, dict):
        return payload
    to_dict = getattr(payload, "to_dict", None)
    out = to_dict() if callable(to_dict) else {}
    return out if isinstance(out, dict) else {}


def _parse_ts(ts: "str | None") -> "float | None":
    if not isinstance(ts, str):
        return None
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _run_detail(session: Any, simulation_id: int, phase: str, now: "float | None" = None) -> "dict | None":
    """How far a run has got, from its own events: when its job started, how many generation spans have begun and
    ended, and, for the one running, how long the finished ones took. The simulated clock is not used: a run that
    divides reports two (one restarting each generation, one counting on). ``None`` when the events cannot be read
    (the phase alone still answers; progress must never fail a poll).

    ``settled`` says the events agree with the phase: a finished run whose ``job.end`` or last ``span.end`` has not
    been ingested yet (the service keeps reading a run's last events for a while after it ends) is not settled, and
    the page asks again. A finished run with no ``job.end`` ever (killed outright) is timed to its last event, not to
    the clock, so its elapsed does not keep growing."""
    from compose_api_client.ext import CliError

    with _SEEN_LOCK:
        seen = _SEEN.get(simulation_id)
        if seen is None:
            if len(_SEEN) >= _SEEN_MAX:
                _SEEN.pop(next(iter(_SEEN)))
            seen = _SEEN[simulation_id] = _Seen()

    def note(ts: "str | None") -> None:
        t = _parse_ts(ts)
        if t is not None and (seen.latest_ts is None or t > seen.latest_ts):
            seen.latest_ts = t

    def on_job_start(ev: Any) -> None:
        seen.job_start = seen.job_start or ev.ts
        note(ev.ts)

    def on_job_end(ev: Any) -> None:
        seen.job_end = seen.job_end or ev.ts
        note(ev.ts)

    def on_update(ev: Any) -> None:
        seen.updates += 1
        note(ev.ts)

    def on_span(kind: int) -> "Callable[[Any], None]":
        def apply(ev: Any) -> None:
            note(ev.ts)
            span_id = ev.span_id if isinstance(ev.span_id, str) and ev.span_id else None
            if span_id is None or _event_payload(ev).get("name") != "generation":
                return
            seen.generation_spans.setdefault(span_id, [None, None])[kind] = ev.ts
        return apply

    over = phase in ("done", "failed")
    try:
        # Two polls of one run (two tabs, two people) must not both count the same events from the same cursor.
        with seen.lock:
            _read_events(session, simulation_id, seen, "job.start", on_job_start)
            _read_events(session, simulation_id, seen, "span.start", on_span(0))
            _read_events(session, simulation_id, seen, "span.end", on_span(1))
            _read_events(session, simulation_id, seen, "run.end", on_update)
            if over:
                _read_events(session, simulation_id, seen, "job.end", on_job_end)
            snapshot_updates = seen.updates
            # snapshot every shared field the derivation below reads, while still holding the lock:
            # the derivation runs outside the lock (and outside the try), so reading seen.* there could
            # race a concurrent poll's on_span() mutating generation_spans (dict-changed-size RuntimeError).
            snap_job_start = seen.job_start
            snap_job_end = seen.job_end
            snap_latest_ts = seen.latest_ts
            snap_spans = {sid: list(ends) for sid, ends in seen.generation_spans.items()}
    except CliError as e:
        log.debug("progress detail for simulation %s: %s", simulation_id, e)
        return None
    except Exception:  # noqa: BLE001 - progress must never fail a poll, whatever the events held
        log.warning("progress detail for simulation %s could not be worked out", simulation_id, exc_info=True)
        return None
    started = _parse_ts(snap_job_start)
    ended = _parse_ts(snap_job_end)
    if ended is not None:
        clock = ended
    elif over:
        clock = snap_latest_ts if snap_latest_ts is not None else started   # the last event, never the clock
    else:
        clock = now if now is not None else time.time()
    elapsed = None if started is None or clock is None else max(0.0, clock - started)
    spans = [(a, _parse_ts(b)) for a, b in ((_parse_ts(sa), sb) for sa, sb in snap_spans.values()) if a is not None]
    spans.sort(key=lambda sp: sp[0])
    finished = [b - a for a, b in spans if b is not None]
    open_start = next((a for a, b in spans if b is None), None)
    done = len(finished)
    current = done + 1 if open_start is not None else (done or None)
    fill = None
    if open_start is not None and finished and not over and clock is not None:
        fill = round(min(0.95, max(0.0, clock - open_start) / (sum(finished) / len(finished))), 3)  # an estimate
    stage = ("queued" if started is None and phase == "queued" else "starting" if started is None
             else phase if over else "running")
    # a finished run is settled once its job.end is in and no generation span is still open; any other run always is
    settled = not over or (ended is not None and open_start is None)
    return {"stage": stage, "elapsed_s": None if elapsed is None else round(elapsed, 1),
            "generation": current, "generations_done": done, "generations_total": None, "current_fill": fill,
            "updates": snapshot_updates, "settled": settled}


def progress(run_id: str) -> tuple[dict, int]:
    """The ``remote_run_chain_progress`` shape for one compose-api run: a single job, no seeds. ``detail`` (when the
    run's events can be read) says how far it has got: generation, simulated time, elapsed
    (:func:`_run_detail`); ``generations_total`` is added by :func:`with_requested`, which knows what was asked."""
    body, code = _status(run_id, with_detail=True)
    if code != 200:
        # A refusal (no backend, signed out, no such run) will not change by polling again; a failed answer may.
        return {"kind": "chain_progress", **body, "terminal": code < 500, "simulation_id": run_id}, code
    phase = body["phase"]
    out = {"kind": "chain_progress", "phase": phase, "terminal": phase in ("done", "failed"),
           "seeds_total": None, "seeds_succeeded": None, "seeds_failed": None, "seeds_in_progress": None,
           "simulation_id": run_id, "run_id": run_id, "backend": BACKEND}
    if isinstance(body.get("detail"), dict):
        out["detail"] = body["detail"]
    return out, 200


def with_requested(body: dict, ws_root: Path, study: "str | None") -> dict:
    """Add what the dispatch asked for to a progress body's ``detail``: ``generations_total`` from the run's Runs-tab
    placeholder (:func:`_record_pending` keeps it), a fact where the bar would otherwise guess. Unchanged when there is
    no ``detail``, no study or no placeholder (a landed run's placeholder is gone, and so is the need). The study's
    database is opened read-only and only if it exists: a poll (a GET) must not create or migrate anything."""
    detail = body.get("detail")
    run_id = body.get("run_id")
    if not isinstance(detail, dict) or not study or not run_id:
        return body
    try:
        import sqlite3

        db = study_spec.study_dir(ws_root, study) / "runs.db"
        if not db.is_file():
            return body
        conn = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True, timeout=2.0)
        try:
            row = conn.execute("SELECT params_json FROM runs_meta WHERE run_id = ?",
                               (f"remote-pending-{run_id}",)).fetchone()
        finally:
            conn.close()
        total = (json.loads(row[0]) if row and row[0] else {}).get("n_generations")
    except Exception:  # noqa: BLE001 - a placeholder that cannot be read leaves the bar to say less, not to fail
        return body
    if isinstance(total, int) and not isinstance(total, bool) and total > 0:
        body = {**body, "detail": {**detail, "generations_total": total}}
    return body


def cancel(run_id: str) -> tuple[dict, int]:
    """``DELETE /simulations/{id}``: needs a signed-in caller (:func:`_session`). 401/403/404/409 pass
    through; 502 only when compose-api is unreachable or failed."""
    from compose_api_client.ext import ApiError, CliError, NotFoundError

    ids = {"kind": "cancel", "run_id": run_id, "simulation_id": run_id}
    try:
        with _session() as session:
            out = session.cancel_simulation(simulation_id_of(run_id))
    except ComposeDispatchError as e:
        return {**e.body, **ids}, e.status
    except NotFoundError as e:
        return {"error": str(e), **ids}, 404
    except ApiError as e:
        if e.status_code == 409:
            return {"error": str(e.detail), "reason": "not-cancellable", **ids}, 409
        body, code = _backend_error(e)
        return {**body, **ids}, code
    except CliError as e:
        body, code = _backend_error(e)
        return {**body, **ids}, code
    return {**ids, "withdrawn": out.withdrawn,
            "slurm_job_id": out.slurm_job_id if isinstance(out.slurm_job_id, int) else None}, 200


#: The values ``PATCH /simulations/{id}`` accepts (``compose_api_client.models.Visibility``).
VISIBILITIES = ("public", "private")


def change_visibility(run_id: str, visibility: str) -> tuple[dict, int]:
    """``PATCH /simulations/{id}``: make a run ``public`` or ``private``. Only its owner or an admin may, so it needs a
    signed-in caller (:func:`_session`). The other runs of every comparison it belongs to change with it, so the body
    lists every run changed. 400 for any other value (nothing is sent); 401/404 and compose-api's 409 (the run is
    compared with runs this caller may not change, in compose-api's words) pass through; a 403 names both of
    compose-api's causes (not the owner; no owner, so public already); 502 only when compose-api is unreachable or
    failed."""
    from compose_api_client.ext import ApiError, CliError, ForbiddenError, NotFoundError

    ids = {"kind": "visibility", "run_id": run_id, "simulation_id": run_id}
    if visibility not in VISIBILITIES:
        return {"error": f"visibility must be one of {', '.join(VISIBILITIES)}", **ids}, 400
    try:
        with _session() as session:
            out = session.change_simulation_visibility(simulation_id_of(run_id), visibility)
    except ComposeDispatchError as e:
        return {**e.body, **ids}, e.status
    except NotFoundError as e:
        return {"error": str(e), **ids}, 404
    except ForbiddenError:
        # compose-api documents two causes for this 403, and the client keeps no detail on a ForbiddenError to tell
        # them apart: the caller does not own the run, or the run has no owner (an anonymous run, public already).
        return {"phase": "error", "reachable": True, "reason": "forbidden",
                "error": f"compose-api refused to change run {run_id}: only its owner may, and a run submitted "
                         "without signing in has no owner and is already public", **ids}, 403
    except ApiError as e:
        if e.status_code == 409:
            return {"error": str(e.detail), "reason": "not-changeable", **ids}, 409
        body, code = _backend_error(e)
        return {**body, **ids}, code
    except CliError as e:
        body, code = _backend_error(e)
        return {**body, **ids}, code
    return {**ids, "visibility": out.visibility.value,
            "changed": [run_id_of(i) for i in out.simulation_ids]}, 200


def trace(run_id: str) -> "tuple[bytes | dict, int, str]":
    """The run's Chrome Trace Event JSON (``GET /results/simulation/trace/chrome``)."""
    from compose_api_client.ext import CliError, NotFoundError

    try:
        with _session() as session:
            doc = session.trace_chrome(simulation_id_of(run_id))
    except ComposeDispatchError as e:
        return e.body, e.status, ""
    except NotFoundError as e:
        return {"error": str(e)}, 404, ""
    except CliError as e:
        body, code = _backend_error(e)
        return body, code, ""
    return json.dumps(doc.to_dict()).encode("utf-8"), 200, f"{run_id}-trace.json"


def head_matches_entry(ws_root: Path, entry: Any) -> "bool | None":
    """Whether the checkout's code is the commit the registry entry pins (None when it pins none): HEAD is that commit,
    or differs from it in studies and investigations only (:func:`build_inputs.content_only_commits`), which a build
    never installs."""
    from vivarium_workbench.lib import build_inputs

    commit = getattr(entry, "commit", None)
    head = _head(ws_root)
    if not isinstance(commit, str) or not commit or not head:
        return None
    return any(c.startswith(commit) or commit.startswith(c)
               for c in build_inputs.content_only_commits(ws_root, head, among=[commit]))
