"""Back-compat shim: ``vivarium_workbench.lib.study_ontology`` is now ``viva_core.study_ontology``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1c). New code should
import ``viva_core.study_ontology`` directly. Aliased via sys.modules so runtime behaviour is
identical (shared identity, module-level state, monkeypatching); the TYPE_CHECKING
re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import study_ontology as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.study_ontology import (  # noqa: F401
        EXEC_VALUES as EXEC_VALUES,
        REL_ALIASES as REL_ALIASES,
        VERDICT_ALIASES as VERDICT_ALIASES,
        WEAK_AXIS_VALUES as WEAK_AXIS_VALUES,
        _RUN_COMPLETE as _RUN_COMPLETE,
        _engine_derived_verdict as _engine_derived_verdict,
        _parse_verdict_text as _parse_verdict_text,
        _study_has_been_evaluated as _study_has_been_evaluated,
        annotations as annotations,
        canon_relation as canon_relation,
        derive_execution_status as derive_execution_status,
        derive_verdict as derive_verdict,
        resolve_verdict as resolve_verdict,
        run_derived_axes as run_derived_axes,
        two_axis_node_fields as two_axis_node_fields,
        with_run_derived_axes as with_run_derived_axes,
    )
