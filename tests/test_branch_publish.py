"""branch_publish: the pure pre-flight — resolve branch/repo, guard, and compute
the gh-pages subdir + hub URL. No network, no push (Task 2 adds the push)."""
import json
import subprocess
from pathlib import Path

import pytest

from vivarium_workbench.lib import branch_publish as bp


# ---- build_manifest_from_tree (pure) -------------------------------------- #
def _bundle(root: Path, subdir: str, *, branch=None, commit=None, when=None):
    d = root / subdir
    d.mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text("x")
    if branch is not None:
        src = {"branch": branch}
        if commit:
            src["commit"] = commit
        if when:
            src["generated_at"] = when
        (d / "snapshot.json").write_text(json.dumps({"schema": 1, "source": src, "studies": []}))


SUBPATH_SERVING = {"serving_base": "https://o.github.io/r", "main_subdir": "workbench"}
DOMAIN_SERVING = {"serving_base": "https://r.vivaworkbench.org", "main_subdir": ""}


def test_build_manifest_from_tree(tmp_path):
    ghp = tmp_path / "ghp"
    _bundle(ghp, "workbench", branch="main", commit="a" * 40, when="2026-12-14 03:36 UTC")
    _bundle(ghp, "workbench/branch/feat-x", branch="feat/x", commit="b" * 40)
    _bundle(ghp, "workbench/branch/other")  # no snapshot.json -> label from slug
    m = bp.build_manifest_from_tree(ghp, SUBPATH_SERVING)
    # main (default) first, then branches by slug.
    assert [e["slug"] for e in m] == ["", "feat-x", "other"]
    assert m[0]["default"] is True and m[0]["branch"] == "main"
    assert m[0]["url"].startswith(bp.HUB_APP)
    # a branch carries its REAL name (from snapshot.json), not just the slug.
    fx = next(e for e in m if e["slug"] == "feat-x")
    assert fx["branch"] == "feat/x" and fx["default"] is False
    assert fx["url"] == bp.branch_hub_url("https://o.github.io/r", "feat-x")
    # a branch dir lacking snapshot.json falls back to its slug for a label.
    assert next(e for e in m if e["slug"] == "other")["branch"] == "other"
    # an empty tree (no workbench/) yields no entries, never raises.
    assert bp.build_manifest_from_tree(tmp_path / "empty", SUBPATH_SERVING) == []


def test_build_manifest_from_tree_hub_domain(tmp_path):
    # Hub/domain repo: the DEFAULT bundle is the gh-pages ROOT (served at the domain
    # root), not workbench/. Branch bundles still live at workbench/branch/<slug>/.
    ghp = tmp_path / "ghp"
    _bundle(ghp, ".", branch="main", commit="a" * 40)          # root = default bundle
    _bundle(ghp, "workbench/branch/feat-x", branch="feat/x", commit="b" * 40)
    m = bp.build_manifest_from_tree(ghp, DOMAIN_SERVING)
    assert [e["slug"] for e in m] == ["", "feat-x"]
    # main opens the domain ROOT; the branch opens the domain /workbench/branch path.
    assert m[0]["default"] is True and m[0]["branch"] == "main"
    assert m[0]["url"] == bp._bundle_hub_url("https://r.vivaworkbench.org", "")
    fx = next(e for e in m if e["slug"] == "feat-x")
    assert fx["url"] == bp._bundle_hub_url("https://r.vivaworkbench.org", "workbench/branch/feat-x")


def test_push_writes_branch_manifest(tmp_path):
    bare = _bare_with_ghpages(tmp_path)
    ws = _repo(tmp_path, remote=str(bare))
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "index.html").write_text("BRANCH")
    plan = {"gh_pages_subdir": "workbench/branch/feat-x", "branch": "feat/x",
            "serving": SUBPATH_SERVING}
    bp._push_to_gh_pages(ws, plan, bundle, token=None)

    check = tmp_path / "check-manifest"
    _git(tmp_path, "clone", "-q", "-b", "gh-pages", str(bare), str(check))
    manifest = json.loads((check / "workbench" / "branches.json").read_text())
    slugs = {e["slug"] for e in manifest["branches"]}
    assert slugs == {"", "feat-x", "other"}, manifest  # main + the pushed branch + the sibling
    assert any(e["slug"] == "feat-x" and e["branch"] == "feat/x" for e in manifest["branches"])


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True,
                   capture_output=True, text=True)


