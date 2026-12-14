"""Back-compat shim: ``vivarium_workbench.lib.node_store`` is now ``viva_core.node_store``
(viva-core extraction, phase E1c). New code should import ``viva_core.node_store`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import node_store as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.node_store import (  # noqa: F401
        Path as Path,
        WorkspacePaths as WorkspacePaths,
        _NODE_DIRS as _NODE_DIRS,
        annotations as annotations,
        load_study_nodes as load_study_nodes,
        study_dir as study_dir,
    )
