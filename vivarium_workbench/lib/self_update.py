"""``vwb update`` — pull the editable framework clones to the newest ``@main``.

The "Author" path for the always-latest workbench (docs/claude-science.md): run
the workbench from editable git clones of the framework trio (``vwb local init
--dev``), author on ``http://localhost`` same-origin, and run ``vwb update`` to
advance to the newest ``main`` with **no reinstall** — a ``git pull`` in each
clone, a loom-bundle rebuild if its sources moved, and an editable reinstall only
when a clone's dependencies changed.

Why not decouple the frontend (serve the hosted hub's latest JS over a local
backend)? That reintroduces frontend/backend version skew — the newest UI calling
an endpoint the local backend lacks — which is exactly what breaks authoring. The
frontend and backend must move together, which ``git pull`` across the trio does.

Pure + injected for tests: the only side effects go through ``run(argv, cwd) ->
int`` (mutating commands) and ``capture(argv, cwd) -> (rc, stdout)`` (reading git
state), both injectable. :func:`locate_clones` is driven by ``direct_url.json``
(an editable install records a ``file://`` url with ``dir_info.editable``), so it
finds the clones wherever they were installed from — not only the ``local init
--dev`` layout.
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

#: (distribution name, repo name) for the editable framework trio that
#: ``vwb local init --dev`` clones. Repo name is only for display.
TRIO: tuple[tuple[str, str], ...] = (
    ("vivarium-workbench", "vivarium-workbench"),
    ("viva-superpowers", "viva-superpowers"),
    ("viva-discovery-engine", "discovery-engine"),
)

#: Files whose change in a pull means the editable install must be refreshed
#: (new deps / entry-points don't register from source alone).
_REINSTALL_TRIGGERS = ("pyproject.toml", "uv.lock")


@dataclass
class Clone:
    dist: str   # distribution name, e.g. "vivarium-workbench"
    repo: str   # repo name, e.g. "vivarium-workbench"
    path: Path  # the editable source checkout (a git repo root)


# --- locating the editable clones ------------------------------------------

def _editable_path_from_direct_url(raw: "str | None") -> "Path | None":
    """Path of an editable ``file://`` install from its ``direct_url.json`` text,
    or ``None`` for a non-editable / VCS / registry install or malformed input."""
    if not raw:
        return None
    try:
        j = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(j, dict) or not j.get("dir_info", {}).get("editable"):
        return None
    url = j.get("url") or ""
    if not url.startswith("file://"):
        return None
    return Path(unquote(urlparse(url).path))


def _default_read_direct_url(dist: str) -> "str | None":
    from importlib.metadata import Distribution, PackageNotFoundError
    try:
        return Distribution.from_name(dist).read_text("direct_url.json")
    except PackageNotFoundError:
        return None


def editable_path(dist: str, *, read_direct_url=None) -> "Path | None":
    read = read_direct_url or _default_read_direct_url
    return _editable_path_from_direct_url(read(dist))


def locate_clones(*, read_direct_url=None, is_git=None) -> "list[Clone]":
    """The trio members installed as editable git checkouts, in trio order."""
    is_git = is_git or (lambda p: (p / ".git").exists())
    out: list[Clone] = []
    for dist, repo in TRIO:
        p = editable_path(dist, read_direct_url=read_direct_url)
        if p and is_git(p):
            out.append(Clone(dist, repo, p))
    return out


# --- shell boundary (injectable) -------------------------------------------

def _run(argv, cwd) -> int:
    return subprocess.run(argv, cwd=str(cwd) if cwd else None, check=False).returncode


def _capture(argv, cwd) -> "tuple[int, str]":
    r = subprocess.run(argv, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
    return r.returncode, (r.stdout or "").strip()


def _git(path: Path, *args: str) -> "list[str]":
    return ["git", "-C", str(path), *args]


def _is_dirty(path: Path, capture) -> bool:
    rc, out = capture(_git(path, "status", "--porcelain"), None)
    return rc == 0 and bool(out.strip())


def _head(path: Path, capture) -> str:
    rc, out = capture(_git(path, "rev-parse", "--short", "HEAD"), None)
    return out.strip() if rc == 0 else ""


def behind_count(path: Path, capture) -> "int | None":
    """How many commits ``HEAD`` is behind its upstream (``@{u}``, falling back to
    ``origin/main``). Uses only local refs — no network. ``None`` if unknown."""
    for ref in ("@{u}", "origin/main"):
        rc, out = capture(_git(path, "rev-list", "--count", f"HEAD..{ref}"), None)
        if rc == 0:
            try:
                return int(out.strip())
            except ValueError:
                return None
    return None


# --- the update itself -----------------------------------------------------

def _ensure_loom() -> None:
    from vivarium_workbench import loom_assets
    loom_assets.ensure_built(require=False)


def _run_doctor(writer) -> None:
    try:
        from vivarium_workbench.lib import dep_doctor
        for line in dep_doctor.warn_lines():
            writer(line)
    except Exception:
        pass


def run_update(
    *,
    clones=None,
    run=None,
    capture=None,
    build_loom=None,
    doctor=None,
    writer=print,
    dry_run: bool = False,
) -> int:
    """Advance each editable framework clone to the newest ``main``.

    Dirty clones are skipped with a warning (never force a pull over local
    edits). A clone whose ``pyproject.toml`` / ``uv.lock`` changed is reinstalled
    editable so new deps/entry-points register. Returns a process exit code (``1``
    if any pull failed)."""
    run = run or _run
    capture = capture or _capture
    build_loom = build_loom or _ensure_loom
    doctor = doctor if doctor is not None else _run_doctor
    clones = locate_clones() if clones is None else clones

    if not clones:
        writer("No editable framework clones found — you're on a pinned/registry install,")
        writer("which can't be git-pulled. Re-bootstrap with editable clones for updates:")
        writer("    vwb local init --dev")
        return 0

    if dry_run:
        writer("vwb update (dry run — nothing will be done):")
        for c in clones:
            writer(f"  $ git -C {c.path} pull --ff-only        # {c.dist}")
        writer("  then: rebuild the loom bundle if it changed,")
        writer("        reinstall a clone editable if its deps changed, and run doctor.")
        return 0

    changed: list[str] = []
    failed: list[str] = []
    for c in clones:
        if _is_dirty(c.path, capture):
            writer(f"! {c.dist}: uncommitted changes in {c.path} — skipping "
                   "(commit or stash them, then re-run).")
            continue
        before = _head(c.path, capture)
        rc = run(_git(c.path, "pull", "--ff-only"), None)
        if rc != 0:
            writer(f"! {c.dist}: git pull --ff-only failed (exit {rc}) — "
                   "resolve by hand (diverged history?) and re-run.")
            failed.append(c.dist)
            continue
        after = _head(c.path, capture)
        if before and after and before != after:
            writer(f"✓ {c.dist}: {before} → {after}")
            rc2, diff = capture(_git(c.path, "diff", "--name-only", f"{before}..{after}"), None)
            touched = set(diff.split()) if rc2 == 0 else set()
            if any(Path(f).name in _REINSTALL_TRIGGERS for f in touched):
                writer(f"  {c.dist}: dependencies changed — refreshing the editable install")
                rc3 = run(["uv", "pip", "install", "--python", sys.executable, "-e", str(c.path)], None)
                if rc3 != 0:
                    writer(f"  ! {c.dist}: editable reinstall failed (exit {rc3}); "
                           f"run it by hand: uv pip install -e {c.path}")
                    failed.append(c.dist)
            changed.append(c.dist)
        else:
            writer(f"· {c.dist}: already up to date ({before or 'unknown'})")

    try:
        build_loom()  # self-heals the loom bundle if a pull moved its sources
    except Exception as e:  # pragma: no cover - best effort
        writer(f"  (loom bundle rebuild skipped: {e})")

    doctor(writer)

    if failed:
        writer(f"\nSome clones did not update cleanly: {', '.join(sorted(set(failed)))}.")
        return 1
    if changed:
        writer(f"\n✓ Updated: {', '.join(changed)}. "
               "Restart `vwb serve` to load the new version.")
    else:
        writer("\n✓ Already up to date.")
    return 0


def staleness_lines(*, clones=None, capture=None) -> "list[str]":
    """Best-effort one-liners for clones behind their upstream, for the serve-time
    nudge. Never raises and never hits the network (local refs only)."""
    capture = capture or _capture
    try:
        clones = locate_clones() if clones is None else clones
    except Exception:
        return []
    lines: list[str] = []
    for c in clones:
        try:
            n = behind_count(c.path, capture)
        except Exception:
            n = None
        if n and n > 0:
            lines.append(f"  {c.dist} is {n} commit(s) behind upstream — run `vwb update` for the latest.")
    return lines
