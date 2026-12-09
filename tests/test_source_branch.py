import subprocess
from pathlib import Path

import pytest

import vivarium_workbench
from vivarium_workbench.lib import workspace_deps_views as _wdv
from vivarium_workbench.lib import git_commit_views as _gcv

_PKG_DIR = Path(vivarium_workbench.__file__).parent


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def test_git_identity_resolves(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "checkout", "-q", "-b", "feat/x")
    _git(tmp_path, "-c", "user.email=a@b.c", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "m")
    branch, commit, repo = _wdv._git_identity(str(tmp_path))
    assert branch == "feat/x"
    assert len(commit) >= 4 and commit.isalnum()
    assert repo == ""  # no remote configured on this fixture repo


def test_git_identity_non_git(tmp_path):
    assert _wdv._git_identity(str(tmp_path)) == ("", "", "")


def test_branch_source_js_present_and_wired():
    js = (_PKG_DIR / "static" / "branch-source.js").read_text()
    for needle in ("/api/workspaces", "/api/source/builds", "/api/source/switch",
                   "/api/source/switch-build", "/api/workspaces/forget",
                   "viv-bs-switch-here", "viv-bs-open", "Switch here", "Open in a new tab",
                   "Local", "Remote"):
        assert needle in js, needle


def test_branch_source_js_new_branch_registration_wired():
    """item 67: the Branch dropdown under Remote scope only ever listed branches
    with an existing sms-api build (state.entries is sourced from
    /api/source/builds), and the "Build via sms-api" button — whose entire
    purpose is registering a NEW branch's build — was gated on
    state.selected.repo_url, which could only ever be set from an
    ALREADY-built branch. That made the one UI affordance meant to solve this
    unusable for exactly the case it exists for. Fix: a "+ New branch..."
    sentinel option reveals a free-text branch input, and the Build button's
    repo_url now comes from the selected REPO (shared across all its entries)
    rather than the specific selected build entry."""
    js = (_PKG_DIR / "static" / "branch-source.js").read_text()
    for needle in ("NEW_BRANCH_SENTINEL", "viv-bs-new-branch", "repoUrlForBuild"):
        assert needle in js, needle
    # Regression guard: the old gating that made this impossible must be gone.
    assert "state.selected && state.selected.repo_url" not in js


def test_branch_source_seeds_repo_from_current_entry_not_display_name():
    """Regression: /api/workspaces returns `current` as {name, path} — the
    workspace DISPLAY name, which has no repo field. Seeding
    state.current.repo from cur.name made the Repo selector's seed match
    (repos.indexOf(seed)) miss whenever a workspace's display name differs
    from its repo (biomodels→viva-biomodels, lumenoid→viva-lumenoid, …), so
    the picker fell back to the alphabetically-first repo (e.g. "3d-ecoli").
    The seed must come from the matching workspaces-list entry's real repo."""
    js = (_PKG_DIR / "static" / "branch-source.js").read_text()
    # Seed resolves the real repo from curEntry first.
    assert "(curEntry && curEntry.repo) || cur.name" in js
    # The bare display-name seed must be gone.
    assert "{ repo: cur.name }" not in js


def test_branch_source_mounted_in_github_page():
    tpl = (_PKG_DIR / "templates" / "index.html.j2").read_text()
    assert 'id="viv-branch-source"' in tpl
    assert "assets/branch-source.js" in tpl


def test_chip_is_display_only_and_no_source_switch_js():
    tpl = (_PKG_DIR / "templates" / "index.html.j2").read_text()
    # The chip block keeps the source label but is no longer a button/dropdown trigger.
    assert "assets/source-switch.js" not in tpl
    assert 'id="viv-source-switch-trigger"' not in tpl


