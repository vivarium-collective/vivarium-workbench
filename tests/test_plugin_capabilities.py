"""Task 1: plugin capability declaration + manifest surfacing."""
import pytest

from vivarium_workbench.plugins import WorkbenchPlugin
from vivarium_workbench.plugins.base import PluginRegistry
from vivarium_workbench.plugins.loader import build_manifest


class _P(WorkbenchPlugin):
    name = "capplug"

    def register(self, reg):
        pass


def test_registry_records_declared_capabilities():
    reg = PluginRegistry(_P())
    reg.capabilities(["runs.db:read"])
    assert reg.contributions().capabilities == ["runs.db:read"]


def test_unknown_capability_rejected():
    reg = PluginRegistry(_P())
    with pytest.raises(ValueError):
        reg.capabilities(["bogus"])


def test_manifest_includes_capabilities():
    reg = PluginRegistry(_P())
    reg.capabilities(["registry:read", "registry:run"])
    entry = build_manifest([reg.contributions()])[0]
    assert entry["capabilities"] == ["registry:read", "registry:run"]
