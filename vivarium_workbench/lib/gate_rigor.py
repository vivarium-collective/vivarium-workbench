"""Back-compat shim: ``vivarium_workbench.lib.gate_rigor`` is now ``viva_core.gate_rigor``
(viva-core extraction, phase E1c). New code should import ``viva_core.gate_rigor`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import gate_rigor as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.gate_rigor import (  # noqa: F401
        GATE_CLASSES as GATE_CLASSES,
        _COMPLETE_STATUSES as _COMPLETE_STATUSES,
        _classify_local as _classify_local,
        _is_narrated as _is_narrated,
        _outcomes_by_test as _outcomes_by_test,
        annotations as annotations,
        classify_gates as classify_gates,
        is_expected_fail as is_expected_fail,
        test_gate_class as test_gate_class,
        verdict_count_split as verdict_count_split,
    )
