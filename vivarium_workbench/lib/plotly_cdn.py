"""Back-compat shim: ``vivarium_workbench.lib.plotly_cdn`` is now ``viva_core.plotly_cdn``
(viva-core extraction, phase E1c). New code should import ``viva_core.plotly_cdn`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import plotly_cdn as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.plotly_cdn import (  # noqa: F401
        PORTABLE_PLOTLY_SRC as PORTABLE_PLOTLY_SRC,
        _CDN_PLOTLY_RE as _CDN_PLOTLY_RE,
        annotations as annotations,
        portable_plotly_html as portable_plotly_html,
    )
