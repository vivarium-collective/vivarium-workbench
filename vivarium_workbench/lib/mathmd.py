"""Make report prose math-aware for KaTeX, without opening an escaping hole.

Report prose is HTML-escaped before it reaches the page. Math must survive that
so KaTeX's ``renderMathInElement`` can typeset it — but the surrounding text, and
any HTML-special characters *inside* the math, must still be inert.

The key fact that makes this simple and safe: ``renderMathInElement`` scans the
DOM's **text nodes**, whose values the browser has already entity-decoded. So a
math body written ``$a<b$`` and emitted as ``$a&lt;b$`` reaches KaTeX as the text
``$a<b$`` (correct TeX) while the HTML never carries a raw ``<`` (no stray tag, no
injection). And an HTML escaper never touches ``$`` / ``\`` / ``^`` / ``_``, so the
``$…$`` and ``$$…$$`` delimiters and the TeX control characters ride through
escaping untouched and KaTeX still finds them.

Therefore the whole transform is: **escape the text as usual.** The delimiters
survive for free; the math body is escaped (valid, inert HTML) yet decodes back to
the exact TeX for KaTeX. This is additive — prose with no ``$`` is escaped exactly
as before — and it does not re-introduce the injection that leaving the body raw
would (``$a<b$`` → a literal ``<b…`` tag). These functions are the single seam the
live ``walkthrough.js`` math pass mirrors.
"""
from __future__ import annotations

import html


def render_prose_with_math(text: str, *, display_ok: bool = True) -> str:
    """HTML-escape ``text`` such that ``$…$`` / ``$$…$$`` survive for KaTeX.

    Identical to :func:`html.escape` on the text — the ``$`` delimiters are not
    HTML-special, so they pass through, and the escaped math body decodes back to
    the raw TeX in the DOM text node KaTeX reads. ``display_ok`` is accepted for
    symmetry with callers that distinguish inline-only contexts; the escaping is
    the same either way (the delimiters, not this function, select display vs
    inline at render time).
    """
    if not text:
        return ""
    return html.escape(text)


def protect_and_escape(text: str, escape_fn) -> str:
    """Escape ``text`` with a caller-supplied escaper, preserving math delimiters.

    Use this at a call site that must keep its existing escaper (e.g. the report
    builders' ``viva_core.html_render.esc``). The ``$`` delimiters survive as long
    as ``escape_fn`` does not escape ``$`` — which every HTML-entity escaper
    (``html.escape`` and anything built on it) satisfies.
    """
    if not text:
        return ""
    return escape_fn(text)
