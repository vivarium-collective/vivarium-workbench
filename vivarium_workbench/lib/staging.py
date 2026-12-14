"""Back-compat shim: ``vivarium_workbench.lib.staging`` is now ``viva_core.staging``
(viva-core extraction, phase E1c). New code should import ``viva_core.staging`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import staging as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.staging import (  # noqa: F401
        Path as Path,
        WorkspacePaths as WorkspacePaths,
        _dir as _dir,
        annotations as annotations,
        commit_pathspec as commit_pathspec,
        environment_paths as environment_paths,
        existing as existing,
        science_paths as science_paths,
    )
