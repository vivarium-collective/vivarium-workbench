"""Back-compat shim: ``vivarium_workbench.lib.study_sections`` is now ``viva_core.study_sections``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.study_sections`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import study_sections as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.study_sections import (  # noqa: F401
        Any as Any,
        STUDY_SECTIONS as STUDY_SECTIONS,
        annotations as annotations,
        section_labels as section_labels,
        spa_kinds as spa_kinds,
        study_sections as study_sections,
    )
