"""Server-side loader for the viva-catalog ecosystem ledger.

Fetches the canonical published ``ecosystem-index.json`` (node ``kind`` +
``reuses`` / ``simulator_refs`` edges + ``methods``), caches it in-process with
a TTL, and falls back to the bundled ``viva_catalog`` snapshot (then an empty
index) when the network is unavailable.

This keeps the live workbench CORS-free: the browser reads ``/api/ecosystem-index``
and the server does the single outbound fetch, cached across clients. viva-catalog
rebuilds the published ledger nightly, so the map/methods views stay current
without the workbench shipping a fresh snapshot.
"""
from __future__ import annotations

import json
import time
import urllib.request

PUBLISHED_URL = "https://vivarium-collective.github.io/viva-catalog/ecosystem-index.json"
_TTL_SECONDS = 3600.0
_FETCH_TIMEOUT = 8.0

# In-process cache: {"at": monotonic-seconds, "data": ledger-dict|None}.
_cache: dict = {"at": 0.0, "data": None}


def _fetch_published() -> dict | None:
    """Fetch + parse the published ledger; None on any failure or empty payload.

    Sends a generic client User-Agent only (no workspace / user data leaves the
    machine — the URL is a public GitHub Pages asset).
    """
    try:
        req = urllib.request.Request(PUBLISHED_URL, headers={"User-Agent": "vivarium-workbench"})
        with urllib.request.urlopen(req, timeout=_FETCH_TIMEOUT) as resp:  # noqa: S310 (fixed https URL)
            if getattr(resp, "status", 200) != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 — network/parse failure → caller falls back
        return None
    if isinstance(data, dict) and data.get("repos"):
        return data
    return None


def _bundled() -> dict:
    """The shipped-with-viva_catalog snapshot (can lag the published ledger)."""
    try:
        import viva_catalog  # noqa: PLC0415

        data = viva_catalog.load_ecosystem_index()
        if isinstance(data, dict):
            return data
    except Exception:  # noqa: BLE001
        pass
    return {"repos": []}


def load_ecosystem_ledger(force: bool = False) -> dict:
    """Return the ecosystem ledger, preferring a fresh published copy.

    Order: a cached copy within the TTL → a fresh network fetch → a stale cached
    copy → the bundled snapshot → an empty index. ``force`` bypasses the TTL.
    """
    now = time.monotonic()
    if not force and _cache["data"] is not None and (now - _cache["at"]) < _TTL_SECONDS:
        return _cache["data"]
    live = _fetch_published()
    if live is not None:
        _cache["at"] = now
        _cache["data"] = live
        return live
    if _cache["data"] is not None:  # stale is better than nothing
        return _cache["data"]
    return _bundled()
