"""Back-compat shim: ``vivarium_workbench.lib.ephemeral_study`` is now ``viva_core.ephemeral_study``
(viva-core extraction, phase E1c). New code should import ``viva_core.ephemeral_study`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import ephemeral_study as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.ephemeral_study import (  # noqa: F401
        _by_name as _by_name,
        _flatten_analyses as _flatten_analyses,
        annotations as annotations,
        ephemeral_study_spec as ephemeral_study_spec,
        merge_declarations as merge_declarations,
    )
