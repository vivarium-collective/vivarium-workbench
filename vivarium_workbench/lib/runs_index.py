"""Back-compat shim: ``vivarium_workbench.lib.runs_index`` is now ``viva_core.runs_index``
(viva-core extraction, phase E1c). New code should import ``viva_core.runs_index`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import runs_index as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.runs_index import (  # noqa: F401
        annotations as annotations,
        emitter_type_of as emitter_type_of,
    )
