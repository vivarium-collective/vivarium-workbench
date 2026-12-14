"""Back-compat shim: ``vivarium_workbench.lib.workspace_yaml`` is now ``viva_core.workspace_yaml``
(viva-core extraction, phase E1c). New code should import ``viva_core.workspace_yaml`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import workspace_yaml as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.workspace_yaml import (  # noqa: F401
        Path as Path,
        WorkspaceValidationError as WorkspaceValidationError,
        _load as _load,
        _save as _save,
        _schema_path as _schema_path,
        _validate as _validate,
        annotations as annotations,
        load_workspace as load_workspace,
        save_workspace as save_workspace,
        validate_workspace as validate_workspace,
    )
