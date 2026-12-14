"""Back-compat shim: ``vivarium_workbench.lib.observables_views`` is now ``viva_core.observables_views``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1c executor-seam tier).
New code should import ``viva_core.observables_views`` directly. Aliased via sys.modules so runtime behaviour
is identical to the original module (shared identity, module-level state, monkeypatching); the
TYPE_CHECKING re-export below is only so type checkers see the public API (server.py re-exports
_observables_for_ref from here for viva-superpowers)."""
import sys as _sys
from viva_core import observables_views as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.observables_views import (  # noqa: F401
        Path as Path,
        _LINEAGE_AGENT_RE as _LINEAGE_AGENT_RE,
        _OBS_CACHE as _OBS_CACHE,
        _OBS_CACHE_TTL_S as _OBS_CACHE_TTL_S,
        _call_obs_worker as _call_obs_worker,
        _observables_for_ref as _observables_for_ref,
        _resolve_registry_ref as _resolve_registry_ref,
        _resolve_spec_params as _resolve_spec_params,
        annotations as annotations,
        augment_lineage_aliases as augment_lineage_aliases,
        build_observables as build_observables,
        build_study_observable_check as build_study_observable_check,
        clear_cache as clear_cache,
        observables_for_ref_payload as observables_for_ref_payload,
    )
