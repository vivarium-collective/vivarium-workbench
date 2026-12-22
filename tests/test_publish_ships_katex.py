"""The published static bundle must ship the vendored KaTeX (nested under
static/vendor/katex/) so the offline read-only report typesets math with no
network — the live server serves static/ directly, but the bundle needs a copy.
"""
from vivarium_workbench.lib.report import _copy_assets


def test_copy_assets_ships_vendored_katex(tmp_path):
    _copy_assets(tmp_path)
    base = tmp_path / "vendor" / "katex"
    assert (base / "katex.min.js").is_file()
    assert (base / "katex.min.css").is_file()
    assert (base / "contrib" / "auto-render.min.js").is_file()
    assert any((base / "fonts").glob("*.woff2"))


def test_copy_assets_still_skips_loom_viewer(tmp_path):
    # the recursive copy must stay targeted — not drag in the heavy loom viewer
    _copy_assets(tmp_path)
    assert not (tmp_path / "bigraph-loom").exists()
