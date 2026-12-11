"""`_write_hub_json` bakes the workspace.yaml `hub:` block into <bundle>/hub.json."""
import json
from pathlib import Path

from vivarium_workbench.publish import _write_hub_json


def _ws(tmp_path: Path, body: str) -> Path:
    (tmp_path / "workspace.yaml").write_text(body, encoding="utf-8")
    return tmp_path


def test_hub_block_is_baked(tmp_path):
    ws = _ws(tmp_path, (
        "name: demo\n"
        "hub:\n"
        "  publish: true\n"
        "  name: My Workspace\n"
        "  blurb: A one-line description.\n"
        "  tags: [spatial, methods]\n"
        "  avatar: assets/avatar.png\n"
    ))
    out = tmp_path / "bundle"
    out.mkdir()
    _write_hub_json(ws, out)
    hub = json.loads((out / "hub.json").read_text(encoding="utf-8"))
    assert hub == {
        "publish": True,
        "name": "My Workspace",
        "blurb": "A one-line description.",
        "tags": ["spatial", "methods"],
        "avatar": "assets/avatar.png",
    }


def test_no_hub_block_writes_nothing(tmp_path):
    ws = _ws(tmp_path, "name: demo\n")
    out = tmp_path / "bundle"
    out.mkdir()
    _write_hub_json(ws, out)
    assert not (out / "hub.json").exists()


def test_publish_false_opt_out_is_preserved(tmp_path):
    ws = _ws(tmp_path, "name: demo\nhub:\n  publish: false\n")
    out = tmp_path / "bundle"
    out.mkdir()
    _write_hub_json(ws, out)
    hub = json.loads((out / "hub.json").read_text(encoding="utf-8"))
    assert hub == {"publish": False}
