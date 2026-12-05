"""resolve_generator_entry resolves a @composite_generator by its SHORT name
(entry.name), even though _REGISTRY is keyed by the fully-qualified module path
(entry.id). That key/name mismatch is what made editable-workspace composites
unrunnable: run_runner/composite_runs/composite_flush all looked them up by the
short spec_id and missed.
"""
from process_bigraph.composite_generator import composite_generator, _REGISTRY

from vivarium_workbench.lib.composite_lookup import resolve_generator_entry


@composite_generator(name="_test_resolve_me")
def _test_resolve_me_gen(core=None):
    return {"state": {}}


def test_registry_is_keyed_by_full_module_path_not_short_name():
    # The gap this helper bridges: the short name is never a registry key.
    assert "_test_resolve_me" not in set(_REGISTRY.keys())
    assert any(
        getattr(e, "name", None) == "_test_resolve_me" for e in _REGISTRY.values()
    )


def test_resolves_by_short_name():
    entry = resolve_generator_entry("_test_resolve_me")
    assert entry is not None
    assert entry.name == "_test_resolve_me"


def test_resolves_by_full_id_too():
    entry = resolve_generator_entry("_test_resolve_me")
    by_id = resolve_generator_entry(entry.id)
    assert by_id is not None and by_id.name == "_test_resolve_me"


def test_missing_returns_none():
    assert resolve_generator_entry("definitely_not_a_composite_xyz") is None


def test_targeted_pkg_import_resolves_without_global_walk(monkeypatch, tmp_path):
    """Cold run-worker hot path: a workspace-local composite must resolve by
    importing its own package, WITHOUT the global discover_generators() walk
    (which imports every installed pbg-*/process dist -- the ~100s cold cost)."""
    import sys
    import process_bigraph.composite_generator as cg

    calls = {"n": 0}
    monkeypatch.setattr(cg, "discover_generators",
                        lambda *a, **k: calls.__setitem__("n", calls["n"] + 1))

    pkgname = "_viva_ws_pkg_under_test"
    pkgdir = tmp_path / pkgname
    pkgdir.mkdir()
    (pkgdir / "__init__.py").write_text(
        "from process_bigraph.composite_generator import composite_generator\n"
        "@composite_generator(name='_ws_only_composite')\n"
        "def _ws_gen(core=None):\n"
        "    return {'state': {}}\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    sys.modules.pop(pkgname, None)

    entry = resolve_generator_entry("_ws_only_composite", pkg=pkgname)
    assert entry is not None and entry.name == "_ws_only_composite"
    assert calls["n"] == 0, "targeted pkg import should resolve without the global walk"


def test_still_falls_back_to_global_walk_when_pkg_misses(monkeypatch):
    """If the targeted package doesn't provide the composite, the global walk is
    still the fallback (correctness preserved)."""
    import process_bigraph.composite_generator as cg
    calls = {"n": 0}
    monkeypatch.setattr(cg, "discover_generators",
                        lambda *a, **k: calls.__setitem__("n", calls["n"] + 1))
    assert resolve_generator_entry("definitely_absent_xyz", pkg="_no_such_pkg_qq") is None
    assert calls["n"] == 1  # walked once as the fallback
