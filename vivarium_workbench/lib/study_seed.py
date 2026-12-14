"""Back-compat shim: ``vivarium_workbench.lib.study_seed`` is now ``viva_core.study_seed``
(viva-core extraction, phase E1c). New code should import ``viva_core.study_seed`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import study_seed as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.study_seed import (  # noqa: F401
        Path as Path,
        WorkspacePaths as WorkspacePaths,
        _add_to_parent_investigations as _add_to_parent_investigations,
        _seed_from_finding as _seed_from_finding,
        _seed_from_proposal as _seed_from_proposal,
        _select_proposal as _select_proposal,
        _slugify as _slugify,
        _unique_dir as _unique_dir,
        annotations as annotations,
        investigation_member_slugs as investigation_member_slugs,
        seed_followup_study as seed_followup_study,
    )
