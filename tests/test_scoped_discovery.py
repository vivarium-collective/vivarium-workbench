"""Scoped composite-generator discovery (lib/composite_subprocess).

The run path used to call ``discover_generators()`` on every run, which imports
every module of every installed bigraph package (3500+ modules — cobra, fipy, ...)
just to fire ``@composite_generator`` decorators. ``_ensure_generator_registered``
scopes that to the spec's own module, falling back to the full walk only when the
module is missing. These tests pin that behavior with the full walk monkeypatched
out, so they can't accidentally pay (or hide) the 12 s cost.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from vivarium_workbench.lib import composite_subprocess as cs
from vivarium_workbench.lib import smoke


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ws = smoke.scaffold_workspace(tmp_path, name="scope-ws")
    sys.path.insert(0, str(ws))
    yield ws
    sys.path[:] = [p for p in sys.path if p != str(ws)]


def _count_full_walks(monkeypatch) -> list:
    """Replace the expensive full walk with a counter; return the call log."""
    from process_bigraph import composite_generator as cg
    calls: list = []
    monkeypatch.setattr(cg, "discover_generators", lambda *a, **k: calls.append(1))
    return calls


def test_resolvable_module_skips_the_full_walk(ws: Path, monkeypatch):
    # pbg_smoke.composites imports fine (a file-based/yaml composite lives there);
    # the helper must NOT fall back to the full bigraph-package walk.
    calls = _count_full_walks(monkeypatch)
    cs._ensure_generator_registered("pbg_smoke.composites.lotka-volterra")
    assert calls == []


def test_missing_module_falls_back_to_full_walk(monkeypatch):
    # An id whose module cannot be imported might be a generator registered
    # elsewhere — only then do we pay for the full walk (correctness preserved).
    calls = _count_full_walks(monkeypatch)
    cs._ensure_generator_registered("no_such_pkg_zzz.composites.foo")
    assert calls == [1]
