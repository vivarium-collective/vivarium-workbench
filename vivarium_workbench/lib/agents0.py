"""Back-compat shim: ``vivarium_workbench.lib.agents0`` is now ``viva_core.agents0``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.agents0`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import agents0 as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.agents0 import (  # noqa: F401
        Any as Any,
        agents0_json_extract_pair as agents0_json_extract_pair,
        annotations as annotations,
        resolve_agents0_fallback as resolve_agents0_fallback,
        resolve_path as resolve_path,
    )
