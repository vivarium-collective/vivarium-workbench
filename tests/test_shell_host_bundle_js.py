"""`shell_host_bundle_js` rewrites a bundle's baked JS <script> tags into one
shell-first / baked-fallback ordered loader."""
from vivarium_workbench.lib.report import shell_host_bundle_js

BAKED = "/viva-x/workbench/assets"
SHELL = "https://vivaworkbench.org/app/assets"


def test_baked_scripts_become_one_ordered_loader():
    html = (
        '<head><link rel="stylesheet" href="/viva-x/workbench/assets/style.css">\n'
        '<script src="https://cdn.plot.ly/plotly.min.js"></script>\n'
        '<script src="/viva-x/workbench/assets/data-source.js"></script>\n'
        '<p>body</p>\n'
        '<script src="/viva-x/workbench/assets/study-detail.js"></script>\n'
        '</head>'
    )
    out = shell_host_bundle_js(html, BAKED, SHELL)

    # The baked workbench-JS <script src> tags are gone...
    assert '/viva-x/workbench/assets/data-source.js"></script>' not in out
    assert '/viva-x/workbench/assets/study-detail.js"></script>' not in out
    # ...replaced by exactly ONE loader.
    assert out.count("var SHELL=") == 1
    # The loader carries both bases and the files IN ORDER.
    assert '"https://vivaworkbench.org/app/assets/"' in out
    assert '"/viva-x/workbench/assets/"' in out
    assert '["data-source.js", "study-detail.js"]' in out
    # One shell probe + a sequential (onload-chained) loader with per-file baked fallback.
    assert "XMLHttpRequest" in out and "'HEAD'" in out
    assert "onload=function(){nx(i+1);}" in out
    assert "base=BAKED" in out  # offline fallback
    # CSS and external/CDN scripts are untouched.
    assert '<link rel="stylesheet" href="/viva-x/workbench/assets/style.css">' in out
    assert '<script src="https://cdn.plot.ly/plotly.min.js"></script>' in out
    # The surrounding body text is preserved.
    assert "<p>body</p>" in out


def test_noop_without_matching_scripts():
    html = '<head><script src="https://cdn.plot.ly/x.js"></script></head>'
    assert shell_host_bundle_js(html, BAKED, SHELL) == html


def test_noop_without_bases():
    html = '<script src="/viva-x/workbench/assets/data-source.js"></script>'
    assert shell_host_bundle_js(html, "", SHELL) == html
    assert shell_host_bundle_js(html, BAKED, "") == html
