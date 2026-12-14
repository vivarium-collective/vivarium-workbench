"""Back-compat shim: ``vivarium_workbench.lib.imports`` is now ``viva_core.imports``
(viva-core extraction, phase E1c). New code should import ``viva_core.imports`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import imports as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.imports import (  # noqa: F401
        ImportMode as ImportMode,
        Literal as Literal,
        Path as Path,
        WorkspaceValidationError as WorkspaceValidationError,
        annotations as annotations,
        load_workspace as load_workspace,
        register_import as register_import,
        save_workspace as save_workspace,
    )