def _repo(tmp_path, *, branch="feat/x", remote="https://github.com/o/r.git",
          dirty=False, detached=False) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    _git(ws, "init", "-q")
    _git(ws, "config", "user.email", "t@e.st")
    _git(ws, "config", "user.name", "t")
    _git(ws, "config", "commit.gpgsign", "false")
    (ws / "workspace.yaml").write_text("name: demo\n")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", "init")
    if remote:
        _git(ws, "remote", "add", "origin", remote)
    if detached:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ws,
                              capture_output=True, text=True).stdout.strip()
        _git(ws, "checkout", "-q", head)
    elif branch != "main" and branch != "master":
        _git(ws, "checkout", "-q", "-b", branch)
    if dirty:
        (ws / "untracked.txt").write_text("x")
    return ws


# ---- branch_slug ---------------------------------------------------------- #

def test_branch_slug_sanitizes_slash():
    assert bp.branch_slug("feat/x") == "feat-x"


@pytest.mark.parametrize("bad", ["", "..", "../evil-is-fine-but-not-dotdot" and ".."])
def test_branch_slug_rejects_empty_and_traversal(bad):
    with pytest.raises(bp.BranchPublishError):
        bp.branch_slug(bad)


def test_branch_slug_strips_traversal_to_safe_component():
    # A name with .. still reduces to a single safe dir component.
    assert bp.branch_slug("../evil") == "evil"


# ---- branch_hub_url ------------------------------------------------------- #

def test_branch_hub_url():
    url = bp.branch_hub_url("https://o.github.io/r", "feat-x")
    assert url == (
        "https://vivaworkbench.org/app/?data="
        "https%3A%2F%2Fo.github.io%2Fr%2Fworkbench%2Fbranch%2Ffeat-x"
    )


# ---- plan_publish --------------------------------------------------------- #

def test_plan_publish_clean(tmp_path):
    ws = _repo(tmp_path)
    plan = bp.plan_publish(ws)
    assert plan["branch"] == "feat/x"
    assert plan["slug"] == "feat-x"
    assert plan["repo_slug"] == "o/r"
    assert plan["pages_base"] == "https://o.github.io/r"
    assert plan["base_path"] == "/r/workbench/branch/feat-x"
    assert plan["gh_pages_subdir"] == "workbench/branch/feat-x"
    assert plan["hub_url"] == (
        "https://vivaworkbench.org/app/?data="
        "https%3A%2F%2Fo.github.io%2Fr%2Fworkbench%2Fbranch%2Ffeat-x"
    )


def test_plan_publish_hub_domain(tmp_path):
    # A hub/domain repo (its publish-dashboard.yml caller sets a `domain`) serves at
    # the custom-domain root: the branch bundle's base-path is domain-root-relative
    # (no /<repo> prefix), the default bundle is the root, and URLs use the domain.
    ws = _repo(tmp_path)
    wf = ws / ".github" / "workflows" / "publish-dashboard.yml"
    wf.parent.mkdir(parents=True, exist_ok=True)
    wf.write_text(
        "name: publish\non:\n  workflow_dispatch:\njobs:\n  publish:\n"
        "    uses: vivarium-collective/vivarium-workbench/.github/workflows/publish-workbench.yml@main\n"
        "    with:\n      domain: \"r.vivaworkbench.org\"\n      hub: \"r\"\n",
        encoding="utf-8")
    _git(ws, "add", "-A"); _git(ws, "commit", "-qm", "add publish workflow")
    plan = bp.plan_publish(ws)
    assert plan["domain"] == "r.vivaworkbench.org"
    assert plan["base_path"] == "/workbench/branch/feat-x"          # no /<repo> prefix
    assert plan["serving"] == {"serving_base": "https://r.vivaworkbench.org", "main_subdir": ""}
    assert plan["hub_url"] == bp._bundle_hub_url("https://r.vivaworkbench.org", "workbench/branch/feat-x")


