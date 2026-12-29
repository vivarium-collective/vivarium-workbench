"""Unit tests for lib.composite_coupling.coupling_report — the per-store
coupling surface (positive resolved guarantees + negative shift obligations)
read from process-bigraph's wire-check kernel and attached to the composite
audit.

Drives the real kernel with tiny live composites (the same construction
process-bigraph's own coupling tests use), so the surface is exercised against
the authoritative detector, not a re-implementation.
"""
import json

import pytest
from process_bigraph import Composite, allocate_core, process

pytest.importorskip("bigraph_schema.coupling")

from vivarium_workbench.lib.composite_coupling import coupling_report


def _build(out_type, watch_type, has_producer=True):
    """Prod emits ``out_type`` onto store y; Watch reads y as ``watch_type``."""
    @process(inputs={}, outputs={'y': out_type})
    def _Prod(state, interval):
        return {'y': 1.0}

    @process(inputs={'y': watch_type}, outputs={})
    def _Watch(state, interval):
        return {}

    core = allocate_core()
    core.register_link('Prod', _Prod)
    core.register_link('Watch', _Watch)
    state = {
        'y': 0.0,
        'watch': {'_type': 'process', 'address': 'local:Watch', 'config': {},
                  'inputs': {'y': ['y']}, 'outputs': {}},
    }
    if has_producer:
        state['prod'] = {'_type': 'process', 'address': 'local:Prod', 'config': {},
                         'inputs': {}, 'outputs': {'y': ['y']}}
    return Composite({'state': state}, core=core)


def test_resolved_store_is_reported():
    rep = coupling_report(_build('float', 'float'))
    assert rep['status'] == 'available'
    assert rep['shifts'] == []
    by = {r['store']: r for r in rep['resolved']}
    assert 'y' in by
    r = by['y']
    assert r['update_mode'] == 'add'
    assert r['dimension'] is None
    assert r['producers'] == 1
    assert r['trust'] == 'structural'
    assert r['store_path'] == ['y']


def test_shifting_store_is_an_obligation_not_a_guarantee():
    rep = coupling_report(_build('float', 'overwrite[float]'))
    assert rep['status'] == 'available'
    shift_stores = {s['store'] for s in rep['shifts']}
    assert 'y' in shift_stores
    assert 'y' not in {r['store'] for r in rep['resolved']}
    # the obligation carries a human-readable message
    assert any(s['message'] for s in rep['shifts'])


def test_degrades_on_non_composite_without_raising():
    rep = coupling_report(object())
    assert rep['status'] == 'unavailable'
    assert 'notice' in rep


def test_report_is_json_serializable():
    rep = coupling_report(_build('float', 'overwrite[float]'))
    json.dumps(rep)  # must not raise
