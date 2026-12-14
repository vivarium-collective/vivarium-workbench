"""Back-compat shim: ``vivarium_workbench.lib.analysis_provider`` is now ``viva_core.analysis_provider``
(viva-core extraction, phase E1c). New code should import ``viva_core.analysis_provider`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import analysis_provider as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.analysis_provider import (  # noqa: F401
        ANALYSIS_PROVIDER_API_VERSION as ANALYSIS_PROVIDER_API_VERSION,
        AnalysisProvider as AnalysisProvider,
        DEFAULT_OUTPUT_LAYOUT as DEFAULT_OUTPUT_LAYOUT,
        ENTRY_POINT_GROUP as ENTRY_POINT_GROUP,
        Optional as Optional,
        OutputLayout as OutputLayout,
        PROVIDERS_ENV as PROVIDERS_ENV,
        Path as Path,
        Protocol as Protocol,
        ProviderVersionError as ProviderVersionError,
        _absent as _absent,
        _apply_override as _apply_override,
        _as_str as _as_str,
        _entry_points as _entry_points,
        _load as _load,
        _lock as _lock,
        _providers as _providers,
        _real_package as _real_package,
        annotations as annotations,
        dataclass as dataclass,
        output_layout as output_layout,
        providers as providers,
        reset as reset,
    )
