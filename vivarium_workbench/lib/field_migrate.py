"""Back-compat shim: ``vivarium_workbench.lib.field_migrate`` is now ``viva_core.field_migrate``
(viva-core extraction, phase E1c). New code should import ``viva_core.field_migrate`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import field_migrate as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.field_migrate import (  # noqa: F401
        Counter as Counter,
        Dict as Dict,
        List as List,
        Path as Path,
        Tuple as Tuple,
        WorkspacePaths as WorkspacePaths,
        _BARE_FIELD as _BARE_FIELD,
        _authored_study_files as _authored_study_files,
        annotations as annotations,
        migrate_fields as migrate_fields,
        rename_top_level_keys as rename_top_level_keys,
        safe_renames_from_schema as safe_renames_from_schema,
    )
