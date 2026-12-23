from vivarium_workbench.lib.mathmd import render_prose_with_math as R


def test_plain_text_is_escaped_unchanged():
    assert R("a < b & c") == "a &lt; b &amp; c"   # matches existing esc()


def test_inline_math_preserved_delimiters_body_not_escaped():
    out = R(r"the rate $0.2\cdot f$ drives it")
    assert r"$0.2\cdot f$" in out            # TeX body + delimiters intact for KaTeX
    assert "the rate " in out


def test_math_adjacent_to_unsafe_text_stays_escaped():
    out = R(r"$x$ <script>")
    assert "$x$" in out
    assert "&lt;script&gt;" in out           # the HTML-unsafe text is still escaped
    assert "<script>" not in out


def test_unbalanced_dollar_is_literal_not_a_delimiter():
    out = R("it cost $5 total")
    assert "$5 total" in out or "$5" in out   # no runaway math span
    assert "katex" not in out.lower()         # nothing typeset


def test_display_math_block():
    out = R(r"$$\Sigma(G)=\varnothing$$")
    assert r"$$\Sigma(G)=\varnothing$$" in out


def test_math_body_special_chars_escaped_but_delimiters_survive():
    # Review Focus #1: `$a<b$` next to unsafe text. The `<` INSIDE the math must be
    # escaped (valid, inert HTML — no stray tag), the `$` delimiters survive, and
    # KaTeX still gets `$a<b$` because it reads the entity-decoded text node.
    out = R(r"$a<b$ <script>")
    assert "$a&lt;b$" in out          # math `<` escaped; `$` delimiters intact
    assert "&lt;script&gt;" in out    # adjacent unsafe text escaped
    assert "<b" not in out            # no raw tag-like sequence anywhere
    assert "<script>" not in out


# ---- Task 1 Step 6: integration on the real Python prose path (_multiline) ----

def test_multiline_preserves_math_and_escapes_unsafe():
    from vivarium_workbench.lib.single_study_report import _multiline
    out = _multiline(r"the field $x^2 < y$ and a <tag>")
    assert "$x^2 &lt; y$" in out       # math delimiters survive, body escaped
    assert "&lt;tag&gt;" in out        # surrounding unsafe text still escaped
    assert "<tag>" not in out


def test_multiline_plain_prose_byte_identical():
    # additive: prose with no `$` is escaped exactly as the prior _h(s) was
    from vivarium_workbench.lib.single_study_report import _multiline
    from viva_core.html_render import esc as _h
    s = "a < b & c"
    assert _multiline(s) == _h(s)
