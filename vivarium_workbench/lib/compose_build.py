"""Commit and build: make the workspace's own commit runnable on compose-api
(docs/backend-compose-api.md, "Building a commit").

compose-api runs what it has registered, never the checkout (:func:`remote_run_compose.resolve_environment`). For a
workspace whose registry entry bundles a prebuilt environment, a commit becomes runnable as a new, non-default
version of that environment: the workspace's own image workflow builds and pushes the commit's image, and an
environment administrator registers it by digest (``POST /registry/environments/{name}/versions {image}``; the
version is never made the default by it). Where compose-api allows user versions, anyone signed in registers a
version of an environment that takes them, from an image its repository's CI built and attested; that version is
runnable by its creator alone until an administrator makes it the default (compose-api's "User versions"). This module
drives that chain:

1. :func:`start` commits the workspace's changes to its workstream branch (never a protected branch such as main),
   pushes, and dispatches the image workflow on that branch (``return_run_details`` names the run it started);
2. :func:`build_status` reads where that commit is, from the sources that decide it, on every call: GitHub Actions
   (the runs for the commit, with the image build's steps), the image registry (the ``sha-<commit>`` tag, and the
   image's ``org.opencontainers.image.revision`` label, which must be the commit: a tag can be moved, the label is
   inside the digest), and compose-api (the environment's versions, matched on ``<repository>@<digest>``). Only an
   image whose label was checked (and, for 30 s, a miss: :data:`MISS_TTL`) and the last build's duration are kept
   between calls, so a reload or a restart resumes where the commit is;
3. :func:`register` makes the version, as the workbench's signed-in compose-api caller (an environment
   administrator, or anyone allowed user versions: :data:`REGISTER_CAPABILITIES`); compose-api's refusal is passed on,
   and a caller it refuses is told who can, with the image to give them;
4. a run then names that version: :func:`head_version` is what ``remote_run_compose`` sends as
   ``environment_version`` while HEAD is the commit, decided exactly as the status decides "ready"
   (:func:`commit_version`): the version whose image is the commit's, ``ready``, its classes read back.

The workspace's side (viva-biogears' ``.github/workflows/compose-image.yml`` is the reference): the workflow can be
dispatched, a dispatched run pushes ``<repository>:sha-<full commit>``, and the image carries the revision label. The
repository is the one compose-api's environment already runs: its current image without the digest.

The source route is the other way a commit becomes runnable, for a workspace whose registry entry has no prebuilt
environment (:func:`remote_run_compose.resolve_environment` gives it ``source``; v2ecoli). There is no workflow, image or
registration: compose-api locks the entry at the commit and builds the version (a version whose spec records
``builder`` was built on its builder repository's GitHub runners), then runs its compliance cases. :func:`start` commits, then asks compose-api whether it would build that commit
(``POST /registry/mash-ups/versions/check``, which makes nothing) and pushes only if so: a refusal leaves the commit
here, unpushed, with compose-api's reason. It then asks for a version of the entry's own mash-up
(``POST /registry/mash-ups/versions {entries: {<entry>: {branch, commit}}}``) unless a version it may see already
records the commit (:func:`source_route_version`, which the status shares). That version is restricted
to its maker and never the default, and compose-api refuses what it must (a caller who is not a builder, a private
entry, a commit another person built, too many building), in words the page shows as they are; before anything is
committed, the status already shows what the check answers for HEAD. :func:`build_status` reads the version's state as
phases ``pushed`` → ``locking`` → ``building`` → ``compliance`` (shown, never a gate) → ``ready``. A run names the
mash-up AND its version when a ready one records HEAD (``remote_run_compose.resolve_environment``, :func:`mash_up_version`:
a checkout away from the registry's pin); with none, the run goes as it always did, naming no environment, and says
which one it used.

Credentials: the workbench's GitHub session reads a private image only from :data:`CREDENTIAL_REGISTRIES`
(ghcr.io), and only through a token endpoint there; every other registry is asked anonymously, and no credential
follows a redirect. The environment's image comes from compose-api, so a hostile or mistyped one must not be able to
collect the GitHub token.
"""

from __future__ import annotations

import base64
import http.client
import json
import logging
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vivarium_workbench.lib import build_inputs, git_status, github_auth, work_state
from vivarium_workbench.lib.remote_run_compose import ComposeDispatchError

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from collections.abc import Callable

    from compose_api_client.ext import ComposeSession

#: The workspace's image workflow (``.github/workflows/<IMAGE_WORKFLOW>``).
IMAGE_WORKFLOW = "compose-image.yml"
WORKFLOW_PATH = f".github/workflows/{IMAGE_WORKFLOW}"
#: The image label that names the commit an image was built from (OCI image spec, annotations).
REVISION_LABEL = "org.opencontainers.image.revision"
#: The events whose runs of the image workflow push an image; a pull request's run only builds and tests it.
PUSHING_EVENTS = frozenset({"workflow_dispatch", "push"})
#: What a version this module makes says it is (its ``note``): ``vivarium-workbench: <owner/repo>@<commit>``.
NOTE_PREFIX = "vivarium-workbench:"
_NOTE_RE = re.compile(r"^vivarium-workbench: ([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@([0-9a-f]{40})$")
DEFAULT_MESSAGE = "workbench: commit changes and build"
#: The progress stages, in order (``static/compose-build.js`` draws them with ``ProgressTrack``).
STAGES = (("pushed", "Pushed"), ("build", "CI + image build"), ("image", "Image published"),
          ("registered", "Registered"), ("ready", "Ready"))
#: The phases a status answers (:func:`_phase`): one vocabulary for every route, whose own stages map onto them
#: (``static/compose-build.js`` reads the phase for what to offer and draws whichever stages the status lists).
PHASES = ("idle", "building", "register", "needs-admin", "registering", "ready", "failed")
#: The stage whose bar fills with time, paced by the last real build (``typical_ms``): the status names it (``timed``),
#: so the page fills whichever stage a route's own list times.
TIMED_STAGE = "build"
#: The source route's stages, in order, mapped onto the same phases (``locking`` and ``building`` are ``building``).
SOURCE_STAGES = (("pushed", "Pushed"), ("locking", "Locking"), ("building", "Building"),
                 ("compliance", "Compliance"), ("ready", "Ready"))
#: The same stages for a builder version (its spec records ``builder``): compose-api has GitHub's runners lock and build
#: it while it is ``resolving``, and pulls the image they pushed while it is ``building`` (docs/plan-builder-versions.md).
BUILDER_STAGES = (("pushed", "Pushed"), ("locking", "Built on GitHub"), ("building", "Pulled"),
                  ("compliance", "Compliance"), ("ready", "Ready"))
#: How long a source version may stay ``resolving`` or ``building`` (or ``ready`` with its classes not read back)
#: before the status calls it stuck: compose-api builds one in about 5 minutes, and a build it loses (a restart) stays in
#: its state for good, which the page would otherwise follow forever.
SOURCE_BUILD_TIMEOUT = 1800.0
#: The version states a source Start reuses for a commit rather than asking again: made, being made, or done.
_REUSABLE = frozenset({"resolving", "building", "ready"})
#: What starts a Git LFS pointer file (its spec's first line), and how long a file may be and still be one: v2ecoli's
#: ``parca_state.pkl.gz`` pointer is 133 bytes. compose-api installs from git with no LFS, so a pointer is all a build has.
LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1\n"
LFS_POINTER_MAX = 1024
#: What ``GET /auth/me`` reports for a caller who may make a version (compose-api's ``CAPABILITIES``): an environment
#: administrator, any version; while compose-api allows user versions, anyone signed in, a version of a prebuilt
#: environment that takes them (compose-api decides which, so its refusal is what says one does not).
REGISTER_CAPABILITIES = frozenset({"environments:admin", "environments:register-own"})
#: The registries the workbench's GitHub session may authenticate to (a private ghcr.io package), as a registry host
#: and as its token endpoint's host. Every other registry is asked anonymously.
CREDENTIAL_REGISTRIES = frozenset({"ghcr.io"})
REGISTRY_TIMEOUT = 15.0
#: How long a commit with no image yet is not asked about again by :func:`head_version` (every readiness check and
#: dispatch asks it); :func:`build_status` always asks.
MISS_TTL = 30.0
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_MANIFEST_ACCEPT = ", ".join((
    "application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json"))
_INDEX_TYPES = frozenset({"application/vnd.oci.image.index.v1+json",
                          "application/vnd.docker.distribution.manifest.list.v2+json"})
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "[::1]"})
#: Images found for a commit whose label is that commit: ``(repository, commit) -> {ref, digest, revision}``.
_IMAGES: dict[tuple[str, str], dict] = {}
#: Commits asked about with no image found: ``(repository, commit) -> when`` (:data:`MISS_TTL`).
_MISSES: dict[tuple[str, str], float] = {}
#: The image workflow's last successful run duration per repository, ``repo -> (read at, ms)``, for the progress bar's
#: time-based fill inside the build stage; read again after :data:`TYPICAL_TTL` seconds.
_TYPICAL: dict[str, tuple[float, int | None]] = {}
TYPICAL_TTL = 600.0


# -- the checkout ----------------------------------------------------------------------------------------------------


def _git(ws_root: Path, *args: str, input_text: str | None = None, timeout: float = 30,
         literal: bool = False) -> subprocess.CompletedProcess[str]:
    """``git -C <ws_root> <args>``; ``literal`` reads pathspecs as plain paths (a file named ``*`` is that file). A git
    that does not finish in ``timeout`` seconds is a 504 naming the command, never its arguments."""
    cmd = ["git", *(["--literal-pathspecs"] if literal else []), "-C", str(ws_root), *args]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, input=input_text, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise ComposeDispatchError({"error": f"git {args[0]} did not finish within {timeout:.0f} s",
                                    "reason": "git-timeout"}, 504) from e


def head(ws_root: Path) -> str:
    """HEAD's full commit, or "" outside a git checkout."""
    r = _git(ws_root, "rev-parse", "HEAD", timeout=10)
    return r.stdout.strip() if r.returncode == 0 else ""


def _branch(ws_root: Path) -> str | None:
    r = _git(ws_root, "rev-parse", "--abbrev-ref", "HEAD", timeout=10)
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


