"""Back-compat shim: ``vivarium_workbench.lib.scaffold_yaml`` is now ``viva_core.scaffold_yaml``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.scaffold_yaml`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import scaffold_yaml as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.scaffold_yaml import (  # noqa: F401
        annotations as annotations,
        v2_investigation_scaffold as v2_investigation_scaffold,
        v4_study_scaffold as v4_study_scaffold,
    )
