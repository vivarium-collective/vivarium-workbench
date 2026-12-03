"""Reconstructable environment fingerprint for a run's manifest.

``compute_env()`` captures just enough about the surrounding software
environment — the workspace's git HEAD (+ dirty flag + branch), key simulation
packages' versions (+ the commit each one's install record names: a git
install's, or an editable checkout's HEAD), a hash of the workspace's ``uv.lock``, the Python/platform strings,
and the caller's already-computed cache fingerprint — that a rerun can tell
whether it executed under materially the same environment as the original run.

**Canonical shape (keep in sync by hand).** This produces the SAME env shape and
the SAME ``env_id`` algorithm as the engine's
``discovery_engine.study.run_registry.capture_environment`` / ``env_id`` — the
single canonical definition. The workbench keeps its own implementation (rather
than importing it) only because it pins discovery-engine from a PyPI *release*,
which may lag the engine's git main where that API landed; the key set is pinned
in ``tests/test_env_fingerprint.py`` so the two cannot silently drift. When the
pinned engine release carries ``capture_environment``, collapse this to a thin
delegation.

Every field is independently best-effort: a lookup failure degrades that one
field to ``None`` rather than raising, so environment capture can never block a
run from being recorded. ``env_id()`` folds an env dict into a short, stable,
order-independent digest so two runs' environments compare with one string
equality check instead of a deep dict diff.
"""
from __future__ import annotations

import hashlib
import json
import platform
from pathlib import Path

# The canonical package set (matches the engine's framework list + the
# workbench's domain package). Each is captured best-effort: a package not
# installed simply comes back absent rather than raising.
_SIM_PACKAGES = (
    "v2ecoli", "process-bigraph", "bigraph-schema", "bigraph-loom",
    "viva-discovery-engine", "vivarium-workbench", "viva-emitters", "viva-superpowers",
)
# dist -> import name where it isn't just dist.replace("-", "_").
_IMPORT_NAME = {"viva-discovery-engine": "discovery_engine"}


def _git_out(ws_root, *args) -> str | None:
    """Best-effort ``git -C ws_root <args>`` stdout (stripped), else None."""
    if ws_root is None:
        return None
    try:
        import subprocess
        r = subprocess.run(["git", "-C", str(ws_root), *args],
                           capture_output=True, text=True, timeout=5, check=False)
        return (r.stdout.strip() or None) if r.returncode == 0 else None
    except Exception:  # noqa: BLE001 — best-effort provenance, never fatal
        return None


def _workspace_dirty(ws_root) -> bool | None:
    """True/False from ``git status --porcelain`` (None if not resolvable). A
    dirty tree means the commit alone does not faithfully reproduce the run."""
    if ws_root is None:
        return None
    try:
        import subprocess
        r = subprocess.run(["git", "-C", str(ws_root), "status", "--porcelain"],
                           capture_output=True, text=True, timeout=5, check=False)
        return bool(r.stdout.strip()) if r.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def _own_import_names(dist_obj) -> list[str]:
    """Top-level import names among the files the distribution installed (its RECORD, and top_level.txt when its
    build wrote one). An editable install's files are its loaders, though setuptools' top_level.txt still lists its
    import names. Never raises."""
    import inspect
    names: set[str] = set()
    try:
        for f in dist_obj.files or ():
            parts = f.parts
            if parts and ".." not in parts:
                names.add(parts[0] if len(parts) > 1 else (inspect.getmodulename(parts[0]) or ""))
        names.update((dist_obj.read_text("top_level.txt") or "").split())
    except Exception:  # noqa: BLE001
        pass
    return sorted(n for n in names
                  if n.isidentifier() and n != "__pycache__" and not n.startswith("__editable__"))


def _module_origins(names) -> list[str] | None:
    """The files the top-level ``names`` that resolve would be imported from, located without running any code
    (``find_spec`` of a top-level name; a dotted name, whose parent ``find_spec`` would import, is skipped). None when
    a lookup fails (a module in ``sys.modules`` without a spec, say): then what an import would run is unknown."""
    import importlib.util
    origins = []
    for name in names:
        if "." in name:
            continue
        try:
            spec = importlib.util.find_spec(name)
        except Exception:  # noqa: BLE001
            return None
        if spec is not None and spec.origin and spec.origin not in ("built-in", "frozen"):
            origins.append(spec.origin)
    return origins


def _git_clean(repo, paths) -> bool:
    """Whether git reports no change in ``repo`` under ``paths``: nothing modified, staged or untracked (ignored files
    aside), whatever the repository's own status settings. Takes no lock in the checkout. False when git cannot
    tell."""
    try:
        import subprocess
        r = subprocess.run(["git", "--no-optional-locks", "-C", str(repo), "status", "--porcelain",
                            "--untracked-files=normal", "--", *map(str, paths)],
                           capture_output=True, text=True, timeout=5, check=False)
        return r.returncode == 0 and not r.stdout.strip()
    except Exception:  # noqa: BLE001
        return False


def _is_installed_file(dist_obj, origin: str) -> bool:
    """Whether ``origin`` is one of the files the distribution installed (its RECORD)."""
    try:
        target = Path(origin).resolve()
        return any(Path(dist_obj.locate_file(f)).resolve() == target
                   for f in (dist_obj.files or ()) if f.name == target.name)
    except Exception:  # noqa: BLE001
        return False


