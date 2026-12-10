"""Frozen-mode primitives: a swallow-proof error and the committed-JSON reader.

stdlib only (no import of env_worker_pool) so there is no import cycle.
"""
from __future__ import annotations

import json
from pathlib import Path


class FrozenModeViolation(BaseException):
    """Raised when frozen mode would touch the live workspace/env-worker.

    Subclasses BaseException on purpose: builder wrappers use
    ``except Exception`` to degrade to empty output, and a missed touchpoint
    must abort loudly instead of producing a blank bundle.
    """


def _frozen_dir(ws_root: Path) -> Path:
    return Path(ws_root) / "reports" / "frozen"


def read_frozen(ws_root: Path, name: str) -> dict:
    """Load ``reports/frozen/<name>.json``; raise if missing or invalid."""
    p = _frozen_dir(ws_root) / f"{name}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FrozenModeViolation(f"frozen file missing: {p}") from None
    except (ValueError, OSError) as e:
        raise FrozenModeViolation(f"frozen file unreadable/invalid: {p}: {e}") from None


def frozen_available(ws_root: Path) -> bool:
    return (_frozen_dir(ws_root) / "manifest.json").is_file()