def workstream_branch(ws_root: Path) -> str:
    """The branch HEAD is on, when it is one the workbench may commit to. A detached HEAD and a protected branch
    (main, master, ...: :func:`work_state.is_protected_branch`) are a 409: building commits, and never to those."""
    r = _git(ws_root, "rev-parse", "--abbrev-ref", "HEAD", timeout=10)
    branch = r.stdout.strip()
    if r.returncode != 0:
        raise ComposeDispatchError({"error": "the workspace is not a git checkout", "reason": "not-git"}, 409)
    if not branch or branch == "HEAD":
        raise ComposeDispatchError({"error": "HEAD is detached: check out a workstream branch to commit and build",
                                    "reason": "detached"}, 409)
    if work_state.is_protected_branch(branch):
        raise ComposeDispatchError({
            "error": f"HEAD is on {branch!r}: start a workstream (GitHub panel) first; 'Commit and build' "
                     f"never commits to {branch!r}", "reason": "protected-branch", "branch": branch}, 409)
    return branch


def _status_entries(ws_root: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """``([(status, path)], nested)``: every change a commit takes (changed, deleted, untracked ``??``, both sides of
    a rename) except generated output and submodule pointers; and, apart, any untracked git repository inside the
    workspace (``?? dir/``), which a commit would record as a broken submodule. Read NUL-separated, so any file name
    is taken exactly. Generated output is the workbench's own, wherever the workspace's ``layout:`` puts it
    (:func:`remote_run._not_workspace_code`, the rule a remote run's cleanliness check uses: a template workspace's
    re-rendered ``workspace/reports/index.html`` is not a change to build), plus the dirty banner's root-level
    ``reports/``, ``out/`` and ``.pbg/`` (:func:`git_status.is_generated_path`)."""
    from vivarium_workbench.lib.remote_run import _not_workspace_code

    r = _git(ws_root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--", ".",
             *_not_workspace_code(Path(ws_root)))
    if r.returncode != 0:
        raise ComposeDispatchError({"error": f"git status failed: {(r.stderr or r.stdout)[-300:]}",
                                    "reason": "not-git"}, 409)
    fields = r.stdout.split("\0")
    found: dict[str, str] = {}
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, path = entry[:2], entry[3:]
        found[path] = xy
        if "R" in xy or "C" in xy:  # a rename or copy: its source path is the next field
            if i < len(fields) and fields[i]:
                found.setdefault(fields[i], xy)
            i += 1
    submodules = git_status.submodule_paths(ws_root)
    kept = [(xy, p) for p, xy in found.items() if not git_status.is_generated_path(p) and p not in submodules]
    nested = sorted(p for xy, p in kept if xy == "??" and p.endswith("/"))
    return sorted((xy, p) for xy, p in kept if not (xy == "??" and p.endswith("/"))), nested


def changed_paths(ws_root: Path) -> list[str]:
    """The paths a commit takes (:func:`_status_entries`), sorted."""
    return sorted(p for _, p in _status_entries(ws_root)[0])


def _operation_in_progress(ws_root: Path) -> str | None:
    """A merge, cherry-pick, revert or rebase this checkout is in the middle of, which a partial commit cannot be."""
    for ref, what in (("MERGE_HEAD", "a merge"), ("CHERRY_PICK_HEAD", "a cherry-pick"), ("REVERT_HEAD", "a revert")):
        if _git(ws_root, "rev-parse", "-q", "--verify", ref, timeout=10).returncode == 0:
            return what
    for d in ("rebase-merge", "rebase-apply"):
        out = _git(ws_root, "rev-parse", "--git-path", d, timeout=10).stdout.strip()
        if out and (Path(ws_root) / out).exists():
            return "a rebase"
    return None


def is_pushed(ws_root: Path, branch: str, commit: str) -> bool:
    """Whether ``commit`` is on ``origin/<branch>`` as this checkout last saw it (a push updates that ref)."""
    return _git(ws_root, "merge-base", "--is-ancestor", commit, f"refs/remotes/origin/{branch}",
                timeout=10).returncode == 0


def lfs_pointers(ws_root: Path) -> list[str]:
    """The files HEAD tracks that are Git LFS pointers, not the files: a blob of at most :data:`LFS_POINTER_MAX` bytes
    that starts with the pointer spec's first line and names an ``oid``. compose-api installs a commit from git with no
    LFS, so a pointer in it is what the build gets (v2ecoli's ``models/parca/parca_state.pkl.gz`` is one on both
    student heads: the version's runs die with ``UnpicklingError``). One ``git ls-tree`` for the small blobs and one
    ``git cat-file --batch`` for their bytes, whatever the repository's size. ``[]`` before the first commit."""
    import io

    tree = _git(ws_root, "ls-tree", "-r", "-l", "-z", "HEAD", timeout=60)
    if tree.returncode != 0:
        return []
    small: dict[str, list[str]] = {}
    for item in tree.stdout.split("\0"):
        meta, _, path = item.partition("\t")  # "<mode> <type> <object> <size>\t<path>"
        mode, kind, sha, size = (meta.split() + [""] * 4)[:4]
        if kind == "blob" and size.isdigit() and 0 < int(size) <= LFS_POINTER_MAX:
            small.setdefault(sha, []).append(path)
    if not small:
        return []
    try:
        blobs = subprocess.run(["git", "-C", str(ws_root), "cat-file", "--batch"], capture_output=True, timeout=60,
                               input="\n".join(small).encode() + b"\n")
    except subprocess.TimeoutExpired as e:
        raise ComposeDispatchError({"error": "git cat-file did not finish within 60 s", "reason": "git-timeout"},
                                   504) from e
    out, found = io.BytesIO(blobs.stdout), []
    for sha in small:  # one answer per request, in order: "<sha> <type> <size>\n<bytes>\n"
        header = out.readline().split()
        if len(header) != 3 or header[1] != b"blob":
            continue
        content = out.read(int(header[2]))
        out.read(1)
        if content.startswith(LFS_POINTER_PREFIX) and b"\noid sha256:" in content:
            found.extend(small[sha])
    return sorted(found)


def lfs_filtered(ws_root: Path, paths: list[str]) -> list[str]:
    """Which of ``paths`` the checkout's ``.gitattributes`` passes through the LFS filter (``git check-attr filter`` is
    ``lfs``): committing one stores a pointer in the commit, not the file, whatever the file holds."""
    if not paths:
        return []
    r = _git(ws_root, "check-attr", "-z", "--stdin", "filter", input_text="\0".join(paths) + "\0", timeout=60)
    fields = r.stdout.split("\0") if r.returncode == 0 else []
    return sorted(p for p, attr, value in zip(fields[0::3], fields[1::3], fields[2::3])
                  if attr == "filter" and value == "lfs")


def lfs_filter_runs(ws_root: Path) -> bool:
    """Whether git here runs the LFS filter when it adds a file: ``git lfs install`` configures ``filter.lfs.clean`` and
    ``filter.lfs.process`` (in any scope). Where it is not configured (git-lfs is not installed), a file the
    ``.gitattributes`` sends through LFS is added as the real file, whatever the rule says."""
    r = _git(ws_root, "config", "--get-regexp", r"^filter\.lfs\.(clean|process)$", timeout=10)
    return r.returncode == 0 and bool(r.stdout.strip())


def _listed(paths: list[str], limit: int = 5) -> str:
    return ", ".join(paths[:limit]) + (f" and {len(paths) - limit} more" if len(paths) > limit else "")


def lfs_findings(ws_root: Path, changed: list[str]) -> dict:
    """What would put a Git LFS pointer in a build, said before the push (the cluster installs from git with no LFS):
    ``{pointers, will_store_pointer, warnings}``. ``pointers`` are the files the commit will still contain as pointers:
    those HEAD tracks as pointers and ``changed`` does not replace or delete. ``will_store_pointer`` are the paths about
    to be committed (``changed``, those still in the working tree) that ``.gitattributes`` sends through LFS, so
    committing them stores a pointer again; none where git runs no LFS filter (:func:`lfs_filter_runs`), which stores
    the real file. ``warnings`` are the sentences the page shows, each saying what to do."""
    pointers = [p for p in lfs_pointers(ws_root) if p not in changed]
    will_store = (lfs_filtered(ws_root, [p for p in changed if os.path.lexists(Path(ws_root) / p)])
                  if lfs_filter_runs(ws_root) else [])
    warnings = []
    if pointers:
        warnings.append(f"These tracked files are Git LFS pointers, not the real files: {_listed(pointers)}. "
                        "compose-api installs from git with no LFS, so runs of this build cannot read them. To fix it, "
                        "commit the real file and also remove the filter=lfs rule for that path from .gitattributes "
                        "(with the rule in place, committing the file stores a pointer again).")
    if will_store:
        warnings.append(f"These files match a Git LFS rule in .gitattributes, so committing them stores a pointer, "
                        f"not the file: {_listed(will_store)}. compose-api installs from git with no LFS, so runs of "
                        "this build could not read them. To fix it, remove the filter=lfs rule for that path from "
                        ".gitattributes and commit the real file.")
    return {"pointers": pointers, "will_store_pointer": will_store, "warnings": warnings}


def changes(ws_root: Path) -> tuple[dict, int]:
    """``GET /api/compose-build/changes``: what "Commit and build" would commit now, from git alone, for the
    confirmation the person sees (which is sent back to :func:`start`): ``{branch, workstream, reason, changed,
    build_inputs, nested, operation, lfs}`` (``build_inputs``: the ``changed`` files a build installs
    (:func:`build_inputs.build_input_paths`); none means "Commit" alone can serve; ``lfs``: :func:`lfs_findings`, shown for the source route, whose build has no LFS; None
    when its scan did not finish)."""
    ws_root = Path(ws_root)
    try:
        entries, nested = _status_entries(ws_root)
        reason = None
        try:
            workstream_branch(ws_root)
        except ComposeDispatchError as e:
            reason = e.body.get("reason")
        changed = sorted(p for _, p in entries)
        try:
            inputs = build_inputs.build_input_paths(ws_root, changed)
        except (OSError, subprocess.SubprocessError) as e:  # not knowing is "a build installs it": the safe answer
            log.warning("could not tell which changed files a build installs: %s", e)
            inputs = changed
        try:
            lfs = lfs_findings(ws_root, changed)
        except ComposeDispatchError as e:  # advice, never a reason the confirmation (the image route's too) fails
            log.warning("the Git LFS scan did not finish, so the confirmation carries no LFS warning: %s", e.body.get("error"))
            lfs = None
        return {"branch": _branch(ws_root), "workstream": reason is None, "reason": reason,
                "changed": changed, "build_inputs": inputs, "nested": nested,
                "operation": _operation_in_progress(ws_root), "lfs": lfs}, 200
    except ComposeDispatchError as e:
        return e.body, e.status


def commit_and_push(ws_root: Path, message: str, expected: list[str] | None = None, *,
                    before_push: "Callable[[str, str], None] | None" = None) -> dict:
    """Commit the workspace's changes (:func:`_status_entries`) to the workstream branch with the person's own git
    identity, and push it with the workbench's GitHub session (:func:`git_status.remote_push_and_sha`). Only those
    paths are committed (``--only``, read literally), so anything else already staged (a report, say) stays staged and
    out of the commit. ``expected`` is the list the person confirmed: when the changes differ by now, nothing is
    committed (409 ``changes-moved``, with the list now). Refused (409) as well: an untracked repository inside the
    workspace, and a merge, cherry-pick, revert or rebase in progress. A clean, already-pushed HEAD is pushed as it is.
    ``before_push(commit, branch)`` is asked once the commit is made: what it raises leaves the commit here, unpushed.
    ``{commit, branch, committed}``."""
    branch = workstream_branch(ws_root)
    operation = _operation_in_progress(ws_root)
    if operation:
        raise ComposeDispatchError({"error": f"the checkout is in the middle of {operation}: finish or abort it first",
                                    "reason": "operation-in-progress"}, 409)
    entries, nested = _status_entries(ws_root)
    if nested:
        raise ComposeDispatchError({
            "error": f"{', '.join(nested)}: a git repository inside the workspace, which a commit would record as a "
                     "broken submodule; add it as a submodule or ignore it (.gitignore) to build",
            "reason": "nested-repository", "paths": nested}, 409)
    paths = sorted(p for _, p in entries)
    if expected is not None and sorted(expected) != paths:
        raise ComposeDispatchError({"error": "the workspace's changes are not the ones confirmed any more: look again",
                                    "reason": "changes-moved", "changed": paths}, 409)
    # New files are added first (a commit's pathspec takes only paths git knows); then the commit takes exactly these
    # paths' working-tree state (``--only``): modifications, deletions and both sides of a rename, nothing else staged.
    steps: tuple[tuple[tuple[str, ...], list[str]], ...] = (
        (("add",), [p for xy, p in entries if xy == "??"]),
        (("commit", "--only", "-m", message or DEFAULT_MESSAGE), paths))
    for args, chosen in steps:
        if not chosen:
            continue
        r = _git(ws_root, *args, "--pathspec-from-file=-", "--pathspec-file-nul", input_text="\0".join(chosen),
                 timeout=60, literal=True)
        if r.returncode != 0:
            raise ComposeDispatchError({"error": f"git {args[0]} failed: {(r.stderr or r.stdout)[-300:]}",
                                        "reason": "commit-failed"}, 500)
    if before_push is not None:
        before_push(head(ws_root), branch)
    try:
        commit = git_status.remote_push_and_sha(ws_root)
    except subprocess.TimeoutExpired as e:  # its command carries the token's header: never shown
        raise ComposeDispatchError({"error": "git push did not finish within its time limit; the commit is made, "
                                             "push it again", "reason": "push-failed"}, 504) from e
    except RuntimeError as e:
        text = github_auth.mask_token(str(e))
        raise ComposeDispatchError({"error": text, "reason": "push-failed",
                                    "diagnosis": git_status.diagnose_push_error(text)}, 409) from e
    return {"commit": commit, "branch": branch, "committed": paths}


# -- GitHub ----------------------------------------------------------------------------------------------------------


def github_repo(ws_root: Path) -> str:
    """``owner/repo`` of the workspace's origin, which must be on GitHub (its Actions build the image)."""
    from vivarium_workbench.lib.remote_run_compose import _canonical_repo, _origin

    origin = _origin(ws_root)
    host, _, path = (_canonical_repo(origin) if origin else "").partition("/")
    if host != "github.com" or path.count("/") != 1:
        raise ComposeDispatchError({"error": f"the workspace's origin ({origin or 'none'}) is not a GitHub repository: "
                                             "its GitHub Actions build the image", "reason": "no-github-origin"}, 409)
    return path


def _github_token() -> str:
    session = github_auth.current_session()
    if session is None:
        raise ComposeDispatchError({"error": "sign in to GitHub first (GitHub panel): building reads and starts the "
                                             "workspace's GitHub Actions", "reason": "github-unauthenticated"}, 401)
    return session.token


def _github(method: str, path: str, *, token: str, payload: dict | None = None) -> Any:
    try:
        status, body = github_auth.api_request(method, path, token=token, payload=payload)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise ComposeDispatchError({"error": github_auth.mask_token(f"GitHub could not be reached ({method} {path}): "
                                                                    f"{e}"), "reason": "github-unreachable"}, 502) from e
    if 200 <= status < 300:
        return body
    message = body.get("message") if isinstance(body, dict) else None
    # 401/403 (signed out, no access, a rate limit, SAML) do not pass by asking again: answered as themselves, so the
    # page stops polling; anything else is GitHub failing, which it tries again later.
    raise ComposeDispatchError({
        "error": github_auth.mask_token(f"GitHub answered {status} to {method} {path}: {message or body}"),
        "reason": "github-forbidden" if status == 403 else "github-error", "github_status": status},
        status if status in (401, 403) else 502)


def _image_runs(repo: str, commit: str, token: str) -> list[dict]:
    """The image workflow's runs for ``commit`` that push an image (a dispatch, or a push to main), newest first. A
    repository without the workflow is a 409."""
    try:
        body = _github("GET", f"/repos/{repo}/actions/workflows/{IMAGE_WORKFLOW}/runs?head_sha={commit}&per_page=20",
                       token=token)
    except ComposeDispatchError as e:
        if e.body.get("github_status") == 404:
            raise ComposeDispatchError({"error": f"{repo} has no {WORKFLOW_PATH} to build its image with",
                                        "reason": "no-image-workflow"}, 409) from e
        raise
    runs = [r for r in body.get("workflow_runs") or [] if r.get("event") in PUSHING_EVENTS]
    return sorted(runs, key=lambda r: r.get("id") or 0, reverse=True)


def dispatch_build(repo: str, branch: str, commit: str, token: str) -> dict:
    """Start the image workflow on ``branch`` for ``commit``, unless a run for it is already queued, running or done
    well (clicking twice builds once). A run that failed or was cancelled is run again. ``{run_id, url, dispatched}``."""
    live = [r for r in _image_runs(repo, commit, token) if r.get("conclusion") in (None, "success")]
    if live:
        return {"run_id": live[0].get("id"), "url": live[0].get("html_url"), "dispatched": False}
    body = _github("POST", f"/repos/{repo}/actions/workflows/{IMAGE_WORKFLOW}/dispatches", token=token,
                   payload={"ref": branch, "return_run_details": True})
    return {"run_id": body.get("workflow_run_id"), "url": body.get("html_url"), "dispatched": True}


def _steps(jobs: list[dict]) -> dict:
    """Steps done and in all, the step running now, and the first failed step with its job's page."""
    steps = [s for j in jobs for s in (j.get("steps") or [])]
    done = sum(1 for s in steps if s.get("status") == "completed")
    current = next((s.get("name") for s in steps if s.get("status") == "in_progress"), None)
    failed = next(((j, s) for j in jobs for s in (j.get("steps") or [])
                   if s.get("conclusion") in ("failure", "cancelled", "timed_out")), None)
    out: dict = {"steps_done": done, "steps_total": len(steps), "current_step": current}
    if failed:
        out["failed_step"] = failed[1].get("name")
        out["failed_url"] = failed[0].get("html_url")
    return out


def ci_runs(repo: str, commit: str, token: str) -> list[dict]:
    """Every workflow run GitHub has for ``commit``: the image build and any other CI, each with its status and page.
    The newest image build's steps are read too while it is going or when it did not succeed (the progress bar and
    the failed step); other runs' are not, since they decide nothing here (they are shown, never a gate). A run that
    failed with no jobs at all (a workflow file GitHub could not start) has ``steps_total`` 0 and its run page as the
    place to look."""
    body = _github("GET", f"/repos/{repo}/actions/runs?head_sha={commit}&per_page=50", token=token)
    out = []
    for run in sorted(body.get("workflow_runs") or [], key=lambda r: r.get("id") or 0, reverse=True):
        item = {"id": run.get("id"), "name": run.get("name"), "path": run.get("path"), "event": run.get("event"),
                "status": run.get("status"), "conclusion": run.get("conclusion"), "url": run.get("html_url"),
                "started_at": run.get("run_started_at"),
                "builds_image": run.get("path") == WORKFLOW_PATH and run.get("event") in PUSHING_EVENTS}
        out.append(item)
    build = next((r for r in out if r["builds_image"]), None)
    if build is not None and build["conclusion"] != "success":
        jobs = _github("GET", f"/repos/{repo}/actions/runs/{build['id']}/jobs?per_page=50", token=token)
        build.update(_steps(jobs.get("jobs") or []))
    return out


def typical_build_ms(repo: str, token: str) -> int | None:
    """How long the image workflow's last successful run took, in ms (None when it has none): the progress bar's
    time-based fill inside the build stage, which never completes the stage by itself."""
    hit = _TYPICAL.get(repo)
    if hit and time.monotonic() - hit[0] < TYPICAL_TTL:
        return hit[1]
    body = _github("GET", f"/repos/{repo}/actions/workflows/{IMAGE_WORKFLOW}/runs?status=success&per_page=1",
                   token=token)
    runs = body.get("workflow_runs") or []
    ms = None
    if runs and runs[0].get("run_started_at") and runs[0].get("updated_at"):
        start = datetime.fromisoformat(runs[0]["run_started_at"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(runs[0]["updated_at"].replace("Z", "+00:00"))
        ms = max(0, int((end - start).total_seconds() * 1000))
    _TYPICAL[repo] = (time.monotonic(), ms)
    return ms


# -- the image registry (OCI distribution API) -----------------------------------------------------------------------


def image_repository(image: str) -> str:
    """``host/owner/name`` of an image reference (``…@sha256:<digest>`` or ``…:<tag>``)."""
    ref = image.split("@", 1)[0]
    last = ref.rsplit("/", 1)[-1]
    return ref.rsplit(":", 1)[0] if ":" in last else ref


def _host_name(host: str) -> str:
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def _registry_scheme(host: str) -> str:
    """``http`` for a registry on this machine (``localhost``/a loopback address, with or without a port), as docker
    treats one; ``https`` for every other."""
    return "http" if _host_name(host) in _LOOPBACK else "https"


def _registry_basic(repository: str) -> str | None:
    """``login:token`` of the workbench's GitHub session for a repository on :data:`CREDENTIAL_REGISTRIES` (a private
    ghcr.io package; the device flow asks for ``write:packages``, which reads them too), else None: no other registry
    ever gets the GitHub token."""
    if repository.partition("/")[0] not in CREDENTIAL_REGISTRIES:
        return None
    session = github_auth.current_session()
    return f"{session.login}:{session.token}" if session is not None else None


def _challenge_token(challenge: str, basic: str | None) -> str | None:
    """A registry token for a ``WWW-Authenticate: Bearer realm=…,service=…,scope=…`` challenge, or None when the
    realm refuses one (a 401 or 403, as :func:`_refused` reads them). The realm must be https (http only on this
    machine); ``basic`` (``user:token``) is sent only to a realm on :data:`CREDENTIAL_REGISTRIES`, and never follows a
    redirect. Any other answer (a realm that cannot be reached, cuts its answer short, limits the rate, fails, or
    answers with no token) is a 502 the page asks again, never a refusal: a refusal stops the page polling."""
    params = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
    realm = params.pop("realm", None)
    if not challenge.lower().startswith("bearer") or not realm:
        return None
    parts = urllib.parse.urlsplit(realm)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in _LOOPBACK):
        return None
    req = urllib.request.Request(f"{realm}?{urllib.parse.urlencode(params)}")
    secure = parts.scheme == "https" or parts.hostname in _LOOPBACK
    if basic and secure and parts.netloc in CREDENTIAL_REGISTRIES:
        req.add_unredirected_header("Authorization", "Basic " + base64.b64encode(basic.encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=REGISTRY_TIMEOUT) as resp:
            body = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return None
        raise ComposeDispatchError({"error": f"the image registry's token service failed ({realm}: HTTP {e.code})",
                                    "reason": "registry-error"}, 502) from e
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as e:
        raise ComposeDispatchError({"error": f"the image registry's token service could not be reached ({realm}): {e}",
                                    "reason": "registry-unreachable"}, 502) from e
    except ValueError:
        body = None
    token = (body.get("token") or body.get("access_token")) if isinstance(body, dict) else None
    if not isinstance(token, str) or not token:
        raise ComposeDispatchError({"error": f"the image registry's token service answered no token ({realm})",
                                    "reason": "registry-error"}, 502)
    return token


def _registry_get(url: str, *, accept: str, basic: str | None) -> tuple[int, dict, bytes]:
    """GET ``url`` from a registry: ``(status, headers, body)``, headers lower-cased. A 401/403 is answered with its
    bearer challenge (OCI distribution auth), anonymously first, then with ``basic`` (:func:`_challenge_token` decides
    where that may go). A registry that cannot be reached is a 502."""
    def get(token: str | None) -> tuple[int, dict, bytes]:
        req = urllib.request.Request(url, headers={"Accept": accept})
        if token:
            req.add_unredirected_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=REGISTRY_TIMEOUT) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, b""
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as e:
            raise ComposeDispatchError({"error": f"the image registry could not be reached ({url}): {e}",
                                        "reason": "registry-unreachable"}, 502) from e

    status, headers, body = get(None)
    if status not in (401, 403):
        return status, headers, body
    challenge = headers.get("www-authenticate", "")
    for creds in [None, basic] if basic else [None]:
        token = _challenge_token(challenge, creds)
        if token is not None:
            status, headers, body = get(token)
            if status not in (401, 403):
                return status, headers, body
    return status, headers, b""


def _refused(status: int, what: str) -> ComposeDispatchError:
    """A registry answer that is not the content: 401/403 (no access: asking again does not help) is a 403, anything
    else a 502 the page tries again."""
    if status in (401, 403):
        return ComposeDispatchError({"error": f"the registry refused to show {what} ({status}): the image is private "
                                              "and this workbench cannot read it", "reason": "registry-refused"}, 403)
    return ComposeDispatchError({"error": f"the registry could not show {what} ({status})",
                                 "reason": "registry-error"}, 502)


def _registry_json(url: str, *, accept: str, basic: str | None, what: str) -> dict:
    status, _, body = _registry_get(url, accept=accept, basic=basic)
    if status != 200:
        raise _refused(status, what)
    try:
        out = json.loads(body.decode())
    except ValueError as e:
        raise ComposeDispatchError({"error": f"the registry's answer for {what} is not JSON",
                                    "reason": "registry-error"}, 502) from e
    return out if isinstance(out, dict) else {}


def platform_manifest_digest(index: dict, *, os_name: str = "linux", arch: str = "amd64") -> str | None:
    """The digest of the ``os/arch`` image in a multi-platform index (the cluster runs linux/amd64)."""
    for m in index.get("manifests") or []:
        p = m.get("platform") or {}
        if p.get("os") == os_name and p.get("architecture") == arch:
            return m.get("digest")
    return None


def image_for_commit(repository: str, commit: str, *, basic: str | None = None,
                     remember_miss: bool = False) -> dict | None:
    """The image the build pushed for ``commit``: ``{ref, digest, revision}`` for ``<repository>:sha-<commit>``, None
    while there is no such tag. ``revision`` is the image's :data:`REVISION_LABEL` (linux/amd64's, for an index); the
    caller compares it with the commit. ``ref`` is ``<repository>@<digest>``, what compose-api registers. An image whose
    label is the commit is kept; with ``remember_miss`` a miss is not asked again for :data:`MISS_TTL` seconds."""
    key = (repository, commit)
    if key in _IMAGES:
        return _IMAGES[key]
    if remember_miss and time.monotonic() - _MISSES.get(key, -MISS_TTL) < MISS_TTL:
        return None
    host, _, name = repository.partition("/")
    base = f"{_registry_scheme(host)}://{host}/v2/{name}"
    status, headers, body = _registry_get(f"{base}/manifests/sha-{commit}", accept=_MANIFEST_ACCEPT, basic=basic)
    if status == 404:
        _MISSES[key] = time.monotonic()
        return None
    if status != 200:
        raise _refused(status, f"{repository}:sha-{commit}")
    digest = headers.get("docker-content-digest")
    try:
        manifest = json.loads(body.decode())
    except ValueError as e:
        raise ComposeDispatchError({"error": f"the registry's manifest for {repository}:sha-{commit} is not JSON",
                                    "reason": "registry-error"}, 502) from e
    if not digest:
        import hashlib

        digest = "sha256:" + hashlib.sha256(body).hexdigest()
    if manifest.get("mediaType") in _INDEX_TYPES or "manifests" in manifest:
        child = platform_manifest_digest(manifest)
        if child is None:
            raise ComposeDispatchError({"error": f"{repository}:sha-{commit} has no linux/amd64 image",
                                        "reason": "no-amd64-image"}, 409)
        manifest = _registry_json(f"{base}/manifests/{child}", accept=_MANIFEST_ACCEPT, basic=basic,
                                  what=f"{repository}@{child}")
    config_digest = (manifest.get("config") or {}).get("digest")
    config = _registry_json(f"{base}/blobs/{config_digest}", accept="application/json", basic=basic,
                            what=f"{repository}:sha-{commit}'s configuration")
    labels = (config.get("config") or {}).get("Labels") or {}
    found = {"ref": f"{repository}@{digest}", "digest": digest, "revision": labels.get(REVISION_LABEL)}
    _MISSES.pop(key, None)
    if found["revision"] == commit:
        _IMAGES[key] = found
    return found


# -- compose-api -----------------------------------------------------------------------------------------------------


def _prebuilt(env: dict) -> bool:
    return bool(env.get("name") and env.get("image"))


def _value(x: Any) -> Any:
    return getattr(x, "value", x)


def built_from(note: object) -> tuple[str, str] | None:
    """``(owner/repo, commit)`` a version :func:`register` made says it was built from (its ``note``), else None."""
    m = _NOTE_RE.match(note) if isinstance(note, str) else None
    return (m.group(1), m.group(2)) if m else None


def matching_version(versions: Any, ref: str) -> Any:
    """The environment's version whose image is exactly ``ref`` (``<repository>@<digest>``), in any state (a retired
    or failed one is what the status reports, and what registering the image again answers with); the newest when
    there are several. How it was made (this module, or an administrator's CLI) does not matter."""
    found = [v for v in (getattr(versions, "versions", None) or []) if getattr(v, "image", None) == ref]
    return max(found, key=lambda v: v.number) if found else None


def read_back(session: "ComposeSession", environment: str, number: int) -> bool:
    """Whether compose-api has read the version's classes back (its ``interfaces``), which a run naming it is checked
    against (``remote_run_compose._components``). A version is ``ready`` a moment before that."""
    return hasattr(session.environment_version(environment, number).interfaces, "to_dict")


def entry_commit(version: Any, entry_id: str) -> str | None:
    """The commit a composed version installs ``entry_id`` at: its ``spec.entries[].install.commit``, which compose-api
    records for every version it makes (a pin, or a commit moved to). None when the version records none."""
    spec = getattr(version, "spec", None)
    for item in getattr(spec, "additional_properties", {}).get("entries") or []:
        if isinstance(item, dict) and item.get("id") == entry_id:
            commit = (item.get("install") or {}).get("commit")
            return commit.lower() if isinstance(commit, str) else None
    return None


def source_version(versions: Any, entry_id: str, commit: str) -> Any:
    """The ready version of an entry's own mash-up that records ``commit`` as ``entry_id``'s commit: the default when
    it does, else the newest; None when no ready version does. compose-api lists only the versions the caller may run
    (``runnable_by``)."""
    default = getattr(versions, "default", None)
    found = [v for v in (getattr(versions, "versions", None) or [])
             if _value(v.state) == "ready" and entry_commit(v, entry_id) == commit]
    return max(found, key=lambda v: (v.number == default, v.number), default=None)


def source_route_version(versions: Any, entry_id: str, commit: str) -> Any:
    """The version of an entry's own mash-up that Commit and build follows for ``commit``, in whatever state: of the
    versions that record it as ``entry_id``'s commit, the newest ready one, else the newest; None when none does. It
    draws the status and finds what a second click reuses. A run never takes this: it names a version only when
    :func:`source_version` finds one (ready) and its classes are read back (:func:`mash_up_version`)."""
    found = [v for v in (getattr(versions, "versions", None) or []) if entry_commit(v, entry_id) == commit]
    return max(found, key=lambda v: (_value(v.state) == "ready", v.number), default=None)


def running_source_version(versions: Any, entry_id: str, ws_root: Path, commit: str) -> Any:
    """The ready version that runs ``commit``: one built from it, else the nearest ancestor's that differs from it in
    content only (:func:`build_inputs.content_only_commits`), whose installed code is the same. THE rule for every
    route's lookup, so the status, a run and a launch's pin cannot disagree."""
    exact = source_version(versions, entry_id, commit)
    if exact is not None:
        return exact
    built = {c for v in (getattr(versions, "versions", None) or []) if (c := entry_commit(v, entry_id))}
    for ancestor in build_inputs.content_only_commits(ws_root, commit, among=built)[1:]:
        version = source_version(versions, entry_id, ancestor)
        if version is not None:
            return version
    return None


def route_source_version(versions: Any, entry_id: str, ws_root: Path, commit: str) -> Any:
    """The version the status shows for ``commit``: the ready one that runs it (:func:`running_source_version`), else
    its own in whatever state (:func:`source_route_version`: building, failed). A ready version that runs the commit
    wins over a failed or building one of the commit itself, as it does for a run."""
    return running_source_version(versions, entry_id, ws_root, commit) or source_route_version(versions, entry_id, commit)


def mash_up_version(session: "ComposeSession", ws_root: Path, environment: str, entry_id: str) -> int | None:
    """The number of the version of ``environment`` (``entry_id``'s own mash-up) that runs HEAD's commit, when a run
    may name it: :func:`running_source_version` finds it (built from HEAD, or from an ancestor that differs in content
    only) and its classes are read back. Otherwise None, and the run names no
    environment, as before. Best-effort, as :func:`head_version` is: a listing that cannot be read is None."""
    try:
        commit = head(ws_root)
        if not _COMMIT_RE.match(commit):
            return None
        version = running_source_version(session.environment_versions(environment), entry_id, ws_root, commit)
        if version is None or not read_back(session, environment, version.number):
            return None
    except Exception:  # noqa: BLE001 - see the docstring: the run goes as it did before
        return None
    return int(version.number)


def commit_version(versions: Any, image: dict | None, commit: str) -> Any:
    """THE rule for which version runs a commit, used by the status and by every run alike: the version whose image is
    the commit's (``image`` from :func:`image_for_commit`, its label the commit), else None."""
    if image is None or image.get("revision") != commit:
        return None
    return matching_version(versions, image["ref"])


def head_version(session: "ComposeSession", ws_root: Path, env: dict) -> int | None:
    """The number of the version built from HEAD's commit when a run may name it: :func:`commit_version` finds it,
    and it is ``ready`` with its classes read back. Otherwise None, and the run gets the environment's default, as
    before. Nothing is asked of the registry or compose-api for a workspace that cannot build a commit
    (:func:`availability`). Best-effort: a listing or registry that cannot be read is None, never a refused run."""
    if not availability(ws_root, env, dirty=False)["available"]:
        return None
    commit = head(ws_root)
    if not _COMMIT_RE.match(commit):
        return None
    repository = image_repository(env["image"])
    try:
        image = image_for_commit(repository, commit, basic=_registry_basic(repository), remember_miss=True)
        if image is None or image.get("revision") != commit:
            return None
        version = commit_version(session.environment_versions(env["name"]), image, commit)
        if version is None or _value(version.state) != "ready" or not read_back(session, env["name"], version.number):
            return None
    except Exception:  # noqa: BLE001 - see the docstring: the default runs instead
        return None
    return int(version.number)


def _can_register(session: "ComposeSession", signed_in: bool) -> bool:
    if not signed_in:
        return False
    try:
        principal = session.whoami()
    except Exception:  # noqa: BLE001 - not knowing is "no": register() is still answered by compose-api itself
        return False
    caps = principal.capabilities
    return isinstance(caps, list) and not REGISTER_CAPABILITIES.isdisjoint(caps)


def _route(ws_root: Path) -> dict:
    """compose-api's answer to how this workspace's commits are built (:func:`resolve_environment`: ``source`` marks an
    entry it builds from source), asked once for a request and handed to whichever route it names. When compose-api
    cannot be asked, that failure is the answer, whichever route the workspace is on: the checkout and GitHub checks of
    the image route would be wrong for a workspace on the source route (no workflow, no GitHub sign-in), and the
    failure, a busy credential store included, is the one that passes by itself."""
    from compose_api_client.ext import CliError

    from vivarium_workbench.lib.remote_run_compose import _backend_error, _session, resolve_environment

    try:
        with _session() as session:
            return resolve_environment(session, ws_root, version=False)
    except CliError as e:
        body, status = _backend_error(e)
        raise ComposeDispatchError(body, status) from e


def _environment(session: "ComposeSession", ws_root: Path) -> dict:
    from vivarium_workbench.lib.remote_run_compose import resolve_environment

    return _image_environment(resolve_environment(session, ws_root, version=False))


def _image_environment(env: dict) -> dict:
    """``env`` (:func:`resolve_environment`) when it is an environment the image route builds in; each other kind is
    the 409 it has always been."""
    if env.get("source"):
        raise ComposeDispatchError({
            "error": "compose-api builds this workspace's commits from source: Commit and build makes the version, "
                     "with no image to register", "reason": "source-route"}, 409)
    if not _prebuilt(env):
        raise ComposeDispatchError({
            "error": "this workspace runs in an environment compose-api builds from its registry entries' pinned "
                     "commits, not in an image of its own, so a commit is built only by moving its entry's commit "
                     "(compose-api's entry updates, not yet released)", "reason": "no-image-environment"}, 409)
    return env


# -- the operations --------------------------------------------------------------------------------------------------


def availability(ws_root: Path, env: dict, *, dirty: bool = True) -> dict:
    """Whether the button applies to this workspace, from compose-api's answer already in hand and the checkout alone
    (no other request): ``{available, reason, dirty?, needs_build?}``. ``dirty`` (uncommitted changes a build would take) is read
    only when asked, for the readiness check that draws the card; ``needs_build`` (source route, with changes) is whether
    one of them is a file a build installs: false means "Commit" alone is enough (:func:`_start_commit_only`); ``at_pin``
    (present, true, only when no changed file is a build input) says the checkout's code is the registry's pin, which
    needs no version of its own to run. The source route (``env["source"]``: an entry with no
    image of its own) needs no workflow and says so (``route: "source"``); whether compose-api would build a commit for
    this caller is its check's to say (:func:`build_status`'s ``check``), never guessed here."""
    source = bool(env.get("source"))
    if not source and not _prebuilt(env):
        return {"available": False, "reason": "no-image-environment"}
    if not source and not (Path(ws_root) / WORKFLOW_PATH).is_file():
        return {"available": False, "reason": "no-image-workflow"}
    out: dict = {"available": True, "reason": None, **({"route": "source"} if source else {"workflow": WORKFLOW_PATH})}
    if dirty:
        try:
            changed = changed_paths(Path(ws_root))
            out["dirty"] = bool(changed)
            if source and changed:  # "Commit" alone serves when no changed file is one a build installs
                out["needs_build"] = bool(build_inputs.build_input_paths(Path(ws_root), changed))
            if source and not out.get("needs_build") and _at_pin(Path(ws_root), env):
                out["at_pin"] = True
        except (ComposeDispatchError, OSError, ValueError, subprocess.SubprocessError):
            out["dirty"] = None  # git failing, or a .gitmodules that cannot be read
    return out


def _at_pin(ws_root: Path, env: dict) -> bool:
    """Whether the checkout's code is the commit the registry entry pins (:func:`remote_run_compose.head_matches_entry`):
    a run there goes to the entry's own code, so no version of the workspace is needed for it."""
    from vivarium_workbench.lib.remote_run_compose import head_matches_entry

    entry = env.get("entry")
    return entry is not None and head_matches_entry(ws_root, entry) is True


def _paths(value: object) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
        raise ComposeDispatchError({"error": "paths must be a list of file paths", "reason": "bad-paths"}, 400)
    return value


#: The capability compose-api's ``GET /auth/me`` lists for a caller it lets make builder versions (its own check).
BUILDER_CAPABILITY = "environments:build-own"


class _SourceRefused(Exception):
    """compose-api would not build the commit (its check, before the push): the answer :func:`_start_source` gives."""

    def __init__(self, answer: tuple[dict, int]):
        super().__init__(answer[0].get("error"))
        self.answer = answer


def _capabilities(session: "ComposeSession") -> list[str] | None:
    """What compose-api says the caller may do (``GET /auth/me``), None when it cannot be read."""
    try:
        principal = session.whoami()  # compose-api's GET /auth/me answer, as in _can_register
        caps = principal.capabilities
    except Exception:  # noqa: BLE001 - only words a refusal is explained in depend on it
        return None
    return [c for c in caps if isinstance(c, str)] if isinstance(caps, list) else None


def _source_refusal(e: Exception, entry_id: str, at: dict, *, pushed: bool,
                    session: "ComposeSession | None" = None) -> tuple[dict, int]:
    """compose-api's refusal of a version of ``at`` (``{commit, branch}``), as the page shows it, with ``pushed``:
    whether the commit is on GitHub (a refusal by the check before the push leaves it made here and unpushed). Its own
    words wherever the client keeps them (a 404, 409 or 422's ``detail``: a commit that is not on a branch of the
    entry's own repository, one another person built, a private entry). The client keeps none for a 403, a 429 or a
    5xx, so those say what each means on this route; a 403 reads the caller's capabilities from ``session``
    (``GET /auth/me``, asked for that and nothing else): without :data:`BUILDER_CAPABILITY` the account is not an
    environment builder, with it the service builds no one's versions yet."""
    from compose_api_client.ext import ApiError, ForbiddenError, RateLimitedError, UncertainOutcomeError

    from vivarium_workbench.lib.remote_run_compose import _backend_error, _refusal_text

    sha = at["commit"][:7]
    base = {"commit": at["commit"], "branch": at["branch"], "pushed": pushed}
    kept = "" if pushed else f"; {sha} is committed here and not pushed"
    if isinstance(e, ForbiddenError):
        capabilities = _capabilities(session) if session is not None else None
        if capabilities is not None and BUILDER_CAPABILITY in capabilities:
            why = "this compose-api does not build its builders' commits yet (no builder repository is set up)"
        elif capabilities is not None:
            why = ("this account is not an environment builder there (or the service names no builder role, and only "
                   "its environment administrators make versions); where it has the role, an environment "
                   "administrator grants it")
        else:
            why = "this account may not ask it for a version of a commit"
        return {**base, "reason": "forbidden", "error": (
            f"compose-api will not build {entry_id} at {sha} (HTTP 403): {why}{kept}")}, 403
    if isinstance(e, RateLimitedError):
        return {**base, "reason": "too-many-building", "error": (
            "compose-api asked to wait (HTTP 429): too many of your versions are being built, or it is busy; Commit "
            f"and build again once one is ready or failed{kept}")}, 429
    if isinstance(e, UncertainOutcomeError):
        return {**base, "reason": "uncertain", "error": (
            "compose-api failed while making the version, so it may exist: Commit and build again finds it, and "
            "makes it if it does not")}, 502
    if isinstance(e, ApiError) and e.status_code in (404, 409, 422):
        return {**base, "reason": "refused", "error": (
            f"compose-api will not build {sha} (HTTP {e.status_code}): {_refusal_text(e)}{kept}")}, e.status_code
    other, status = _backend_error(e)
    if not pushed:
        other = {**other, "error": f"{other.get('error') or 'compose-api could not be asked'}{kept}"}
    return {**other, **base}, status


def _start_commit_only(ws_root: Path, env: dict, message: str, expected: list[str] | None) -> tuple[dict, int]:
    """``start`` with ``build: false`` for the source route: commit and push the workspace's changes, ask compose-api
    for no version. Allowed only when no changed file is one a build installs (:func:`build_inputs.build_input_paths`)
    and a ready version already runs HEAD (:func:`running_source_version`: built from it, or from an ancestor that
    differs in content only) or HEAD's code is the registry's pin (:func:`_at_pin`: runs go to the entry's own code,
    ``at_pin`` true, no version); otherwise 409 ``build-needed``, with nothing committed, whatever the page sent.
    ``({commit, branch, committed, run_id, run_url, dispatched, environment, number, state}, 202)`` as a build answers,
    with ``dispatched`` False and the version that runs the commit."""
    from compose_api_client.ext import CliError

    from vivarium_workbench.lib.remote_run_compose import _backend_error, _carries_credential, _session, _sign_in_advice

    try:
        with _session() as session:
            if not _carries_credential(session):
                raise ComposeDispatchError({"error": "sign in to compose-api to commit: " + _sign_in_advice(),
                                            "reason": "unauthenticated"}, 401)
            workstream_branch(ws_root)
            entries, _ = _status_entries(ws_root)
            changed = sorted(p for _, p in entries)
            try:
                inputs = build_inputs.build_input_paths(ws_root, changed)
            except (OSError, subprocess.SubprocessError) as e:  # not knowing is "a build installs it"
                inputs = changed
                log.warning("could not tell which changed files a build installs: %s", e)
            if inputs:
                raise ComposeDispatchError({
                    "error": f"{_listed(inputs)}: a build installs these, so this commit needs one: use Commit and build",
                    "reason": "build-needed", "build_inputs": inputs}, 409)
            version = (running_source_version(session.environment_versions(env["mash_up"]), env["entry"].id,
                                              ws_root, head(ws_root)) if env["mash_up"] else None)
            if version is None and not _at_pin(ws_root, env):
                raise ComposeDispatchError({
                    "error": "no ready version runs this checkout's code (none was built from it or from an earlier "
                             "commit that differs in studies and investigations only), and it is not the registry's "
                             "pinned commit: use Commit and build",
                    "reason": "build-needed", "build_inputs": []}, 409)
            pushed = commit_and_push(ws_root, message, expected)
    except CliError as e:
        body, status = _backend_error(e)
        raise ComposeDispatchError(body, status) from e
    return {**pushed, "pushed": True, "run_id": None, "run_url": None, "dispatched": False, "build": False,
            "environment": version.environment if version else None, "number": int(version.number) if version else None,
            "state": _value(version.state) if version else None, "at_pin": version is None}, 202


def _start_source(ws_root: Path, env: dict, message: str, expected: list[str] | None) -> tuple[dict, int]:
    """:func:`start` for the source route (module docstring), for the entry ``env`` (:func:`_route`) says compose-api
    builds from source. A caller compose-api sees as signed out is refused first (401), then, as for the image route,
    main or a detached HEAD (409) before anything is committed. The commit is then made, and before it is pushed
    compose-api is asked whether it would build it (``POST /registry/mash-ups/versions/check``: the same answers as the
    request, with nothing made): a refusal leaves the commit here, unpushed, in compose-api's words. A version the
    caller may run that already records the commit is reused (clicking twice builds once), else compose-api is asked
    for one at ``{branch, commit}``. ``({commit, branch, committed, run_id, run_url, dispatched, environment, number, state},
    202)``: ``dispatched`` is whether a version was asked for now. A compose-api without the check (an older release)
    is asked for the version after the push, as before it, and answers for itself."""
    from compose_api_client.ext import CliError, NotFoundError

    from vivarium_workbench.lib.remote_run_compose import _backend_error, _carries_credential, _session, _sign_in_advice

    try:
        with _session() as session:
            if not _carries_credential(session):
                raise ComposeDispatchError({"error": "sign in to compose-api to build a commit: "
                                                     + _sign_in_advice(), "reason": "unauthenticated"}, 401)
            workstream_branch(ws_root)
            repo = github_repo(ws_root)
            entry = env["entry"]
            found: list[Any] = []

            def checked(commit: str, branch: str) -> None:
                # a version that records the commit is reused; otherwise compose-api must say it would build it. A
                # compose-api without the check (404: the route never answers one itself) answers the request instead.
                try:
                    version = (source_route_version(session.environment_versions(env["mash_up"]), entry.id, commit)
                               if env["mash_up"] else None)
                    if version is not None and _value(version.state) in _REUSABLE:
                        found.append(version)
                        return
                    try:
                        session.check_mash_up_version({entry.id: {"branch": branch, "commit": commit}},
                                                      note=f"{NOTE_PREFIX} {repo}@{commit}")
                    except NotFoundError:  # the check's own 404 only: a listing that 404s is compose-api's refusal
                        return
                except CliError as e:
                    raise _SourceRefused(_source_refusal(
                        e, entry.id, {"commit": commit, "branch": branch}, pushed=is_pushed(ws_root, branch, commit),
                        session=session)) from e

            try:
                pushed = commit_and_push(ws_root, message, expected, before_push=checked)
            except _SourceRefused as e:
                return e.answer
            commit = pushed["commit"]
            try:  # the commit is pushed from here on: whatever compose-api answers, the answer says which commit
                if found:
                    version, created = found[0], False
                else:
                    version, created = session.create_mash_up_version(
                        {entry.id: {"branch": pushed["branch"], "commit": commit}},
                        note=f"{NOTE_PREFIX} {repo}@{commit}"), True
            except CliError as e:
                return _source_refusal(e, entry.id, pushed, pushed=True, session=session)
    except CliError as e:
        body, status = _backend_error(e)
        raise ComposeDispatchError(body, status) from e
    return {**pushed, "pushed": True, "run_id": None, "run_url": None, "dispatched": created,
            "environment": version.environment, "number": int(version.number), "state": _value(version.state)}, 202


def start(ws_root: Path, body: dict) -> tuple[dict, int]:
    """``POST /api/compose-build/start {message?, paths?, build?}``: commit, push, dispatch (``build: false``: commit and
    push only, where no build is needed: :func:`_start_commit_only`). ``paths`` is the list the person
    confirmed (:func:`changes`); the commit is refused when the changes differ by now. ``({commit, branch, committed,
    run_id, run_url, dispatched}, 202)``; the browser then polls :func:`status`. Refused before anything is committed:
    no image workflow, main or a detached HEAD, an origin not on GitHub, no GitHub sign-in, and a workspace compose-api
    does not run in an image environment, in that order. A workspace compose-api builds from source takes the other
    route (:func:`_start_source`), which needs none of that but a compose-api sign-in; which route is compose-api's
    answer, asked first and once (:func:`_route`), so when it cannot be asked that is the answer."""
    ws_root = Path(ws_root)
    message = str((body or {}).get("message") or "").strip() or DEFAULT_MESSAGE
    try:
        expected = _paths((body or {}).get("paths"))
        env = _route(ws_root)
        build = (body or {}).get("build", True)
        if not isinstance(build, bool):
            raise ComposeDispatchError({"error": "build must be true or false", "reason": "bad-build"}, 400)
        if not build and expected is None:  # the files checked are the files committed: the confirmed list says which
            raise ComposeDispatchError({"error": "a commit without a build needs the list of files to commit (paths)",
                                        "reason": "paths-required"}, 400)
        if env.get("source"):
            return (_start_source if build else _start_commit_only)(ws_root, env, message, expected)
        if not build:
            raise ComposeDispatchError({"error": "this workspace's commits are built by its image workflow: "
                                                 "use Commit and build", "reason": "build-needed"}, 409)
        if not (ws_root / WORKFLOW_PATH).is_file():
            raise ComposeDispatchError({"error": f"the workspace has no {WORKFLOW_PATH} to build its image with",
                                        "reason": "no-image-workflow"}, 409)
        workstream_branch(ws_root)  # main or a detached HEAD is refused before anything else is asked
        repo = github_repo(ws_root)
        token = _github_token()
        _image_environment(env)
        pushed = commit_and_push(ws_root, message, expected)
        run = dispatch_build(repo, pushed["branch"], pushed["commit"], token)
    except ComposeDispatchError as e:
        return e.body, e.status
    return {**pushed, "run_id": run["run_id"], "run_url": run["url"], "dispatched": run["dispatched"]}, 202


def build_status(ws_root: Path, commit: str | None = None) -> dict:
    """Where ``commit`` (default HEAD) is on its way to a runnable version (module docstring), read fresh:
    ``{commit, branch, head, dirty, changed, nested, pushed, phase, stages[], timed, ci[], build, image, version,
    environment, can_register, signed_in, runnable, environment_version, retry, typical_ms, message}`` (``changed``: what a commit
    would take, at HEAD). ``phase`` is one of ``idle`` (nothing built for it yet), ``building``, ``register`` (built;
    an administrator's registration makes it a version), ``needs-admin``, ``registering`` (the version is building, or
    its classes are being read back), ``ready`` and ``failed`` (``retry``: ``start``, ``register`` or None)."""
    from compose_api_client.ext import CliError

    from vivarium_workbench.lib.remote_run_compose import _backend_error, _carries_credential, _session

    ws_root = Path(ws_root)
    commit = commit or head(ws_root)
    if not _COMMIT_RE.match(commit or ""):
        raise ComposeDispatchError({"error": "commit must be a full 40-character commit", "reason": "bad-commit"}, 400)
    branch = _branch(ws_root)
    env = _route(ws_root)
    if env.get("source"):
        return _source_status(ws_root, env, commit, branch)
    repo = github_repo(ws_root)
    token = _github_token()
    runs = ci_runs(repo, commit, token)
    build = next((r for r in runs if r["builds_image"]), None)
    env = _image_environment(env)
    try:
        with _session() as session:
            repository = image_repository(env["image"])
            # Always looked up (a found image is kept): an image labelled with the commit decides, whatever the
            # newest run of the workflow is doing (a re-run, a push of the same commit to main), as for a run.
            image = image_for_commit(repository, commit, basic=_registry_basic(repository))
            signed_in = _carries_credential(session)
            versions = session.environment_versions(env["name"])
            version = commit_version(versions, image, commit)
            loaded = (version is not None and _value(version.state) == "ready"
                      and read_back(session, env["name"], version.number))
            can_register = _can_register(session, signed_in)
    except CliError as e:
        body, status = _backend_error(e)
        raise ComposeDispatchError(body, status) from e
    default = getattr(versions, "default", None)
    out: dict = {
        **_checkout_state(ws_root, commit, branch),
        "environment": env["name"], "repository": repository, "repo": repo,
        "default_version": default if isinstance(default, int) else None,
        "signed_in": signed_in, "can_register": can_register, "ci": runs,
        "build": build, "image": image, "typical_ms": _typical_or_none(repo, token),
        "version": None if version is None else {
            "number": int(version.number), "state": _value(version.state), "read_back": bool(loaded),
            "failure": version.failure if isinstance(version.failure, str) else None,
            "note": version.note if isinstance(version.note, str) else None},
    }
    out.update(_phase(out))
    return out


def _checkout_state(ws_root: Path, commit: str, branch: str | None) -> dict:
    """What the checkout says about ``commit``, whichever route builds it: whether it is HEAD, the uncommitted changes
    a build would take (HEAD only), and whether it is on ``origin/<branch>``."""
    at_head = head(ws_root) == commit
    entries, nested = _status_entries(ws_root) if at_head else ([], [])
    changed = sorted(p for _, p in entries) if at_head else None
    return {"commit": commit, "branch": branch, "head": at_head,
            "dirty": bool(changed) if changed is not None else None, "changed": changed, "nested": nested,
            "pushed": bool(branch) and branch != "HEAD" and is_pushed(ws_root, str(branch), commit)}


def _age_seconds(version: Any) -> float | None:
    """How long ago compose-api made a version (its ``created_at``, UTC), None when it says not."""
    created = getattr(version, "created_at", None)
    if not isinstance(created, datetime):
        return None
    return (datetime.now(timezone.utc) - (created if created.tzinfo else created.replace(tzinfo=timezone.utc))
            ).total_seconds()


def _compliance_or_none(session: "ComposeSession", environment: str, number: int) -> dict | None:
    """How a version's compliance cases stand, ``{cases, passed, failed, error, pending}``: shown beside the build and
    never a gate, so a report that cannot be read is None, not a failed status."""
    from compose_api_client.ext import CliError

    try:
        report = session.environment_compliance(environment, number)
    except CliError:
        return None
    states = [c.state for entry in report.entries or [] for c in entry.cases or []]
    return {"cases": len(states), **{k: states.count(k) for k in ("passed", "failed", "error", "pending")}}


def _source_status(ws_root: Path, env: dict, commit: str, branch: str | None) -> dict:
    """:func:`build_status` for the source route (module docstring), for the entry ``env`` (:func:`_route`) says
    compose-api builds from source: ``{commit, branch, head, dirty, changed, nested, pushed, route, environment, entry, signed_in, compliance,
    age, version, check, phase, stages[], timed, runnable, environment_version, retry, message}``. ``environment`` is
    None until compose-api has made the entry's mash-up. ``check`` is compose-api's answer, before anything is
    committed, to whether it would build HEAD (:func:`_would_build`), or None when it was not asked."""
    from compose_api_client.ext import CliError

    from vivarium_workbench.lib.remote_run_compose import _backend_error, _carries_credential, _session

    version, loaded, compliance, check = None, False, None, None
    try:
        with _session() as session:
            if env["mash_up"]:
                versions = session.environment_versions(env["mash_up"])
                version = route_source_version(versions, env["entry"].id, ws_root, commit)
            if version is not None and _value(version.state) == "ready":
                loaded = read_back(session, env["mash_up"], version.number)
                compliance = _compliance_or_none(session, env["mash_up"], version.number)
            signed_in = _carries_credential(session)
            state = _checkout_state(ws_root, commit, branch)
            if version is None and signed_in and state["head"]:
                check = _would_build(session, env["entry"], commit, branch, pushed=state["pushed"])
    except CliError as e:
        body, status = _backend_error(e)
        raise ComposeDispatchError(body, status) from e
    out: dict = {
        **state, "route": "source", "check": check, "environment": env["mash_up"],
        "entry": env["entry"].id, "signed_in": signed_in, "compliance": compliance,
        "age": _age_seconds(version) if version is not None else None,
        "version": None if version is None else {
            "number": int(version.number), "state": _value(version.state), "read_back": bool(loaded),
            "commit": entry_commit(version, env["entry"].id),
            "locked": isinstance(version.lock_sha256, str) and bool(version.lock_sha256),
            "builder": _built_on_github(version),
            "restricted": isinstance(version.restricted_to, str),
            "failure": version.failure if isinstance(version.failure, str) else None,
            "note": version.note if isinstance(version.note, str) else None}}
    out.update(_source_phase(out))
    return out


def _would_build(session: "ComposeSession", entry: Any, commit: str, branch: str | None, *,
                 pushed: bool) -> dict | None:
    """compose-api's answer to whether it would build ``entry`` at ``commit`` for this caller, asked before the person
    commits (``POST /registry/mash-ups/versions/check``, which makes nothing): ``{would_build: True}``, or
    ``{would_build: False, reason, error}`` in :func:`_source_refusal`'s words. What it turns on (the caller's role,
    a private entry) is the same for the commit Commit and build then makes. Only compose-api's lasting answers are a
    refusal here (403, 422: the page greys the button out, and an idle card is not asked again); one that passes by
    itself (429: versions still building), a failed call, or a compose-api without the check (404) is None, as is not
    asking: a branch Commit and build never commits to, or the entry's own pinned commit (nothing moves, and the
    registry's version runs it). Commit and build is then answered by compose-api at the click."""
    from compose_api_client.ext import CliError, ForbiddenError, InvalidRequestError

    pinned = getattr(entry, "commit", None)
    if (not branch or branch == "HEAD" or work_state.is_protected_branch(branch)
            or (isinstance(pinned, str) and pinned.lower() == commit)):
        return None
    try:
        session.check_mash_up_version({entry.id: {"branch": branch, "commit": commit}})
    except (ForbiddenError, InvalidRequestError) as e:
        body, _ = _source_refusal(e, entry.id, {"commit": commit, "branch": branch}, pushed=pushed, session=session)
        return {"would_build": False, "reason": body.get("reason"), "error": body.get("error")}
    except CliError:
        return None
    return {"would_build": True}


def _built_on_github(version: Any) -> bool:
    """Whether compose-api built (or builds) ``version`` on its builder repository's GitHub runners: its spec records
    ``builder``, as compose-api records it for every builder version."""
    spec = getattr(version, "spec", None)
    return isinstance(getattr(spec, "additional_properties", {}).get("builder"), dict)


def _compliance_note(c: dict | None) -> str:
    if not c or not c["cases"]:
        return ""
    if c["pending"]:
        return f"; compliance: {c['pending']} of {c['cases']} cases still running"
    bad = c["failed"] + c["error"]
    return (f"; compliance: {bad} of {c['cases']} cases did not pass" if bad
            else f"; compliance: all {c['cases']} cases passed")


def _source_phase(s: dict) -> dict:
    """The source route's ``phase``, ``stages`` (:data:`SOURCE_STAGES`, each ``{key, label, state}``), ``timed``,
    ``runnable``, ``environment_version``, ``retry`` and ``message`` from the facts :func:`_source_status` read, in the
    vocabulary every route shares (:data:`PHASES`): ``locking``, ``building`` and the read-back of a built version's
    classes are ``building``. Runnable only when the version is ``ready`` with its classes read back, which a run then
    names; the state of its compliance cases is shown beside it, and decides nothing here. A version in progress for
    longer than :data:`SOURCE_BUILD_TIMEOUT` is ``failed`` (stuck), with no retry: asking again would find the same
    version. A builder version (:data:`BUILDER_STAGES`) is never called stuck here: compose-api fails its GitHub run
    itself, once GitHub says the run ended or at its deadline (``builder_run_deadline_seconds``, a day by default), and
    pulls its image again after a restart. No phase here asks for an
    administrator: the phases are idle, building, ready and failed."""
    order = [k for k, _ in SOURCE_STAGES]
    version = s["version"]
    builder = version is not None and version.get("builder", False)
    state = version["state"] if version is not None else None
    name = f"{s['environment']}@{version['number']}" if version is not None else None
    done: list[str] = []
    active = failed = retry = None
    in_progress = version is not None and (state in ("resolving", "building")
                                           or (state == "ready" and not version["read_back"]))
    stuck = in_progress and not builder and s["age"] is not None and s["age"] > SOURCE_BUILD_TIMEOUT
    if state == "ready" and version["read_back"]:
        running = bool(s["compliance"] and s["compliance"]["pending"])
        phase, done, active = "ready", [k for k in order if not (running and k == "compliance")], (
            "compliance" if running else None)
        built = version.get("commit")
        since = (f": only studies and investigations changed since its build ({built[:7]})"
                 if built and built != s["commit"] else "")
        message = f"{name} runs this commit{since}{_compliance_note(s['compliance'])}"
    elif state in ("failed", "retired"):
        # compose-api starts a failed or retired version again when its maker asks for the same commit again; a version
        # that is nobody's own (the shared default) it answers as it is, so only a maker's own is offered again.
        locked = version["locked"]
        phase, done, failed = "failed", order[:2] if locked else order[:1], "building" if locked else "locking"
        retry = "start" if version["restricted"] else None
        why = (f"compose-api could not make {name} ready: {version.get('failure') or 'no reason given'}"
               if state == "failed" else f"{name}, this commit's version, was retired on compose-api")
        message = why + ("; Commit and build asks for it again" if retry else
                         "; it is not yours to start again: a new commit builds its own version")
    elif stuck and state == "ready":
        phase, done, failed = "failed", order[:3], "ready"
        message = (f"{name} is built, but compose-api has not read its classes back after {int(s['age'] // 60)} "
                   "minutes, so a run cannot name it; asking again would find the same version, and a new commit "
                   "builds its own")
    elif stuck:
        phase, done, failed = "failed", order[:1] if state == "resolving" else order[:2], (
            "locking" if state == "resolving" else "building")
        message = (f"{name} is still {state} after {int(s['age'] // 60)} minutes, so compose-api may have lost its "
                   "build (a restart does): it then ends it as failed, and Commit and build asks for it again; a new "
                   "commit builds its own version meanwhile")
    elif state == "resolving":
        phase, done, active = "building", order[:1], "locking"
        message = (f"{name}: GitHub's runners are locking the packages and building the image" if builder
                   else f"{name}: compose-api is locking the packages")
    elif state == "building":
        phase, done, active = "building", order[:2], "building"
        message = (f"{name}: compose-api is pulling the image GitHub built" if builder
                   else f"{name}: compose-api is building the image")
    elif state == "ready":
        phase, done, active = "building", order[:3], "ready"
        message = f"{name} is built; compose-api is reading its classes back"
    else:
        refused = s.get("check") and not s["check"]["would_build"]
        phase, message = "idle", (f"Commit and build would be refused: {s['check']['error']}" if refused
                                  else "nothing is built for this commit yet")
        done = order[:1] if s["pushed"] else []
    stages = [{"key": k, "label": label,
               "state": "failed" if k == failed else "done" if k in done else "active" if k == active else "pending"}
              for k, label in (BUILDER_STAGES if builder else SOURCE_STAGES)]
    return {"phase": phase, "stages": stages, "timed": None, "runnable": phase == "ready", "retry": retry,
            "environment_version": version["number"] if phase == "ready" else None, "message": message}


def _typical_or_none(repo: str, token: str) -> int | None:
    """:func:`typical_build_ms`, or None when GitHub cannot say: it only paces the bar, never fails the status."""
    try:
        return typical_build_ms(repo, token)
    except ComposeDispatchError:
        return None


def _phase(s: dict) -> dict:
    """``phase``, ``stages`` (each ``{key, label, state}``: done, active, failed or pending), ``timed``, ``runnable``,
    ``environment_version``, ``retry`` and ``message`` from the facts :func:`build_status` read. Runnable only when
    compose-api's version is ``ready`` with its classes read back: what a run then names (:func:`head_version`)."""
    order = [k for k, _ in STAGES]
    done: list[str] = ["pushed"] if s["pushed"] else []
    active = failed = retry = None
    build, image, version = s["build"], s["image"], s["version"]
    env = s["environment"]
    message = None
    state = version["state"] if version is not None else None
    if version is not None and state == "ready" and version.get("read_back"):
        phase, done = "ready", order[:]
        message = f"{env}@{version['number']} runs this commit"
    elif version is not None and state == "failed":
        phase, done, failed, retry = "failed", order[:3], "registered", "register"
        message = (f"compose-api could not make {env}@{version['number']} ready: {version.get('failure') or 'no reason'}"
                   "; registering the image again builds it again")
    elif version is not None and state == "retired":
        phase, done, failed = "failed", order[:3], "registered"
        message = (f"{env}@{version['number']}, this commit's version, was retired on compose-api; an environment "
                   "administrator decides whether it comes back")
    elif version is not None:
        phase, done, active = "registering", order[:4], "ready"
        message = (f"{env}@{version['number']} is ready; compose-api is reading its classes back" if state == "ready"
                   else f"{env}@{version['number']} is {state} (compose-api fetches the image)")
    elif image is not None and image.get("revision") == s["commit"]:
        # The commit's image exists (its label checked): it decides, whatever the newest run of the workflow does.
        if s["can_register"]:
            phase, done, active = "register", ["pushed", "build", "image"], "registered"
            message = f"{image['ref']} is ready to register as a new version of {env}"
        else:
            phase, done, failed = "needs-admin", ["pushed", "build", "image"], "registered"
            message = (f"registering {image['ref']} as a version of {env} needs a compose-api environment administrator"
                       + ("" if s["signed_in"] else " (and this workbench is not signed in to compose-api)"))
    elif build is not None and build["conclusion"] is None:
        phase, done, active = "building", ["pushed"], "build"
        step = build.get("current_step")
        message = (f"{build['name']}: step {build.get('steps_done', 0)} of {build.get('steps_total') or '?'}"
                   + (f" ({step})" if step else ""))
    elif build is not None and build["conclusion"] != "success":
        phase, done, failed, retry = "failed", ["pushed"], "build", "start"
        where = build.get("failed_step") or ("GitHub could not start the workflow" if not build.get("steps_total")
                                             else build["conclusion"])
        message = f"{build['name']} {build['conclusion']}: {where}"
    elif image is not None:
        phase, done, failed = "failed", ["pushed", "build"], "image"
        message = (f"{image['ref']} says it was built from {image.get('revision') or 'an unnamed commit'} "
                   f"({REVISION_LABEL}), not {s['commit']}: it is not registered")
    elif build is not None:
        phase, done, failed = "failed", ["pushed", "build"], "image"
        message = (f"the build succeeded but pushed no {s['repository']}:sha-{s['commit']}: does the workflow push a "
                   "dispatched run's image with that tag?")
    else:
        phase = "idle"
        message = "nothing is built for this commit yet"
    stages = [{"key": k, "label": label,
               "state": "failed" if k == failed else "done" if k in done else "active" if k == active else "pending"}
              for k, label in STAGES]
    return {"phase": phase, "stages": stages, "timed": TIMED_STAGE, "runnable": phase == "ready", "retry": retry,
            "environment_version": version["number"] if phase == "ready" else None, "message": message}


def _store_busy(e: Exception) -> ComposeDispatchError:
    """The compose-api client's credential store refused for now (``StorageError``: a session another process holds
    past the client's 30 s, a keychain locked for a moment). It clears by itself, so it is a 503 the page asks again,
    as a run's own polling retries it (``remote_run_compose._through_store_failures``), never the permanent 409
    ``sign-in-setup`` a broken CLI configuration is."""
    return ComposeDispatchError({"error": f"the compose-api sign-in could not be read just now ({e}); asking again",
                                 "reason": "credential-store-busy"}, 503)


def status(ws_root: Path, commit: str | None = None) -> tuple[dict, int]:
    """``GET /api/compose-build/status?commit=``: :func:`build_status`, or the refusal (a credential store busy for
    now is a 503: :func:`_store_busy`)."""
    from compose_api_client.ext import StorageError

    try:
        return build_status(Path(ws_root), commit or None), 200
    except ComposeDispatchError as e:
        cause = e.__cause__
        if isinstance(cause, StorageError):
            busy = _store_busy(cause)
            return busy.body, busy.status
        return e.body, e.status


def register(ws_root: Path, body: dict) -> tuple[dict, int]:
    """``POST /api/compose-build/register {commit}``: make the version for the commit's image, as the signed-in caller.
    The image must be the commit's (its revision label). compose-api answers 201 for a new version and 200 with the
    existing one for the same image (a failed one is built again), so a second call makes nothing new.
    ``({environment, number, state, image}, 201)``; 401 not signed in, 403 ``needs-admin`` (neither an environment
    administrator nor allowed a user version of this environment: the image is named, for an administrator to
    register), 409 no such image for the commit, or compose-api's 409 (the image is another user's version), 422
    compose-api's refusal in its own words (for a user version, the image's provenance is not proven), 429 too many of
    the caller's versions building."""
    from compose_api_client.ext import (
        ApiError,
        CliError,
        ForbiddenError,
        RateLimitedError,
        UncertainOutcomeError,
    )

    from vivarium_workbench.lib.remote_run_compose import _backend_error, _session

    ws_root = Path(ws_root)
    commit = str((body or {}).get("commit") or "").strip()
    if not _COMMIT_RE.match(commit):
        return {"error": "commit must be a full 40-character commit", "reason": "bad-commit"}, 400
    try:
        repo = github_repo(ws_root)
        with _session() as session:
            env = _environment(session, ws_root)
            repository = image_repository(env["image"])
            image = image_for_commit(repository, commit, basic=_registry_basic(repository))
            if image is None or image.get("revision") != commit:
                return {"error": f"there is no image of {commit} to register (sha-{commit}, labelled with the commit)",
                        "reason": "no-image"}, 409
            note = f"{NOTE_PREFIX} {repo}@{commit}"
            try:
                version = session.create_environment_version(env["name"], image=image["ref"], note=note)
            except ForbiddenError:
                # compose-api's 403 here has one meaning (its contract): no administrator, and no user version of this
                # environment (it takes none, or compose-api allows none). The client keeps no text of the answer.
                return {"error": f"compose-api takes versions of {env['name']} from environment administrators only "
                                 f"(it takes no user versions of it): ask one to run `compose-api environments create "
                                 f"{env['name']} --image {image['ref']} --note \"{note}\"`", "reason": "needs-admin",
                        "image": image["ref"]}, 403
            except UncertainOutcomeError:
                return {"error": "compose-api failed while making the version: it may exist (the status shows it if "
                                 "it does), or, for a user version, GitHub, the image registry or Sigstore could not be "
                                 "asked and nothing was recorded", "reason": "uncertain", "image": image["ref"]}, 502
            except RateLimitedError:
                # For this route compose-api answers 429 only to a user version over its building cap; a proxy's
                # rate limit reads the same, so both are said.
                return {"error": "compose-api asked to wait (HTTP 429): for a user version, too many of yours are "
                                 "building; register again once one of them is ready or failed",
                        "reason": "too-many-building",
                        "image": image["ref"]}, 429
            except ApiError as e:
                if e.status_code not in (409, 422):
                    raise
                # compose-api's own words (the client keeps the answer's ``detail``): for a user version, why its
                # provenance is not proven, or whose version the image already is.
                return {"error": f"compose-api refused the version (HTTP {e.status_code}): {e.detail}",
                        "reason": "refused", "image": image["ref"]}, e.status_code
    except ComposeDispatchError as e:
        return e.body, e.status
    except CliError as e:
        return _backend_error(e)
    return {"environment": env["name"], "number": version.number, "state": _value(version.state),
            "image": image["ref"]}, 201
