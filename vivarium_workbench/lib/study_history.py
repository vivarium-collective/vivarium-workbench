"""Read-only per-study version record (Project A).

Surfaces the history that already exists for a study: the git commits that
touched its ``study.yaml`` and declared model files, and (in later tasks) its
runs. **Read-only** — this module only ever invokes ``git`` with ``rev-parse``,
``log``, ``show`` and ``diff``; it never writes to the workspace or its git.

A non-git workspace, a never-committed study, or any git error degrades to an
empty result — never raises to the caller.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

from viva_core.workspace_paths import WorkspacePaths

# Record / unit separators for a robustly parseable `git log` format.
_RS = "\x1e"
_US = "\x1f"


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
