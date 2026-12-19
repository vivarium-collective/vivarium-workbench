"""The published bundle carries each study's baked history (Project A, Task 6):
api/study-history/<slug>.json with the timeline plus study.yaml text + diffs,
so view-and-diff of the study record works offline.
"""
import json
import subprocess
from pathlib import Path

import pytest

from vivarium_workbench.publish import _export_study_history

_STUDY = "schema_version: 4\nname: alpha\nverdict: {v}\nbaseline:\n  - name: b\n"


def _git(ws: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(ws), *args], check=True,
                   capture_output=True, text=True)


@pytest.fixture
def git_ws(tmp_path):
    ws = tmp_path / "ws"
    d = ws / "studies" / "alpha"
    d.mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: t\n")
    _git(ws, "init", "-q")
    _git(ws, "config", "user.email", "t@example.com")
    _git(ws, "config", "user.name", "Test")
    _git(ws, "config", "commit.gpgsign", "false")
    (d / "study.yaml").write_text(_STUDY.format(v="pending"))
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "seed study")
    (d / "study.yaml").write_text(_STUDY.format(v="supported"))
    _git(ws, "add", "-A")
    _git(ws, "commit", "-q", "-m", "edit verdict")
    return ws


def test_published_bundle_has_study_history(git_ws, tmp_path):
    out = tmp_path / "bundle"
    _export_study_history(git_ws, out, ["alpha"])
    data = json.loads((out / "api" / "study-history" / "alpha.json").read_text())
    assert data["entries"] and any(e["kind"] == "commit" for e in data["entries"])
    assert data["versions"]  # study.yaml text baked per commit
    # The newest commit carries a diff vs the previous one.
    newest = [e for e in data["entries"] if e["kind"] == "commit"][0]["sha"]
    assert "+verdict: supported" in data["diffs"][newest]


def test_history_bake_degrades_on_non_git_workspace(tmp_path):
    ws = tmp_path / "plain"
    (ws / "studies" / "alpha").mkdir(parents=True)
    (ws / "workspace.yaml").write_text("name: t\n")
    (ws / "studies" / "alpha" / "study.yaml").write_text("name: alpha\n")
    out = tmp_path / "bundle"
    _export_study_history(ws, out, ["alpha"])
    data = json.loads((out / "api" / "study-history" / "alpha.json").read_text())
    assert data["git_available"] is False
    assert data["versions"] == {} and data["diffs"] == {}
