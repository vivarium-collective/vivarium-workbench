"""Back-compat shim: ``vivarium_workbench.lib.references_fetch`` is now ``viva_core.references_fetch``
(viva-core extraction, phase E1c). New code should import ``viva_core.references_fetch`` directly.
Aliased via sys.modules (runtime-identical); TYPE_CHECKING re-export for type checkers."""
import sys as _sys
from viva_core import references_fetch as _mod
_sys.modules[__name__] = _mod
from typing import TYPE_CHECKING as _TYPE_CHECKING
if _TYPE_CHECKING:
    from viva_core.references_fetch import (  # noqa: F401
        EnrichmentRecord as EnrichmentRecord,
        FetchError as FetchError,
        Optional as Optional,
        Path as Path,
        _BULK_DELAY_S as _BULK_DELAY_S,
        _CACHE_FILENAME as _CACHE_FILENAME,
        _DEFAULT_EMAIL as _DEFAULT_EMAIL,
        _USER_AGENT as _USER_AGENT,
        _cache_path as _cache_path,
        _http_get_json as _http_get_json,
        _normalize_author as _normalize_author,
        annotations as annotations,
        asdict as asdict,
        dataclass as dataclass,
        enrich_entries as enrich_entries,
        fetch_crossref_doi as fetch_crossref_doi,
        fetch_missing as fetch_missing,
        fetch_one as fetch_one,
        fetch_unpaywall as fetch_unpaywall,
        field as field,
        load_cache as load_cache,
        resolve_contact_email as resolve_contact_email,
        save_cache as save_cache,
    )
