"""One portable Plotly CDN for emitted figure HTML.

process_bigraph's visualization render (and a couple of our own figure writers)
load Plotly from ``cdn.plot.ly``. Claude's file previews and artifacts block that
host, so a run's ``viz_html`` — which the viva-local MCP connector hands back —
won't render in chat. jsdelivr serves the identical bundle, is allowed, and works
in ordinary browsers too, so we rewrite emitted figure HTML to it at the point it
is written. See viva-local connector feedback (2026-12-07), item 2.
"""
from __future__ import annotations

import re

#: jsdelivr mirror of the plotly.js bundle, pinned to the version process_bigraph
#: renders against (keep in step if that version moves).
PORTABLE_PLOTLY_SRC = "https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.27.0/plotly.min.js"

# Matches the cdn.plot.ly loader at any plotly version, min or not.
_CDN_PLOTLY_RE = re.compile(r"https?://cdn\.plot\.ly/plotly-[\d.]+(?:\.min)?\.js")


def portable_plotly_html(html: str) -> str:
    """Rewrite any ``cdn.plot.ly`` plotly loader in ``html`` to the jsdelivr mirror.

    A no-op (returns the input unchanged) when there is nothing to rewrite, so it
    is safe to call on every emitted panel."""
    if not html or "cdn.plot.ly" not in html:
        return html
    return _CDN_PLOTLY_RE.sub(PORTABLE_PLOTLY_SRC, html)
