"""Back-compat shim: ``vivarium_workbench.lib.active_workspace`` is now ``viva_core.active_workspace``
(viva-core extraction, phase E1c). New code should import ``viva_core.active_workspace`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import active_workspace as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.active_workspace import (  # noqa: F401
        Callable as Callable,
        Path as Path,
        _CLEAR_CBS as _CLEAR_CBS,
        _registered_cbs as _registered_cbs,
        annotations as annotations,
        get_workspace_root as get_workspace_root,
        invalidate as invalidate,
        register_clear_cb as register_clear_cb,
        set_workspace_root as set_workspace_root,
        switch_workspace as switch_workspace,
    )
