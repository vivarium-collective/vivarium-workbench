"""The investigation brief ALWAYS shows the Question + Hypothesis editors.

They used to render only ``if (q)`` / ``if (hyp)``, so a fresh GUI-created
investigation (neither field set) offered no way to state them — a new user's
dead end (#1618, Rashmi's second pass). The save path already works
(``/api/prose-edit`` creates the absent top-level field — see
``test_prose_edit_create_fields``); the only blocker was the UI hiding the
editor.

No JS runner in-repo, so this is a source-level wiring assertion over
walkthrough.js, matching the other frontend tests' idiom.
"""

from __future__ import annotations

from pathlib import Path

import vivarium_workbench

WALKTHROUGH = Path(vivarium_workbench.__file__).parent / "static" / "walkthrough.js"


def _render_inv_opening_body(src: str) -> str:
    """The body of ``_renderInvOpening`` (where the brief's Background meta is
    built), from its declaration to the next top-level function."""
    i = src.index("function _renderInvOpening(")
    j = src.index("\n  function ", i + 10)
    return src[i:j]


def test_question_and_hypothesis_meta_are_not_guarded_by_a_value() -> None:
    body = _render_inv_opening_body(WALKTHROUGH.read_text(encoding="utf-8"))
    assert "if (q) _bgMeta.push" not in body, "Question editor still gated on a value"
    assert "if (hyp) _bgMeta.push" not in body, "Hypothesis editor still gated on a value"


def test_an_empty_question_or_hypothesis_still_renders_an_editable_add_prompt() -> None:
    body = _render_inv_opening_body(WALKTHROUGH.read_text(encoding="utf-8"))
    # the always-rendered span carries the inline-edit attrs (so clicking it
    # opens the editor) and shows an Add… prompt when the field is empty.
    assert "_ieAttrs('question'" in body and "_ieAttrs('hypothesis'" in body
    assert "_addPrompt('question')" in body
    assert "_addPrompt('hypothesis')" in body
