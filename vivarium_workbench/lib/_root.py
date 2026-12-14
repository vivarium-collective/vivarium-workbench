"""Back-compat shim: ``vivarium_workbench.lib._root`` is now ``viva_core._root``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1c). New code should
import ``viva_core._root`` directly. Aliased via sys.modules so runtime behaviour is
identical (shared identity, module-level state, monkeypatching); the TYPE_CHECKING
re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import _root as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core._root import (  # noqa: F401
        Optional as Optional,
        Path as Path,
        WorkspacePaths as WorkspacePaths,
        _REQUEST_WS_ROOT as _REQUEST_WS_ROOT,
        _WS_PATHS as _WS_PATHS,
        _WS_ROOT as _WS_ROOT,
        annotations as annotations,
        get_workspace_root as get_workspace_root,
        reset_request_workspace_root as reset_request_workspace_root,
        set_request_workspace_root as set_request_workspace_root,
        set_workspace_root as set_workspace_root,
        workspace_paths as workspace_paths,
        workspace_root as workspace_root,
    )
