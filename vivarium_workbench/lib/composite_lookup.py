"""Back-compat shim: ``vivarium_workbench.lib.composite_lookup`` is now ``viva_core.composite_lookup``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1c executor-seam tier).
New code should import ``viva_core.composite_lookup`` directly. Aliased via sys.modules so runtime behaviour
is identical to the original module (shared identity, module-level state, monkeypatching); the
TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import composite_lookup as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.composite_lookup import (  # noqa: F401
        Any as Any,
        Callable as Callable,
        IN_WORKER_DISCOVER as IN_WORKER_DISCOVER,
        Optional as Optional,
        Path as Path,
        _FULL_PLACEHOLDER as _FULL_PLACEHOLDER,
        _INLINE_PLACEHOLDER as _INLINE_PLACEHOLDER,
        _KNOWN_COMPOSITES_CACHE as _KNOWN_COMPOSITES_CACHE,
        _cast as _cast,
        _composite_top_pkg as _composite_top_pkg,
        _dedupe_alias_composites as _dedupe_alias_composites,
        _derive_module_from_spec_id as _derive_module_from_spec_id,
        _discover_all_composites_live as _discover_all_composites_live,
        _discover_generators_via_worker as _discover_generators_via_worker,
        _discover_installed_composites as _discover_installed_composites,
        _discover_workspace_generators as _discover_workspace_generators,
        _known_composites_ttl as _known_composites_ttl,
        _ref_resolves as _ref_resolves,
        _registry_include_pkgs as _registry_include_pkgs,
        _scan_composites_dir as _scan_composites_dir,
        _spec_record as _spec_record,
        _stem as _stem,
        _study_composite_refs as _study_composite_refs,
        annotate_composite_registered as annotate_composite_registered,
        annotations as annotations,
        baseline_provenance_for_study as baseline_provenance_for_study,
        baseline_steps_for_study as baseline_steps_for_study,
        clear_known_composites_cache as clear_known_composites_cache,
        composite_provenance_index as composite_provenance_index,
        composite_steps_index as composite_steps_index,
        composites_data as composites_data,
        discover_all_composites as discover_all_composites,
        discover_installed_composites_all as discover_installed_composites_all,
        discover_installed_pbg_composites as discover_installed_pbg_composites,
        discover_workspace_composites as discover_workspace_composites,
        filter_composites as filter_composites,
        find_composite_path as find_composite_path,
        is_plain_name as is_plain_name,
        known_composite_ids as known_composite_ids,
        load_spec as load_spec,
        pinned_simulator_installed as pinned_simulator_installed,
        resolve_generator_entry as resolve_generator_entry,
        substitute_parameters as substitute_parameters,
        suggest_composite_ref as suggest_composite_ref,
        unresolved_study_composite_refs as unresolved_study_composite_refs,
    )
