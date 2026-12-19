"""Read-only per-study version record (Project A).

Surfaces the history that already exists for a study: the git commits that
touched its ``study.yaml`` and declared model files, and (in later tasks) its
runs. **Read-only** — this module only ever invokes ``git`` with ``rev-parse``,
``log``, ``show`` and ``diff``; it never writes to the workspace or its git.

A non-git workspace, a never-committed study, or any git error degrades to an
empty result — never raises to the caller.
"""
from __future__ import annotations

import datetime
import re
import subprocess
from pathlib import Path

import yaml

from viva_core.workspace_paths import WorkspacePaths

from .simulations_index import list_simulations

# Record / unit separators for a robustly parseable `git log` format.
_RS = "\x1e"
_US = "\x1f"

# A git ref we are willing to pass to git: shas, branch/tag names, HEAD~N, etc.
# Deliberately excludes anything that could be read as an option (no leading '-')
# or shell/path trickery.
_REF_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._/~^-]{0,199}$")


def _git(ws_root: Path, *args: str, timeout: int = 10) -> tuple[int, str]:
    """Run ``git -C <ws_root> <args>`` read-only. Returns (returncode, stdout).

    Any failure to even run git (missing binary, timeout) returns (1, "").
    """
    try:
        p = subprocess.run(
            ["git", "-C", str(ws_root), *args],
            capture_output=True, text=True, timeout=timeout,
        )
        return p.returncode, p.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def is_git_workspace(ws_root: Path) -> bool:
    """True when ws_root is inside a git work tree."""
    rc, out = _git(ws_root, "rev-parse", "--is-inside-work-tree", timeout=5)
    return rc == 0 and out.strip() == "true"


def _rel(ws_root: Path, p: Path) -> str:
    try:
        return p.relative_to(ws_root).as_posix()
    except ValueError:
        return p.as_posix()


def study_tracked_paths(ws_root: Path, slug: str) -> list[str]:
    """Repo-relative paths whose history *is* this study's history.

    Always the study's ``study.yaml`` (when present), plus the directory of each
    declared ``baseline[].composite`` that resolves to a real composites dir.
    Best-effort: an unresolvable composite is simply omitted.
    """
    wp = WorkspacePaths.load(ws_root)
    study_yaml = wp.study_dir(slug) / "study.yaml"
    paths: list[str] = []
    if study_yaml.exists():
        paths.append(_rel(ws_root, study_yaml))
    else:
        return paths
    try:
        spec = yaml.safe_load(study_yaml.read_text(encoding="utf-8")) or {}
        for arm in spec.get("baseline") or []:
            cid = arm.get("composite") if isinstance(arm, dict) else None
            if not cid:
                continue
            cdir = wp.composites / str(cid)
            if cdir.exists():
                rel = _rel(ws_root, cdir)
                if rel not in paths:
                    paths.append(rel)
    except Exception:
        pass
    return paths


def study_commit_history(ws_root: Path, slug: str, *, limit: int = 200) -> list[dict]:
    """Commits that touched this study's tracked paths, newest first.

    Each entry: ``{"sha", "short", "timestamp" (ISO 8601), "subject",
    "touched": [rel_paths]}``. Returns ``[]`` for a non-git workspace or a study
    with nothing tracked.
    """
    if not is_git_workspace(ws_root):
        return []
    paths = study_tracked_paths(ws_root, slug)
    if not paths:
        return []
    fmt = f"format:{_RS}%H{_US}%h{_US}%cI{_US}%s"
    args = ["log", f"-n{int(limit)}", f"--pretty={fmt}", "--name-only"]
    # --follow renames only works with a single pathspec; use it just then.
    if len(paths) == 1:
        args.append("--follow")
    rc, out = _git(ws_root, *args, "--", *paths)
    if rc != 0 or not out:
        return []
    entries: list[dict] = []
    for rec in out.split(_RS):
        rec = rec.strip("\n")
        if not rec:
            continue
        lines = rec.split("\n")
        head = lines[0].split(_US)
        if len(head) < 4:
            continue
        sha, short, ts, subject = head[0], head[1], head[2], head[3]
        touched = [ln for ln in lines[1:] if ln.strip()]
        entries.append({
            "sha": sha, "short": short, "timestamp": ts,
            "subject": subject, "touched": touched,
        })
    return entries


def _validate_ref(ref: str) -> str:
    if not isinstance(ref, str) or not _REF_RE.match(ref):
        raise ValueError(f"invalid git ref: {ref!r}")
    return ref