def _file_url_path(url) -> Path | None:
    """The local path a ``file:`` URL names (percent-decoded, a Windows drive kept), or None."""
    try:
        from urllib.parse import urlsplit
        from urllib.request import url2pathname
        parts = urlsplit(str(url or ""))
        return Path(url2pathname(parts.path)).resolve() if parts.scheme == "file" else None
    except Exception:  # noqa: BLE001
        return None


def _package_git_sha(dist: str) -> str | None:
    """The commit ``dist``'s installed code came from, as its install record says (PEP 610 ``direct_url.json``,
    written by uv and pip), checked against the code an import would run:

    - a git install: the commit its installer resolved (``vcs_info.commit_id``), when each of the package's own
      import names (from its installed files) that resolves points at a file it installed. Another copy earlier on
      ``sys.path`` (the workspace root, which the workbench puts first, can hold one) runs instead, so then None;
    - an editable install: the HEAD of the checkout the record names, when the package imports from inside that
      checkout under every import name its installed files list (else under the conventional name), git tracks it
      there (an untracked folder inside another repository would get that repository's commit), and its files there
      have no uncommitted change (else HEAD is not the code that runs);
    - anything else (a wheel from an index, a non-editable build of a local folder, an archive), or a lookup that
      fails: None.

    Never asks git about the folder a module merely sits in, and runs none of the package's code. Never raises."""
    try:
        from importlib.metadata import distribution
        dist_obj = distribution(dist)
        raw = dist_obj.read_text("direct_url.json")
        record = json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001 — best-effort provenance, never fatal
        return None
    if not isinstance(record, dict):
        return None
    own = _own_import_names(dist_obj)
    vcs = record.get("vcs_info")
    if isinstance(vcs, dict):
        commit = vcs.get("commit_id")
        if not (vcs.get("vcs") == "git" and isinstance(commit, str) and commit):
            return None
        origins = _module_origins(own)
        if origins is None or not all(_is_installed_file(dist_obj, origin) for origin in origins):
            return None
        return commit
    dir_info = record.get("dir_info")
    if not (isinstance(dir_info, dict) and dir_info.get("editable") is True):
        return None
    checkout = _file_url_path(record.get("url"))
    origins = _module_origins(own)
    if origins is None or checkout is None:
        return None
    # An editable install's own files are its loaders (skipped) and, from some build backends (top_level.txt), its
    # import names. With no import name among them, its code is looked for under the conventional name.
    code = [origin for origin in origins if not _is_installed_file(dist_obj, origin)]
    if not code:
        code = _module_origins([_IMPORT_NAME.get(dist, dist.replace("-", "_"))])
        if not code:
            return None
    try:
        modules = [Path(origin).resolve() for origin in code]
        if not all(module.is_relative_to(checkout) for module in modules):
            return None
    except Exception:  # noqa: BLE001
        return None
    if _git_out(checkout, "ls-files", "--error-unmatch", "--", *map(str, modules)) is None:
        return None
    if not _git_clean(checkout, [m.parent if m.name == "__init__.py" else m for m in modules]):
        return None
    return _git_out(checkout, "rev-parse", "HEAD")


def _sim_package_info(dist: str) -> dict:
    version = None
    try:
        from importlib.metadata import version as _pkg_version
        version = _pkg_version(dist)
    except Exception:  # noqa: BLE001
        version = None
    git_sha = _package_git_sha(dist)
    return {"version": version, "git_sha": git_sha}


def _lockfile_hash(ws_root) -> str | None:
    if ws_root is None:
        return None
    try:
        lock = Path(ws_root) / "uv.lock"
        return hashlib.sha256(lock.read_bytes()).hexdigest()[:16] if lock.is_file() else None
    except Exception:  # noqa: BLE001
        return None


def compute_env(*, ws_root=None, cache_fingerprint=None, extra_packages=None) -> dict:
    """Best-effort snapshot of the environment a run executed under — the canonical
    shape ``{workspace_commit, dirty, branch, sim_packages:{dist:{version,git_sha}},
    lockfile_hash, python, platform, cache_fingerprint}`` (identical to the engine's
    ``capture_environment``). Every field degrades to ``None`` on failure — never
    raises. ``cache_fingerprint`` is a caller-supplied value, passed straight
    through. ``extra_packages`` adds dists beyond the framework set (e.g. a study's
    declared simulator) so the recorded env captures what that run actually used.
    """
    sim_packages: dict[str, dict] = {}
    for dist in dict.fromkeys(list(_SIM_PACKAGES) + list(extra_packages or [])):
        try:
            info = _sim_package_info(dist)
        except Exception:  # noqa: BLE001
            info = {"version": None, "git_sha": None}
        if info["version"] is not None or info["git_sha"] is not None:
            sim_packages[dist] = info

    try:
        py = platform.python_version()
    except Exception:  # noqa: BLE001
        py = None
    try:
        plat = platform.platform()
    except Exception:  # noqa: BLE001
        plat = None

    return {
        "workspace_commit": _git_out(ws_root, "rev-parse", "HEAD"),
        "dirty": _workspace_dirty(ws_root),
        "branch": _git_out(ws_root, "rev-parse", "--abbrev-ref", "HEAD"),
        "sim_packages": sim_packages,
        "lockfile_hash": _lockfile_hash(ws_root),
        "python": py,
        "platform": plat,
        "cache_fingerprint": cache_fingerprint,
    }


def env_id(env: dict) -> str:
    """Stable 16-hex sha256 digest of ``env`` (order-independent via sorted keys).
    The same algorithm as the engine's ``env_id`` so a run's id is identical
    whichever writer recorded its environment."""
    payload = json.dumps(env, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]
