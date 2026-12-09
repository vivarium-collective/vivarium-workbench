"""Publish the current git branch's read-only workbench bundle to the repo's
gh-pages under ``workbench/branch/<slug>/``, from the LOCAL workbench — so any
branch is viewable on vivaworkbench.org on demand, without a CI round-trip.

This module splits into a pure pre-flight (``branch_slug``, ``branch_hub_url``,
``plan_publish`` — resolve + guard + compute paths, no network) and the acting
``publish_branch`` (Task 2: build the bundle + push to gh-pages). The split keeps
every guard and URL decision unit-testable without a remote.
"""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote

from vivarium_workbench import gen_readme
from vivarium_workbench.lib import provenance_manifest
from vivarium_workbench.lib.git_io import git_text

HUB_APP = "https://vivaworkbench.org/app/?data="


class BranchPublishError(Exception):
    """A guard failed or the publish could not complete. ``code`` is a stable
    machine tag (``dirty``, ``detached``, ``no_remote``, ``no_git``, ``no_auth``,
    ``build_failed``, ``push_failed``) the API maps to an HTTP status."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def branch_slug(name: str) -> str:
    """A path-safe single directory component for a branch name.

    ``feat/x`` → ``feat-x``. Collapses any run of unsafe characters to ``-`` and
    strips leading/trailing ``-.`` so the result can never be ``.``/``..`` or a
    nested path. Raises for a name that reduces to nothing.
    """
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name).strip())
    s = s.strip("-.")
    if not s or s in (".", "..") or "/" in s or "\\" in s:
        raise BranchPublishError("bad_branch", f"branch name {name!r} has no safe slug")
    return s


def branch_hub_url(pages_base: str, slug: str) -> str:
    """The vivaworkbench.org hub-shell URL for a branch bundle published under
    ``<pages_base>/workbench/branch/<slug>``."""
    bundle = f"{pages_base}/workbench/branch/{slug}"
    return HUB_APP + quote(bundle, safe="")


def plan_publish(ws_root: Path | str) -> dict:
    """Resolve + guard, returning the publish plan. Raises ``BranchPublishError``
    (never partially publishes) for: not a git repo, a dirty working tree, a
    detached HEAD, or no GitHub ``origin`` remote. Does NOT build or push."""
    ws_root = Path(ws_root)
    try:
        status = git_text(ws_root, "status", "--porcelain")
    except Exception as e:  # noqa: BLE001 — surfaced as a typed error
        raise BranchPublishError("no_git", f"{ws_root} is not a git repository: {e}") from e
    if status.strip():
        raise BranchPublishError(
            "dirty", "commit or stash your changes before publishing the branch")
    branch = provenance_manifest.git_branch(ws_root)
    if not branch or branch == "HEAD":
        raise BranchPublishError(
            "detached", "HEAD is detached; check out a branch before publishing")
    repo_slug = gen_readme.repo_slug(ws_root)
    pages_base = gen_readme.pages_base(ws_root)
    if not repo_slug or not pages_base:
        raise BranchPublishError(
            "no_remote", "no GitHub 'origin' remote; cannot determine the hub URL")
    repo = repo_slug.split("/", 1)[1]
    slug = branch_slug(branch)
    gh_pages_subdir = f"workbench/branch/{slug}"
    return {
        "branch": branch,
        "slug": slug,
        "repo_slug": repo_slug,
        "pages_base": pages_base,
        "base_path": f"/{repo}/{gh_pages_subdir}",
        "gh_pages_subdir": gh_pages_subdir,
        "hub_url": branch_hub_url(pages_base, slug),
    }
