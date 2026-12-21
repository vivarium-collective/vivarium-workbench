"""What a compose-api build installs, and which earlier commit's version therefore still runs a commit.

compose-api installs a registry entry's package from git at one commit and never reads the rest of the repository: a
study or investigation is exported on the person's own machine and travels in the run's upload
(``remote_run_compose.export_document``, ``workspace_files``). So a commit that changes only the workspace's *content*
is run by the version built before it, and needs no build of its own (docs/backend-compose-api.md, "Building a
commit").

The rule is conservative, because a wrongly skipped build is the failure to avoid. Only a path under the workspace's
studies, investigations or reports directory (as ``workspace.yaml``'s ``layout:`` names them) is content, and not one
that sits inside a Python package (any ancestor directory with an ``__init__.py``: package data is installed), nor a
symlink or submodule. Every other path, and every path or git answer this module cannot judge, is a build input. All
paths here are relative to the repository's root, as ``git status`` and ``git diff`` print them.
"""
from __future__ import annotations

import logging
import os
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path

log = logging.getLogger(__name__)

#: The layout directories whose files a build never installs (``viva_workspace.paths`` names).
CONTENT_DIRS = ("studies", "investigations", "reports")
#: Layout directories a build installs from or runs; a content directory that holds or sits in one is not content.
CODE_DIRS = ("package", "composites", "scripts")
#: How many commits back from a commit the walk looks for a version that runs it; an older version is not its own.
CONTENT_WALK_LIMIT = 50
_GIT_TIMEOUT = 30
#: Git file modes that are never content: a symlink and a submodule.
_SPECIAL_MODES = ("120000", "160000")
#: ``(top level, ancestor, commit, content dirs) -> whether they differ in content only`` (commits never change).
_VERDICTS: dict[tuple[str, str, str, tuple[str, ...]], bool] = {}


def _git(top: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(top), *args], capture_output=True, text=True, timeout=_GIT_TIMEOUT)


def _top(ws_root: Path) -> Path | None:
    r = _git(Path(ws_root), "rev-parse", "--show-toplevel")
    return Path(r.stdout.strip()).resolve() if r.returncode == 0 and r.stdout.strip() else None


def content_prefixes(ws_root: Path, top: Path) -> tuple[str, ...]:
    """The content directories as repository-relative prefixes with a trailing ``/``. A directory laid out outside the
    repository is skipped, and so is one that is the repository's root (everything would be content), or that holds, or
    sits inside, a directory a build installs from (:data:`CODE_DIRS`): when unsure, it counts as a build input."""
    from viva_core.workspace_paths import WorkspacePaths

    try:
        wp = WorkspacePaths.load(Path(ws_root))
    except Exception:  # noqa: BLE001 - an unparseable workspace.yaml: the default layout, as everywhere else
        wp = WorkspacePaths.from_config(Path(ws_root), {})

    def rel(name: str) -> str | None:
        try:
            return wp.dir(name).resolve().relative_to(top).as_posix()
        except (ValueError, KeyError, OSError):
            return None

    code = [r for r in (rel(n) for n in CODE_DIRS) if r]

    def overlaps(a: str, b: str) -> bool:
        return a == b or a == "." or b == "." or a.startswith(b + "/") or b.startswith(a + "/")

    found: list[str] = []
    for name in CONTENT_DIRS:
        r = rel(name)
        if r and r != "." and not any(overlaps(r, c) for c in code):
            found.append(r + "/")
    return tuple(sorted(set(found)))


def _is_content(path: str, prefixes: tuple[str, ...], has_file: Callable[[str], bool]) -> bool:
    if not any(path.startswith(p) for p in prefixes):
        return False
    parts = path.split("/")[:-1]
    return not any(has_file(("/".join(parts[:i]) + "/" if i else "") + "__init__.py") for i in range(len(parts) + 1))


#: ``(top level, commit) -> every ``__init__.py`` in that commit's tree`` (a commit never changes).
_PACKAGE_MARKERS: dict[tuple[str, str], frozenset[str]] = {}


def _markers(top: Path, commit: str) -> frozenset[str] | None:
    """Every ``__init__.py`` in ``commit``'s tree, from one ``git ls-tree``. None when git cannot say (a missing object in
    a shallow clone, a timeout): the caller then treats every path as possibly inside a package, which a build installs."""
    key = (str(top), commit)
    if key not in _PACKAGE_MARKERS:
        try:
            r = _git(top, "ls-tree", "-r", "-z", "--name-only", commit)
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("could not list %s's files: %s", commit[:7], e)
            return None
        if r.returncode != 0:
            return None
        _PACKAGE_MARKERS[key] = frozenset(f for f in r.stdout.split("\0") if f.rsplit("/", 1)[-1] == "__init__.py")
    return _PACKAGE_MARKERS[key]


