"""lib/plotly_cdn — rewrite the cdn.plot.ly loader to the jsdelivr mirror."""
from __future__ import annotations

from vivarium_workbench.lib.plotly_cdn import PORTABLE_PLOTLY_SRC, portable_plotly_html


def test_rewrites_cdn_plotly_to_jsdelivr():
    html = '<div id="viz"></div><script src="https://cdn.plot.ly/plotly-2.27.0.min.js"></script>'
    out = portable_plotly_html(html)
    assert "cdn.plot.ly" not in out
    assert "cdn.jsdelivr.net" in out
    assert PORTABLE_PLOTLY_SRC in out


def test_rewrites_any_plotly_version():
    html = '<script src="http://cdn.plot.ly/plotly-1.58.5.js" charset="utf-8"></script>'
    assert "cdn.plot.ly" not in portable_plotly_html(html)


def test_no_op_without_a_cdn_plotly_loader():
    for html in ("", "<p>no plot here</p>", '<script src="/local/plotly.js"></script>'):
        assert portable_plotly_html(html) == html