def test_publish_domain_from_gh_pages_cname(tmp_path):
    # A repo whose publish workflow predates the caller-stub `domain` input (an inline
    # workflow) but which was set up with a custom domain: detect the shape from the
    # AUTHORITATIVE gh-pages CNAME (what the site actually serves under).
    from pathlib import Path
    ws = _repo(tmp_path)                       # no publish-dashboard.yml domain input
    # give it an origin/gh-pages that carries a CNAME
    bare = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", str(bare))
    _git(ws, "remote", "set-url", "origin", str(bare))
    gp = tmp_path / "gp"
    _git(tmp_path, "clone", "-q", str(bare), str(gp))
    _git(gp, "checkout", "-q", "--orphan", "gh-pages")
    (gp / "CNAME").write_text("r.vivaworkbench.org\n")
    _git(gp, "config", "user.email", "t@e.st"); _git(gp, "config", "user.name", "t")
    _git(gp, "add", "-A"); _git(gp, "commit", "-qm", "cname"); _git(gp, "push", "-q", "origin", "gh-pages")
    _git(ws, "fetch", "-q", "origin", "gh-pages")
    assert bp._publish_domain(Path(ws)) == "r.vivaworkbench.org"
    # with no gh-pages / no CNAME → subpath default
    sub = tmp_path / "sub"; sub.mkdir()
    ws2 = _repo(sub)
    assert bp._publish_domain(Path(ws2)) == ""


def test_plan_publish_dirty_raises(tmp_path):
    ws = _repo(tmp_path, dirty=True)
    with pytest.raises(bp.BranchPublishError) as e:
        bp.plan_publish(ws)
    assert e.value.code == "dirty"


def test_plan_publish_detached_raises(tmp_path):
    ws = _repo(tmp_path, detached=True)
    with pytest.raises(bp.BranchPublishError) as e:
        bp.plan_publish(ws)
    assert e.value.code == "detached"


def test_plan_publish_no_remote_raises(tmp_path):
    ws = _repo(tmp_path, remote=None)
    with pytest.raises(bp.BranchPublishError) as e:
        bp.plan_publish(ws)
    assert e.value.code == "no_remote"


def test_plan_publish_no_git_raises(tmp_path):
    plain = tmp_path / "nogit"
    plain.mkdir()
    with pytest.raises(bp.BranchPublishError) as e:
        bp.plan_publish(plain)
    assert e.value.code == "no_git"


# ---- Task 2: build + push ------------------------------------------------- #

def test_auth_env_keeps_token_out_of_argv():
    env = bp._auth_env("ghp_SECRET123")
    cfg = {k: v for k, v in env.items() if k.startswith("GIT_CONFIG")}
    # Credential lives in git's env-config (GIT_CONFIG_*), never on a command line.
    assert any("extraHeader" in v for v in cfg.values())
    # Plaintext token never appears (base64-encoded inside the Authorization header).
    joined = "".join(f"{k}={v}" for k, v in cfg.items())
    assert "ghp_SECRET123" not in joined
    assert bp._auth_env(None) is None  # no session → no auth env


def test_publish_branch_push_failure_is_masked(tmp_path, monkeypatch):
    """A push failure must become BranchPublishError('push_failed') with the token
    scrubbed — never a raw CalledProcessError whose argv/text leaks the credential."""
    import subprocess as _sp
    import types

    import vivarium_workbench.publish as _publish

    ws = _repo(tmp_path)
    monkeypatch.setattr(bp.github_auth, "current_session",
                        lambda: types.SimpleNamespace(token="ghp_SECRET999", login="me"))
    monkeypatch.setattr(_publish, "build_bundle", lambda *a, **k: {"out": str(a[1])})

    def boom_push(ws_root, plan, bundle_dir, *, token=None, runner=None):
        # Simulate git push rejected — the real failure carries argv/text.
        raise _sp.CalledProcessError(1, ["git", "push", "origin", "gh-pages"],
                                     stderr="! [rejected] gh-pages -> gh-pages (fetch first)")
    monkeypatch.setattr(bp, "_push_to_gh_pages", boom_push)

    with pytest.raises(bp.BranchPublishError) as e:
        bp.publish_branch(ws)
    assert e.value.code == "push_failed"
    assert "ghp_SECRET999" not in e.value.message


