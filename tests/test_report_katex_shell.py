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


def test_typeset_offers_collision_free_delimiters_and_no_broad_load_scan():
    # KaTeX's own $-scan runs over the final DOM, so ordinary prose with two
    # dollar signs ("$5 locally and $40 on the cluster") would mis-typeset. Two
    # mitigations in the shell: offer \(..\)/\[..\] as collision-free delimiters
    # alongside $…$, and don't scan the whole page on load — the explicit
    # walkthrough.js __typesetMath(host) triggers cover the injected prose, so a
    # stray $ elsewhere in the UI is never typeset.
    h = _shell("index.html.j2")
    assert r"\\(" in h and r"\\[" in h, "collision-free \\(..\\) delimiters missing"
    assert "__typesetMath(document.body)" not in h, "broad load-time body scan not narrowed"


def test_normalize_asset_urls_preserves_nested_vendor_subpath():
    # The vendored KaTeX lives at assets/vendor/katex/* (nested), unlike the flat
    # assets/<file>.js frontend. _normalize_asset_urls must preserve that subpath —
    # flattening it to /assets/katex.min.css references a file that is not there, so
    # the published bundle (and the live /studies route) 404 on the stylesheet.
    from vivarium_workbench.lib.report import _normalize_asset_urls

    out = _normalize_asset_urls(
        '<link href="assets/vendor/katex/katex.min.css?v=9">'
        '<script src="assets/vendor/katex/katex.min.js"></script>'
        '<script src="assets/client.js"></script>'       # flat stays flat
        '<script src="/study-detail.js"></script>'       # root-relative → /assets/<base>
    )
    assert 'href="/assets/vendor/katex/katex.min.css?v=9"' in out
    assert 'src="/assets/vendor/katex/katex.min.js"' in out
    assert 'src="/assets/client.js"' in out
    assert 'src="/assets/study-detail.js"' in out


def test_vendored_katex_assets_exist_on_disk():
    base = Path(vivarium_workbench.__file__).parent / "static" / "vendor" / "katex"
    assert (base / "katex.min.css").is_file()
    assert (base / "katex.min.js").is_file()
    assert (base / "contrib" / "auto-render.min.js").is_file()
    # fonts resolve from the vendored copy (offline) — the css references fonts/
    assert (base / "fonts").is_dir()
    assert any((base / "fonts").glob("*.woff2"))