def _at_commit(top: Path, commit: str) -> Callable[[str], bool]:
    """Whether a file named ``__init__.py`` exists at ``commit``. A tree that cannot be read is "it exists"."""
    found = _markers(top, commit)
    return lambda path: found is None or path in found


def _raw(top: Path, *args: str) -> list[tuple[str, bool]] | None:
    """``[(path, special)]`` from ``git diff[-index] --raw -z`` (both sides of a rename); ``special``: a symlink or
    submodule on either side. Submodule changes are asked for explicitly: a user's ``diff.ignoreSubmodules`` or a
    ``.gitmodules`` ``ignore`` would otherwise hide a gitlink that moved. None when git cannot say."""
    r = _git(top, *args[:1], "--raw", "-z", "--no-renames", "--no-abbrev", "--ignore-submodules=none", *args[1:])
    if r.returncode != 0:
        return None
    fields = r.stdout.split("\0")
    out: list[tuple[str, bool]] = []
    for i in range(0, len(fields) - 1, 2):
        meta = fields[i].lstrip(":").split()
        if len(meta) >= 2 and fields[i + 1]:
            out.append((fields[i + 1], any(m in _SPECIAL_MODES for m in meta[:2])))
    return out


def build_input_paths(ws_root: Path, paths: list[str]) -> list[str]:
    """The ``paths`` (as ``git status`` lists them, relative to the repository's root; uncommitted) that a build
    installs. A path under a package that is not yet committed counts through the working tree's own ``__init__.py``;
    a path that is, or was at HEAD, a symlink or submodule counts."""
    try:
        top = _top(ws_root)
        if top is None:
            return sorted(paths)
        prefixes = content_prefixes(ws_root, top)
        head = _git(top, "rev-parse", "HEAD")
        head_has = _at_commit(top, head.stdout.strip() if head.returncode == 0 and head.stdout.strip() else "HEAD")
        tracked = _raw(top, "diff-index", "HEAD")
    except (OSError, subprocess.SubprocessError) as e:  # not knowing is "a build installs it"
        log.warning("could not tell which changed files a build installs: %s", e)
        return sorted(paths)
    if tracked is None:
        return sorted(paths)
    special = {p for p, is_special in tracked if is_special}

    def has_file(p: str) -> bool:
        return (top / p).exists() or head_has(p)

    return sorted(p for p in paths
                  if not _is_content(p, prefixes, has_file) or p in special or os.path.islink(top / p))


def content_only_commits(ws_root: Path, commit: str, among: Iterable[str] | None = None) -> list[str]:
    """``[commit, ...]``: the commit, then those of its last :data:`CONTENT_WALK_LIMIT` ancestors (nearest first) that
    differ from it in content only, so the version built from one of them runs the commit's installed code. Trees are
    compared, never the commit list: a merge counts for what it changes, and a change that was reverted counts for
    nothing. ``among`` limits the ancestors compared to those the caller could use (the commits its versions were built
    from, as full or abbreviated ids), which is all but one git call per candidate. Any failure to read git leaves that
    ancestor out, which is "needs its own build"."""
    top = _top(ws_root)
    if top is None:
        return [commit]
    prefixes = content_prefixes(ws_root, top)
    try:
        r = _git(top, "rev-list", f"--max-count={CONTENT_WALK_LIMIT + 1}", commit)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not walk %s's history for a version that runs it: %s", commit[:7], e)
        return [commit]
    if r.returncode != 0:
        return [commit]
    wanted = list(among) if among is not None else None
    found = [commit]
    for a in [c for c in r.stdout.split() if c != commit][:CONTENT_WALK_LIMIT]:
        if wanted is not None and not any(a.startswith(w) or w.startswith(a) for w in wanted if w):
            continue
        if _differs_in_content_only(top, prefixes, a, commit):
            found.append(a)
    return found


def _differs_in_content_only(top: Path, prefixes: tuple[str, ...], a: str, commit: str) -> bool:
    key = (str(top), a, commit, prefixes)
    if key not in _VERDICTS:
        try:
            changed = _raw(top, "diff", a, commit)
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("could not compare %s with %s: %s", a[:7], commit[:7], e)
            return False  # an answer that failed is not kept: the next call asks again
        if changed is None:
            return False
        if _markers(top, a) is None or _markers(top, commit) is None:
            return False  # a tree that could not be read is not kept either: the next call asks again
        at_a, at_c = _at_commit(top, a), _at_commit(top, commit)
        _VERDICTS[key] = all(not special and _is_content(p, prefixes, lambda f: at_a(f) or at_c(f))
                             for p, special in changed)
    return _VERDICTS[key]
