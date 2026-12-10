import pytest
from pathlib import Path
from vivarium_workbench.lib import frozen, env_worker_pool as ewp

def test_violation_is_not_exception():
    assert issubclass(frozen.FrozenModeViolation, BaseException)
    assert not issubclass(frozen.FrozenModeViolation, Exception)

def test_forbid_pool_makes_get_pool_raise():
    ewp.forbid_pool("test")
    try:
        with pytest.raises(frozen.FrozenModeViolation):
            ewp.get_pool()
    finally:
        ewp.allow_pool()

def test_except_exception_does_not_swallow():
    ewp.forbid_pool("test")
    try:
        swallowed = False
        with pytest.raises(frozen.FrozenModeViolation):  # escapes the inner handler
            try:
                ewp.get_pool()
            except Exception:        # the publish builder wrapper shape
                swallowed = True
        assert swallowed is False  # BaseException slips past `except Exception`
    finally:
        ewp.allow_pool()

def test_forbid_pool_makes_call_raise():
    ewp.forbid_pool("test")
    try:
        pool = ewp.WorkerPool()
        with pytest.raises(frozen.FrozenModeViolation):
            pool.call("/tmp/nonexistent-ws", "list_composites")
    finally:
        ewp.allow_pool()

def test_read_frozen_missing_raises(tmp_path):
    with pytest.raises(frozen.FrozenModeViolation):
        frozen.read_frozen(tmp_path, "registry")

def test_read_frozen_reads_committed(tmp_path):
    d = tmp_path / "reports" / "frozen"; d.mkdir(parents=True)
    (d / "registry.json").write_text('{"processes": [], "types": []}')
    assert frozen.read_frozen(tmp_path, "registry") == {"processes": [], "types": []}
    assert frozen.frozen_available(tmp_path) is False   # no manifest yet
    (d / "manifest.json").write_text("{}")
    assert frozen.frozen_available(tmp_path) is True
