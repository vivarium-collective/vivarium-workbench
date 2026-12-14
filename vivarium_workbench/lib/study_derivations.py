"""Back-compat shim: ``vivarium_workbench.lib.study_derivations`` is now ``viva_core.study_derivations``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1b). New code should
import ``viva_core.study_derivations`` directly. Aliased via sys.modules so runtime behaviour is
identical to the original module (shared identity, module-level state, monkeypatching);
the TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import study_derivations as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.study_derivations import (  # noqa: F401
        GATE_RESULT_NORM as GATE_RESULT_NORM,
        GATE_TO_VERDICT as GATE_TO_VERDICT,
        RUN_COMPLETED as RUN_COMPLETED,
        RUN_ERRORED as RUN_ERRORED,
        annotations as annotations,
        as_findings as as_findings,
        canonical_run as canonical_run,
        conclusion_verdicts as conclusion_verdicts,
        derived_block as derived_block,
        insight as insight,
        key_metrics as key_metrics,
        latest_outcomes as latest_outcomes,
        norm_gate_result as norm_gate_result,
        run_derived_verdict as run_derived_verdict,
        verdict as verdict,
    )
