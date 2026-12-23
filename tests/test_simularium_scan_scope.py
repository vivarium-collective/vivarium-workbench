"""The per-run ``simularium`` capability is derived from only the one study it
belongs to — never a whole-workspace walk per run.

A study dir also holds raw run output (``parquet-runs/``, zarr stores) that can
reach hundreds of thousands of files. The old derivation called the
whole-workspace ``studies_with_simularium`` scanner once per run row, so opening
the dashboard walked every study dir many times over and hung (reported by Alex
Patrie against #2120). Now it checks only the run's own study's ``viz/`` tree
(viva-core ``study_trajectories``).
"""
from __future__ import annotations

from pathlib import Path

import yaml

from vivarium_workbench.lib import simulations_index as si


def _ws(tmp_path: Path) -> Path:
    (tmp_path / "workspace.yaml").write_text(
        yaml.safe_dump({"name": "t", "package_path": "p"}), encoding="utf-8")
    return tmp_path


def _study(ws: Path, slug: str) -> Path:
    sd = ws / "studies" / slug
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "study.yaml").write_text(yaml.safe_dump({"name": slug}), encoding="utf-8")
    return sd


def _traj(study_dir: Path, name: str = "run") -> Path:
    d = study_dir / "viz" / "simularium"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.simularium"
    f.write_text('{"trajectoryInfo": {}}', encoding="utf-8")
    return f


def test_cap_present_for_study_with_trajectory(tmp_path, monkeypatch):
    ws = _ws(tmp_path)
    _traj(_study(ws, "a"), "a")
    monkeypatch.setattr(si._root, "workspace_root", lambda: str(ws))
    assert "simularium" in si._study_pack_capabilities("a")


def test_cap_absent_for_study_without_trajectory(tmp_path, monkeypatch):
    ws = _ws(tmp_path)
    _study(ws, "b")  # no viz/ trajectory
    monkeypatch.setattr(si._root, "workspace_root", lambda: str(ws))
    assert "simularium" not in si._study_pack_capabilities("b")


def test_deriving_one_study_never_walks_another(tmp_path, monkeypatch):
    # Study a has a trajectory; study b is a decoy holding raw run output and no
    # trajectory. Deriving a's capability must not touch b at all — the per-run
    # path no longer scans the whole workspace.
    ws = _ws(tmp_path)
    _traj(_study(ws, "a"), "a")
    b = _study(ws, "b")
    (b / "parquet-runs" / "exp").mkdir(parents=True)
    monkeypatch.setattr(si._root, "workspace_root", lambda: str(ws))

    walked = []
    real_rglob = Path.rglob

    def rglob(self, pattern, *args, **kwargs):
        walked.append(Path(self))
        return real_rglob(self, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, "rglob", rglob)
    caps = si._study_pack_capabilities("a")
    assert "simularium" in caps
    assert all(str(b) not in str(p) for p in walked), walked
