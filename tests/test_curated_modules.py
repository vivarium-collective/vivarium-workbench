"""The curated PyPI-installable module manifest (lib/curated_modules.py).

Single source of the known-installable set for both ``local init --with`` and the
MCP ``install_module`` tool, so these pin its resolve/dedup/`all` behaviour.
"""
from __future__ import annotations

from vivarium_workbench.lib import curated_modules as cm


def test_every_module_is_well_formed():
    assert cm.CURATED_MODULES  # non-empty
    for m in cm.CURATED_MODULES:
        assert m.key and m.dist and m.summary
        assert isinstance(m.heavy, bool)
    # keys and dists are each unique
    assert len({m.key for m in cm.CURATED_MODULES}) == len(cm.CURATED_MODULES)
    assert len({m.dist for m in cm.CURATED_MODULES}) == len(cm.CURATED_MODULES)


def test_resolve_accepts_key_or_dist_and_dedups_order_preserving():
    mods, unknown = cm.resolve(["munk", "viva-munk", "cpm"])
    assert unknown == []
    assert [m.key for m in mods] == ["munk", "cpm"]  # munk once, order kept


def test_resolve_all_expands_to_every_module():
    mods, unknown = cm.resolve(["all"])
    assert unknown == []
    assert [m.key for m in mods] == [m.key for m in cm.CURATED_MODULES]


def test_resolve_reports_unknown_and_ignores_blanks():
    mods, unknown = cm.resolve(["cpm", "", "nope", "  "])
    assert [m.key for m in mods] == ["cpm"]
    assert unknown == ["nope"]


def test_resolve_handles_none():
    assert cm.resolve(None) == ([], [])


def test_as_dicts_round_trips_the_public_fields():
    ds = cm.as_dicts()
    assert {d["key"] for d in ds} == set(cm.known_names())
    assert all(set(d) == {"key", "dist", "summary", "heavy"} for d in ds)
