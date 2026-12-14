"""Back-compat shim: ``vivarium_workbench.lib.study_migrate`` is now ``viva_core.study_migrate``
(viva-core extraction, phase E1c). New code should import ``viva_core.study_migrate`` directly.
Aliased via sys.modules (runtime-identical: identity, module state, monkeypatching);
the TYPE_CHECKING re-export is only so type checkers see the public API."""
import sys as _sys
from viva_core import study_migrate as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.study_migrate import (  # noqa: F401
        Path as Path,
        StudyMigrationError as StudyMigrationError,
        _detect_producer as _detect_producer,
        _discover_nested_studies as _discover_nested_studies,
        _needs_backfill as _needs_backfill,
        annotations as annotations,
        migrate_studies as migrate_studies,
    )
