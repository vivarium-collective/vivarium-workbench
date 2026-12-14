"""Back-compat shim: ``vivarium_workbench.lib.analysis_tools_simularium`` is now ``viva_core.analysis_tools_simularium``
(viva-core extraction, phase E1c). New code should import ``viva_core.analysis_tools_simularium`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import analysis_tools_simularium as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.analysis_tools_simularium import (  # noqa: F401
        Path as Path,
        WorkspacePaths as WorkspacePaths,
        _served_url as _served_url,
        annotations as annotations,
        studies_with_simularium as studies_with_simularium,
    )
