"""Back-compat shim: ``vivarium_workbench.lib.chain_derivation`` is now ``viva_core.chain_derivation``
(viva-core extraction, phase E1c). New code should import ``viva_core.chain_derivation`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import chain_derivation as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.chain_derivation import (  # noqa: F401
        _DECISION_OUTCOME as _DECISION_OUTCOME,
        _EVIDENCE_STATE as _EVIDENCE_STATE,
        _STATUS_VERDICT as _STATUS_VERDICT,
        _lift_finding_list as _lift_finding_list,
        _prov as _prov,
        _prov_computed as _prov_computed,
        annotations as annotations,
        derive_chain_nodes as derive_chain_nodes,
        lift_report_card_findings as lift_report_card_findings,
    )
