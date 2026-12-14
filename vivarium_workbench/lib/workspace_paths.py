"""Back-compat shim: ``vivarium_workbench.lib.workspace_paths`` is now ``viva_core.workspace_paths``
(viva-core extraction, docs/viva-core-extraction-plan.md, phase E1c). New code should
import ``viva_core.workspace_paths`` directly. Aliased via sys.modules so runtime behaviour is
identical (shared identity, module-level state, monkeypatching); the TYPE_CHECKING
re-export below is only so type checkers see the public API."""
import sys as _sys
from viva_core import workspace_paths as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.workspace_paths import (  # noqa: F401
        LAYOUT_DEFAULTS as LAYOUT_DEFAULTS,
        LAYOUT_KEYS as LAYOUT_KEYS,
        Optional as Optional,
        Path as Path,
        WorkspacePaths as WorkspacePaths,
        _BaseWorkspacePaths as _BaseWorkspacePaths,
        _clear_load_cache as _clear_load_cache,
        add_ws_to_sys_path as add_ws_to_sys_path,
        annotations as annotations,
        find_workspace_root as find_workspace_root,
        investigation_member_slugs as investigation_member_slugs,
        load_yaml as load_yaml,
        package_slug as package_slug,
        plain_name as plain_name,
        study_dir as study_dir,
        study_yaml_path as study_yaml_path,
    )