def _validate_tracked_path(ws_root: Path, slug: str, rel_path: str) -> str:
    """A path arg must belong to the study (blocks traversal).

    Accepts a tracked path exactly, or a file *under* a tracked composite
    directory — because ``git log --name-only`` reports the changed file
    (``composites/foo/model.py``) while ``study_tracked_paths`` lists the
    composite directory (``composites/foo``). Any ``..`` segment or absolute
    path is rejected outright, so the prefix match cannot be used to escape.
    """
    if (not isinstance(rel_path, str) or not rel_path
            or rel_path.startswith("/") or ".." in rel_path.split("/")):
        raise ValueError(f"invalid path for study {slug!r}: {rel_path!r}")
    tracked = study_tracked_paths(ws_root, slug)
    if rel_path in tracked or any(
            rel_path.startswith(t.rstrip("/") + "/") for t in tracked):
        return rel_path
    raise ValueError(f"path not tracked for study {slug!r}: {rel_path!r}")


def study_version_at(ws_root: Path, slug: str, ref: str, rel_path: str) -> str | None:
    """The text of ``rel_path`` as of commit ``ref`` (``git show ref:path``).

    Returns ``None`` if the file did not exist at that commit. Raises
    ``ValueError`` on a bad ref or a path not tracked for this study.
    """
    _validate_ref(ref)
    _validate_tracked_path(ws_root, slug, rel_path)
    if not is_git_workspace(ws_root):
        return None
    rc, out = _git(ws_root, "show", f"{ref}:{rel_path}")
    return out if rc == 0 else None


def study_text_diff(ws_root: Path, slug: str, a: str, b: str | None, rel_path: str) -> str:
    """Unified diff of ``rel_path`` between commit ``a`` and ``b``.

    ``b=None`` diffs ``a`` against the working tree. Returns ``""`` when there is
    no difference. Raises ``ValueError`` on a bad ref or an untracked path.
    """
    _validate_ref(a)
    if b is not None:
        _validate_ref(b)
    _validate_tracked_path(ws_root, slug, rel_path)
    if not is_git_workspace(ws_root):
        return ""
    refs = [a] + ([b] if b is not None else [])
    rc, out = _git(ws_root, "diff", *refs, "--", rel_path)
    return out if rc == 0 else ""


def _iso_epoch(ts: str) -> float:
    try:
        return datetime.datetime.fromisoformat(ts).timestamp()
    except (ValueError, TypeError):
        return 0.0


def _run_entries(ws_root: Path, slug: str, commit_epochs: list[float]) -> list[dict]:
    try:
        rows = list_simulations(ws_root)
    except Exception:
        return []
    oldest_commit = min(commit_epochs) if commit_epochs else None
    entries: list[dict] = []
    for r in rows:
        if r.get("study_slug") != slug:
            continue
        raw = r.get("started_at") or r.get("completed_at")
        try:
            epoch = float(raw)
        except (TypeError, ValueError):
            epoch = 0.0
        iso = datetime.datetime.fromtimestamp(
            epoch, tz=datetime.timezone.utc).isoformat()
        # Honesty flag: no recorded commit backs this run (predates them all,
        # or there are no commits).
        orphan = oldest_commit is None or epoch < oldest_commit
        entries.append({
            "kind": "run", "run_id": r.get("run_id"), "timestamp": iso,
            "_epoch": epoch, "status": r.get("status"),
            "label": r.get("label") or r.get("sim_name"),
            "config": r.get("config"), "orphan_run": orphan,
        })
    return entries


def study_history(ws_root: Path, slug: str) -> dict:
    """The study's full read-only timeline: commits + runs, newest first.

    ``{"git_available": bool, "entries": [...]}``. Commit entries carry the
    Task-1 fields with ``kind="commit"``; run entries carry
    ``run_id/timestamp/status/label/config`` with ``kind="run"`` and an
    ``orphan_run`` honesty flag.
    """
    git_available = is_git_workspace(ws_root)
    commits = study_commit_history(ws_root, slug) if git_available else []
    commit_entries = [{**c, "kind": "commit", "_epoch": _iso_epoch(c["timestamp"])}
                      for c in commits]
    commit_epochs = [c["_epoch"] for c in commit_entries]
    entries = commit_entries + _run_entries(ws_root, slug, commit_epochs)
    entries.sort(key=lambda e: e.get("_epoch", 0.0), reverse=True)
    for e in entries:
        e.pop("_epoch", None)
    return {"git_available": git_available, "entries": entries}