def test_publish_branch_no_auth_raises(tmp_path, monkeypatch):
    ws = _repo(tmp_path)
    monkeypatch.setattr(bp.github_auth, "current_session", lambda: None)
    with pytest.raises(bp.BranchPublishError) as e:
        bp.publish_branch(ws)
    assert e.value.code == "no_auth"


def _bare_with_ghpages(tmp_path) -> Path:
    bare = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-q", str(bare))
    seed = tmp_path / "seed"
    _git(tmp_path, "clone", "-q", str(bare), str(seed))
    _git(seed, "checkout", "-q", "--orphan", "gh-pages")
    (seed / "workbench").mkdir()
    (seed / "workbench" / "index.html").write_text("MAIN")  # main's page
    (seed / "workbench" / "branch" / "other").mkdir(parents=True)
    (seed / "workbench" / "branch" / "other" / "index.html").write_text("OTHER")
    _git(seed, "config", "user.email", "t@e.st")
    _git(seed, "config", "user.name", "t")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-qm", "seed gh-pages")
    _git(seed, "push", "-q", "origin", "gh-pages")
    return bare


def test_push_to_gh_pages_isolates_subdir(tmp_path):
    """The push replaces ONLY workbench/branch/<slug>/ — main's workbench/ and a
    sibling branch dir are untouched (Review Focus: path isolation)."""
    bare = _bare_with_ghpages(tmp_path)
    ws = _repo(tmp_path, remote=str(bare))  # file remote; origin = the bare
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "index.html").write_text("BRANCH")
    plan = {"gh_pages_subdir": "workbench/branch/feat-x", "branch": "feat/x"}

    bp._push_to_gh_pages(ws, plan, bundle, token=None)

    check = tmp_path / "check"
    _git(tmp_path, "clone", "-q", "-b", "gh-pages", str(bare), str(check))
    assert (check / "workbench" / "branch" / "feat-x" / "index.html").read_text() == "BRANCH"
    assert (check / "workbench" / "index.html").read_text() == "MAIN"        # untouched
    assert (check / "workbench" / "branch" / "other" / "index.html").exists()  # untouched


# ---- Task 2: the endpoint ------------------------------------------------- #

def _mini_ws(tmp_path):
    (tmp_path / "workspace.yaml").write_text("name: demo\n")
    return tmp_path


@pytest.mark.parametrize("code,status", [
    ("dirty", 409), ("detached", 409), ("no_remote", 400),
    ("no_git", 400), ("no_auth", 401), ("build_failed", 500),
    ("push_failed", 502),
])
def test_publish_branch_endpoint_maps_errors(inproc_client, tmp_path, monkeypatch, code, status):
    c = inproc_client(workspace=_mini_ws(tmp_path))

    def boom(_ws):
        raise bp.BranchPublishError(code, f"{code} message")
    monkeypatch.setattr(bp, "publish_branch", boom)
    r = c.post("/api/source/publish-branch")
    assert r.status_code == status
    assert r.json().get("code") == code


def test_branch_source_js_wires_publish_branch():
    js = (Path(__file__).resolve().parents[1]
          / "vivarium_workbench" / "static" / "branch-source.js").read_text()
    assert "/api/source/publish-branch" in js, "button must POST the publish endpoint"
    assert "Publish branch" in js, "a 'Publish branch' label must exist"
    # Local scope only — the published snapshot has no backend to push from.
    assert 'state.scope === "local" && !SNAP' in js, "publish action must be gated to local scope"


def test_publish_branch_endpoint_success(inproc_client, tmp_path, monkeypatch):
    c = inproc_client(workspace=_mini_ws(tmp_path))
    monkeypatch.setattr(bp, "publish_branch", lambda _ws: {
        "ok": True, "url": "https://vivaworkbench.org/app/?data=X",
        "branch": "feat/x", "slug": "feat-x"})
    r = c.post("/api/source/publish-branch")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["url"] == "https://vivaworkbench.org/app/?data=X"
    assert body["branch"] == "feat/x"