def test_branch_push_commits_and_pushes(tmp_path, monkeypatch):
    # bare remote + working clone on a named branch with a dirty tree
    bare = tmp_path / "remote.git"; _git(tmp_path, "init", "-q", "--bare", str(bare))
    ws = tmp_path / "ws"; ws.mkdir()
    _git(ws, "init", "-q"); _git(ws, "checkout", "-q", "-b", "feat/x")
    _git(ws, "config", "user.email", "t@t.t"); _git(ws, "config", "user.name", "t")
    _git(ws, "remote", "add", "origin", str(bare))
    _git(ws, "commit", "-q", "--allow-empty", "-m", "base")
    (ws / "f.txt").write_text("hi")

    obj, code = _gcv.branch_push(ws, {"message": "add f"})
    assert code == 200 and obj["pushed"] is True
    log = subprocess.run(["git", "-C", str(ws), "log", "--oneline"], capture_output=True, text=True).stdout
    assert "add f" in log


def test_branch_push_non_git_409(tmp_path, monkeypatch):
    obj, code = _gcv.branch_push(tmp_path, {"message": "x"})  # not a git repo
    assert code == 409


@pytest.mark.plugin
def test_register_simulator_posts_upload(monkeypatch):
    from vivarium_workbench_sms import sms_api_client as sac
    seen = {}
    monkeypatch.setattr(sac.SmsApiClient, "_post",
                        lambda self, path, params=None, json_body=None: seen.update(path=path, body=json_body) or {"database_id": 99})
    out = sac.SmsApiClient("http://x").register_simulator("https://github.com/o/r", "main", "abc1234")
    assert out["database_id"] == 99
    assert seen["path"] == "/core/v1/simulator/upload"
    assert seen["body"]["git_branch"] == "main" and seen["body"]["git_commit_hash"] == "abc1234"


@pytest.mark.plugin
def test_build_remote_endpoint(monkeypatch):
    from vivarium_workbench_sms import source_build_views as _sbv
    from vivarium_workbench_sms import sms_api_client as sac
    monkeypatch.setattr(sac.SmsApiClient, "latest_simulator",
                        lambda self, repo, branch: {"git_commit_hash": "deadbee"})
    monkeypatch.setattr(sac.SmsApiClient, "register_simulator",
                        lambda self, repo, branch, commit: {"database_id": 64, "git_commit_hash": commit})

    obj, code = _sbv.build_remote({"repo": "https://github.com/o/v2ecoli", "branch": "main"})
    assert code == 200
    assert obj["simulator_id"] == 64 and obj["commit"] == "deadbee"


@pytest.mark.plugin
def test_build_remote_missing_args_400(monkeypatch):
    from vivarium_workbench_sms import source_build_views as _sbv
    obj, code = _sbv.build_remote({"repo": ""})
    assert code == 400


@pytest.mark.plugin
def test_build_remote_normalizes_git_suffix(monkeypatch):
    """A .git-suffixed repo URL must be stripped before it reaches sms-api."""
    from vivarium_workbench_sms import source_build_views as _sbv
    from vivarium_workbench_sms import sms_api_client as sac
    seen = {}
    monkeypatch.setattr(sac.SmsApiClient, "latest_simulator",
                        lambda self, repo, branch: seen.update(repo=repo) or {"git_commit_hash": "deadbee"})
    monkeypatch.setattr(sac.SmsApiClient, "register_simulator",
                        lambda self, repo, branch, commit: {"database_id": 7, "git_commit_hash": commit})

    obj, code = _sbv.build_remote({"repo": "https://github.com/o/v2ecoli.git", "branch": "main"})
    assert code == 200
    # .git must be stripped before reaching the client
    assert seen["repo"] == "https://github.com/o/v2ecoli"


@pytest.mark.plugin
def test_build_remote_empty_commit_502(monkeypatch):
    """When sms-api returns an empty commit hash, return 502 immediately."""
    from vivarium_workbench_sms import source_build_views as _sbv
    from vivarium_workbench_sms import sms_api_client as sac
    monkeypatch.setattr(sac.SmsApiClient, "latest_simulator",
                        lambda self, repo, branch: {"git_commit_hash": ""})

    obj, code = _sbv.build_remote({"repo": "https://github.com/o/v2ecoli", "branch": "main"})
    assert code == 502
    assert "could not resolve branch HEAD" in obj["error"]
