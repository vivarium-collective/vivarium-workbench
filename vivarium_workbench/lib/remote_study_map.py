"""Back-compat shim: ``vivarium_workbench.lib.remote_study_map`` is now ``viva_core.remote_study_map``
(viva-core extraction, phase E1c). New code should import ``viva_core.remote_study_map`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import remote_study_map as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.remote_study_map import (  # noqa: F401
        Path as Path,
        annotations as annotations,
        infer_study_slug as infer_study_slug,
        load_rules as load_rules,
    )
