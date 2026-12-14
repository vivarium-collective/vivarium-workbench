"""Back-compat shim: ``vivarium_workbench.lib.federation`` is now ``viva_core.federation``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1c executor-seam tier).
New code should import ``viva_core.federation`` directly. Aliased via sys.modules so runtime behaviour
is identical to the original module (shared identity, module-level state, monkeypatching); the
TYPE_CHECKING re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import federation as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.federation import (  # noqa: F401
        LinkedWorkspace as LinkedWorkspace,
        Path as Path,
        WorkspacePaths as WorkspacePaths,
        _fed_match as _fed_match,
        _federation_exclude as _federation_exclude,
        _federation_include as _federation_include,
        _federation_list as _federation_list,
        _imported_module_roots as _imported_module_roots,
        _iter_study_specs as _iter_study_specs,
        _repo_name as _repo_name,
        all_federated_investigation_sets as all_federated_investigation_sets,
        all_federated_studies as all_federated_studies,
        annotations as annotations,
        dataclass as dataclass,
        discover_workspace_composites as discover_workspace_composites,
        federated_composites as federated_composites,
        federated_investigation_sets as federated_investigation_sets,
        federated_studies as federated_studies,
        find_federated_study as find_federated_study,
        linked_workspaces as linked_workspaces,
    )
