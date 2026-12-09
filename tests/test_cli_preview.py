"""`vivarium-workbench preview` builds a read-only bundle of a workspace and
serves it locally, so the PUBLISHED read-only view (and, with --hub, the
vivaworkbench.org hub rendering) can be eyeballed without a publish → PR →
hub-rebuild round-trip. These tests use --no-serve so they build only and never
bind a socket."""
from pathlib import Path

from vivarium_workbench.cli import main

FIXTURE = Path(__file__).parent / "_fixtures" / "ws_increase_demo"


def test_preview_no_serve_builds_readonly_bundle(tmp_path):
    out = tmp_path / "out"
    rc = main(["preview", "--workspace", str(FIXTURE), "--out", str(out), "--no-serve"])
    assert rc == 0
    # the static read-only bundle a visitor to the published site would see
    assert (out / "bundle" / "index.html").is_file()
    # it carries the frontend assets, including the Branch-source driver
    assert (out / "bundle" / "assets" / "branch-source.js").is_file()
    # without --hub, no hub shell is built
    assert not (out / "app").exists()


def test_preview_hub_also_builds_shell(tmp_path):
    out = tmp_path / "out"
    rc = main(["preview", "--workspace", str(FIXTURE), "--out", str(out), "--hub", "--no-serve"])
    assert rc == 0
    assert (out / "bundle" / "index.html").is_file()
    # --hub also builds the vivaworkbench.org hub shell, opened over the bundle
    assert (out / "app" / "index.html").is_file()


def test_preview_rejects_non_workspace(tmp_path):
    # a dir with no workspace.yaml is refused before anything is built
    rc = main(["preview", "--workspace", str(tmp_path), "--no-serve"])
    assert rc == 2
