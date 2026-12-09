"""branch_publish: the pure pre-flight — resolve branch/repo, guard, and compute
the gh-pages subdir + hub URL. No network, no push (Task 2 adds the push)."""
import subprocess
from pathlib import Path

import pytest

from vivarium_workbench.lib import branch_publish as bp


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
