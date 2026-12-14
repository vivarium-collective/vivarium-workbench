"""Publish the current git branch's read-only workbench bundle to the repo's
gh-pages under ``workbench/branch/<slug>/``, from the LOCAL workbench — so any
branch is viewable on vivaworkbench.org on demand, without a CI round-trip.

This module splits into a pure pre-flight (``branch_slug``, ``branch_hub_url``,
``plan_publish`` — resolve + guard + compute paths, no network) and the acting
``publish_branch`` (Task 2: build the bundle + push to gh-pages). The split keeps
every guard and URL decision unit-testable without a remote.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

from vivarium_workbench import gen_readme
from vivarium_workbench.lib import github_auth, provenance_manifest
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


def _bundle_hub_url(pages_base: str, subdir: str) -> str:
    """The vivaworkbench.org hub-shell URL that opens a bundle published at
    ``<pages_base>/<subdir>`` (e.g. ``workbench`` or ``workbench/branch/<slug>``)."""
    return HUB_APP + quote(f"{pages_base}/{subdir}", safe="")


def branch_hub_url(pages_base: str, slug: str) -> str:
    """The vivaworkbench.org hub-shell URL for a branch bundle published under
    ``<pages_base>/workbench/branch/<slug>``."""
    return _bundle_hub_url(pages_base, f"workbench/branch/{slug}")


def _bundle_source(root: Path, subdir: str) -> dict:
    """The ``source`` block of a published bundle's ``snapshot.json`` (branch,
    commit, generated_at), or ``{}`` when the bundle has none / it is unreadable."""
    import json
    snap = root / subdir / "snapshot.json"
    try:
        data = json.loads(snap.read_text())
        src = data.get("source")
        return src if isinstance(src, dict) else {}
    except (OSError, ValueError):
        return {}


def build_manifest_from_tree(ghp_root: Path | str, pages_base: str) -> list[dict]:
    """The list of published branch bundles under a gh-pages tree, built by SCANNING
    it (self-healing: the manifest always matches what is actually deployed). The
    default bundle at ``workbench/`` comes first (``default: true``), then each
    ``workbench/branch/<slug>/`` by slug. Each entry's real branch name + commit +
    timestamp come from that bundle's own ``snapshot.json`` (falling back to the
    slug when absent). Pure; no network."""
    ghp_root = Path(ghp_root)

    def _entry(subdir: str, *, slug: str, default: bool) -> dict:
        src = _bundle_source(ghp_root, subdir)
        return {
            "branch": src.get("branch") or (slug if slug else "main"),
            "slug": slug,
            "url": _bundle_hub_url(pages_base, subdir),
            "default": default,
            "commit": src.get("commit", ""),
            "published_at": src.get("generated_at", ""),
        }

    out: list[dict] = []
    if (ghp_root / "workbench" / "index.html").is_file():
        out.append(_entry("workbench", slug="", default=True))
    branch_root = ghp_root / "workbench" / "branch"
    if branch_root.is_dir():
        for d in sorted(p for p in branch_root.iterdir() if (p / "index.html").is_file()):
            out.append(_entry(f"workbench/branch/{d.name}", slug=d.name, default=False))
    return out


def plan_publish(ws_root: Path | str) -> dict:
    """Resolve + guard, returning the publish plan. Raises ``BranchPublishError``
    (never partially publishes) for: not a git repo, a dirty working tree, a
    detached HEAD, or no GitHub ``origin`` remote. Does NOT build or push."""
    ws_root = Path(ws_root)
    # git_text returns the sentinel (not raise) when git fails, so a non-repo is
    # None here — distinct from "" (a clean repo).
    status = git_text(ws_root, "status", "--porcelain", default=None)
    if status is None:
        raise BranchPublishError("no_git", f"{ws_root} is not a git repository")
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


def _auth_env(token: str | None) -> dict | None:
    """An environment that authenticates HTTPS git to github.com as the session,
    via git's own env-config (``GIT_CONFIG_COUNT``/``KEY_n``/``VALUE_n``) — so the
    credential is in NO command line and cannot be echoed by a failed command's
    argv/error text. The token is base64-encoded inside the Authorization header.
    Returns ``None`` when there is no token (a local file remote needs no auth)."""
    if not token:
        return None
    env = dict(os.environ)
    try:
        n = int(env.get("GIT_CONFIG_COUNT") or 0)
    except ValueError:
        n = 0
    env["GIT_CONFIG_COUNT"] = str(n + 1)
    env[f"GIT_CONFIG_KEY_{n}"] = "http.https://github.com/.extraHeader"
    env[f"GIT_CONFIG_VALUE_{n}"] = github_auth.basic_auth_header(token)
    return env


def _run(args: list[str], *, runner, check: bool = True, env: dict | None = None):
    return runner(args, capture_output=True, text=True, check=check, env=env)


def _push_to_gh_pages(ws_root, plan: dict, bundle_dir, *, token=None,
                      runner=subprocess.run) -> None:
    """Publish *bundle_dir* to the caller repo's gh-pages at
    ``plan['gh_pages_subdir']/``, replacing ONLY that subdir. Creates gh-pages if
    absent. Authenticates as the session (via ``_auth_env``) when *token* is given;
    a local file remote needs none. Cleans up the temporary worktree on exit."""
    ws_root = Path(ws_root)
    subdir = plan["gh_pages_subdir"]
    env = _auth_env(token)  # credential in env-config, never argv
    base = Path(tempfile.mkdtemp(prefix="viva-ghp-"))
    work = base / "ghp"  # must not pre-exist for `worktree add`
    try:
        _run(["git", "-C", str(ws_root), "worktree", "add", "--detach", str(work)],
             runner=runner)
        exists = _run(["git", "-C", str(work), "ls-remote", "--exit-code",
                       "origin", "gh-pages"], runner=runner, check=False, env=env)
        if exists.returncode == 0:
            _run(["git", "-C", str(work), "fetch", "origin", "gh-pages"], runner=runner, env=env)
            _run(["git", "-C", str(work), "checkout", "-B", "gh-pages", "FETCH_HEAD"], runner=runner)
        else:
            _run(["git", "-C", str(work), "checkout", "--orphan", "gh-pages"], runner=runner)
            _run(["git", "-C", str(work), "rm", "-rf", "."], runner=runner, check=False)
        target = work / subdir
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(bundle_dir, target)
        (work / ".nojekyll").touch()
        # Rebuild the branch manifest from the gh-pages tree (self-healing) so the
        # Branch-page switcher can discover every published branch, incl. the one
        # just pushed. Written at workbench/branches.json, beside the default bundle.
        import json
        manifest = build_manifest_from_tree(work, plan.get("pages_base", ""))
        # The branch we just pushed is named authoritatively from the plan — the
        # bundle's snapshot.json may lag, but plan['branch'] is the real ref.
        cur_slug, cur_branch = Path(subdir).name, plan.get("branch")
        if cur_branch:
            for e in manifest:
                if e["slug"] == cur_slug:
                    e["branch"] = cur_branch
        wb = work / "workbench"
        if wb.is_dir():
            (wb / "branches.json").write_text(
                json.dumps({"schema": 1, "branches": manifest}, indent=2) + "\n",
                encoding="utf-8")
        _run(["git", "-C", str(work), "add", "-A"], runner=runner)
        status = _run(["git", "-C", str(work), "status", "--porcelain"], runner=runner)
        if not status.stdout.strip():
            return  # nothing changed; no empty commit
        msg = f"gh-pages: publish branch {plan.get('branch', '')} (local)"
        _run(["git", "-C", str(work),
              "-c", "user.email=github-actions[bot]@users.noreply.github.com",
              "-c", "user.name=vivarium-workbench",
              "commit", "-m", msg], runner=runner)
        _run(["git", "-C", str(work), "push", "origin", "gh-pages"], runner=runner, env=env)
    finally:
        _run(["git", "-C", str(ws_root), "worktree", "remove", "--force", str(work)],
             runner=runner, check=False)
        shutil.rmtree(base, ignore_errors=True)


def publish_branch(ws_root, *, runner=subprocess.run) -> dict:
    """Build the current branch's read-only bundle and push it to the repo's
    gh-pages under ``workbench/branch/<slug>/``. Returns ``{ok, url, branch, slug}``;
    raises ``BranchPublishError`` for any guard or step failure."""
    from vivarium_workbench import publish  # local import: heavy, and avoids a cycle

    plan = plan_publish(ws_root)
    session = github_auth.current_session()
    if session is None:
        raise BranchPublishError(
            "no_auth", "sign in to GitHub on the Branch page before publishing")
    base = Path(tempfile.mkdtemp(prefix="viva-branch-bundle-"))
    bundle_dir = base / "bundle"
    try:
        try:
            publish.build_bundle(
                ws_root, bundle_dir,
                base_path=plan["base_path"],
                interactive_url=f"https://github.com/{plan['repo_slug']}",
            )
        except Exception as e:  # noqa: BLE001 — surfaced as a typed error
            raise BranchPublishError("build_failed", f"bundle build failed: {e}") from e
        try:
            _push_to_gh_pages(ws_root, plan, bundle_dir, token=session.token, runner=runner)
        except subprocess.CalledProcessError as e:
            # A rejected/failed push (non-fast-forward, auth, network). Scrub before
            # surfacing — mask_token belts the env-config approach that already keeps
            # the credential out of argv — and map to a distinct status, never a 500.
            raise BranchPublishError(
                "push_failed",
                f"git push to gh-pages failed: {github_auth.mask_token(str(e))}") from e
    finally:
        shutil.rmtree(base, ignore_errors=True)
    return {"ok": True, "url": plan["hub_url"], "branch": plan["branch"], "slug": plan["slug"]}
