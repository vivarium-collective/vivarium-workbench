"""The SPA report shell loads KaTeX from the vendored copy (never a CDN) and wires
auto-render. The investigation narrative + study prose are client-rendered by
walkthrough.js, which the SPA shell (index.html.j2) hosts for BOTH the live
dashboard and the published static read-only bundle (publish.py ships the same
frontend + assets/, so the bundle's KaTeX resolves offline). The self-contained
single-file investigation-report.html (PDF export) is a separate, heavier surface
(needs inlined fonts) — deferred; see the ledger. study-detail.html does not load
walkthrough.js and is out of scope.
"""
import re
from pathlib import Path

import vivarium_workbench

_TPL = Path(vivarium_workbench.__file__).parent / "templates"


def _shell(name: str) -> str:
    return (_TPL / name).read_text()


def test_index_shell_loads_vendored_katex_and_autorender():
    h = _shell("index.html.j2")
    assert "vendor/katex/katex.min.css" in h
    assert "vendor/katex/katex.min.js" in h
    assert "vendor/katex/contrib/auto-render.min.js" in h
    assert "renderMathInElement" in h


def test_every_katex_asset_reference_is_vendored_not_cdn():
    h = _shell("index.html.j2")
    refs = re.findall(r'(?:src|href)="([^"]*katex[^"]*)"', h)
    assert refs, "index.html.j2: no katex asset referenced"
    for r in refs:
        assert "vendor/katex/" in r, f"index.html.j2: non-vendored katex ref {r!r}"


def test_vendored_katex_assets_exist_on_disk():
    base = Path(vivarium_workbench.__file__).parent / "static" / "vendor" / "katex"
    assert (base / "katex.min.css").is_file()
    assert (base / "katex.min.js").is_file()
    assert (base / "contrib" / "auto-render.min.js").is_file()
    # fonts resolve from the vendored copy (offline) — the css references fonts/
    assert (base / "fonts").is_dir()
    assert any((base / "fonts").glob("*.woff2"))
