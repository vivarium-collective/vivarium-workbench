"""Back-compat shim: ``vivarium_workbench.lib.workspace_walk`` is now ``viva_core.workspace_walk``
(viva-core extraction, phase E1c). New code should import ``viva_core.workspace_walk`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import workspace_walk as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.workspace_walk import (  # noqa: F401
        Iterable as Iterable,
        Iterator as Iterator,
        Optional as Optional,
        Path as Path,
        _SKIP_DIR_NAMES as _SKIP_DIR_NAMES,
        annotations as annotations,
        iter_workspace_files as iter_workspace_files,
    )
