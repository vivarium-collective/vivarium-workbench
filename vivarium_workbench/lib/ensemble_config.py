"""Back-compat shim: ``vivarium_workbench.lib.ensemble_config`` is now ``viva_core.ensemble_config``
(viva-core extraction, phase E1c). New code should import ``viva_core.ensemble_config`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import ensemble_config as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.ensemble_config import (  # noqa: F401
        Any as Any,
        Path as Path,
        _DEFAULT_WORKFLOW_CONFIG as _DEFAULT_WORKFLOW_CONFIG,
        annotations as annotations,
        build_workflow_config as build_workflow_config,
        delegation_available as delegation_available,
        is_delegatable_sweep as is_delegatable_sweep,
    )
