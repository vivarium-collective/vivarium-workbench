"""Live-dashboard parity: walkthrough.js (which renders the investigation
background/glossary + study prose for both the live app and the published static
bundle) protects $…$/$$…$$ from the markdown inline pass and triggers KaTeX
auto-render after injecting the investigation opening.

walkthrough.js is a served IIFE with no JS unit harness (loom's vitest covers only
loom/), so these assert the wiring is present in the source; the behavioral check
is the manual browser verification recorded in the PR (plan Task 3 Step 5).
"""
from pathlib import Path

import vivarium_workbench

_JS = Path(vivarium_workbench.__file__).parent / "static" / "walkthrough.js"


def _js() -> str:
    return _JS.read_text()


def test_walkthrough_defines_math_shielded_inline():
    js = _js()
    # a single helper shields math spans from the **bold**/*italic*/`code` pass
    assert "_invMarkdownInline" in js


def test_walkthrough_triggers_katex_after_injecting_opening():
    js = _js()
    # after the investigation opening HTML is injected, typeset its math subtree
    assert "__typesetMath" in js
    assert "_renderInvOpening(d)" in js
    # the trigger sits with the opening injection (leadEl), not left to load-time only
    inj = js.index("leadEl.innerHTML = _renderInvOpening(d)")
    assert "__typesetMath" in js[inj: inj + 400]


def test_walkthrough_inline_markdown_routes_through_the_shield():
    js = _js()
    # the lead-markdown inline fn and the brief inline fn both go through the shield,
    # so a `*` or `_` inside $…$ is not mangled into <em>/<strong>
    assert js.count("_invMarkdownInline") >= 3  # def + both call sites (inline, _invInline)
