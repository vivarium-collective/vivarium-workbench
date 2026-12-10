import json
import shutil

import pytest

from vivarium_workbench.lib.frozen import FrozenModeViolation


def _freeze(ws):
    from vivarium_workbench.cli import main as cli
    cli(["freeze", "--workspace", str(ws)])


def test_frozen_publish_matches_live_enumeration(tmp_workspace, tmp_path):
    from vivarium_workbench.publish import build_bundle
    _freeze(tmp_workspace)
    out_live = tmp_path / "live"
    out_frozen = tmp_path / "frozen"
    build_bundle(tmp_workspace, out_live)
    build_bundle(tmp_workspace, out_frozen, frozen=True)
    for rel in ("api/registry.json", "api/catalog.json"):
        assert json.loads((out_live / rel).read_text()) == json.loads((out_frozen / rel).read_text())


def test_frozen_refuses_when_manifest_missing(tmp_workspace, tmp_path):
    from vivarium_workbench.publish import build_bundle
    d = tmp_workspace / "reports" / "frozen"
    if d.exists():
        shutil.rmtree(d)
    with pytest.raises(FrozenModeViolation):
        build_bundle(tmp_workspace, tmp_path / "o", frozen=True)


def test_frozen_refuses_on_corrupt_file(tmp_workspace, tmp_path):
    from vivarium_workbench.publish import build_bundle
    _freeze(tmp_workspace)
    (tmp_workspace / "reports" / "frozen" / "registry.json").write_text("{ not json")
    with pytest.raises(FrozenModeViolation):
        build_bundle(tmp_workspace, tmp_path / "o", frozen=True)


def test_live_publish_unchanged(tmp_workspace, tmp_path):
    from vivarium_workbench.publish import build_bundle
    build_bundle(tmp_workspace, tmp_path / "o")
    assert (tmp_path / "o" / "api" / "registry.json").is_file()
