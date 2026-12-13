"""The run subprocess must DECODE its child's stdout as UTF-8, not the locale.

Companion to ``test_subprocess_script_encoding`` (the write/encode side). The
script WRITE was fixed to encode UTF-8; the subprocess READ still decoded stdout
with ``text=True`` and no ``encoding``, i.e. the locale default — ascii in a
container, and under some mac locales. A v2ecoli composite prints non-ASCII to
stdout (``→``, ``—``, ``µ``), so ``run_composite_subprocess``'s
``subprocess.run(..., text=True)`` raised

    UnicodeDecodeError: 'ascii' codec can't decode byte 0xe2 in position 229

AFTER the run row was written — and the error escaped the inner
``except TimeoutExpired``, through the ``finally``, out of the function as a 500,
leaving the run row stuck on ``running`` (Rashmi, #1618 second pass).

Source-level + mechanism, because — exactly as the encode-side companion notes —
the failure only reproduces under an ascii locale, which pytest cannot portably
impose on an already-running interpreter.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest

import vivarium_workbench.lib.composite_subprocess as cs


def _run_call_windows(src: str, span: int = 320) -> list[str]:
    """Every ``subprocess.run(`` call site, as a window over the call's kwargs.

    Comments are stripped *first*, so a long explanatory comment inside the call
    (there is one at the launch site) cannot push the kwargs out of the window.
    """
    code_lines = (line.split("#", 1)[0] for line in src.splitlines())
    no_comments = "\n".join(line for line in code_lines if line.strip())
    windows = []
    start = 0
    while True:
        i = no_comments.find("subprocess.run(", start)
        if i < 0:
            break
        windows.append(no_comments[i : i + span])
        start = i + 1
    return windows


def test_every_subprocess_run_decodes_utf8_not_the_locale() -> None:
    """Both call sites must pin the decode to UTF-8 with a tolerant error mode, so
    a child's non-ASCII stdout never aborts the run it belongs to."""
    src = Path(cs.__file__).read_text(encoding="utf-8")
    windows = _run_call_windows(src)
    assert windows, "no subprocess.run call sites found — test premise moved"
    for w in windows:
        assert 'encoding="utf-8"' in w, f"locale-dependent decode near: {w[:140]!r}"
        assert 'errors="replace"' in w, f"a stray byte must not fail the run: {w[:140]!r}"


def test_reading_non_ascii_under_ascii_would_have_failed() -> None:
    """Mechanism, directly: ``text=True`` with no encoding yields exactly this
    under an ascii locale, and ``errors='replace'`` is what tolerates it — even a
    truncated multibyte sequence at the buffer edge."""
    raw = "step → done —\n".encode("utf-8")

    ascii_stream = io.TextIOWrapper(io.BytesIO(raw), encoding="ascii")
    with pytest.raises(UnicodeDecodeError):
        ascii_stream.read()

    # UTF-8 decodes it; errors="replace" tolerates even a severed lead byte.
    io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace").read()
    io.TextIOWrapper(
        io.BytesIO(raw + b"\xe2"), encoding="utf-8", errors="replace"
    ).read()


def test_a_decode_error_is_not_a_timeout() -> None:
    """Why the existing guard did not save the run: the launch's only ``except``
    was ``TimeoutExpired``, and a decode error is neither that nor a subclass — it
    escaped as an uncaught 500."""
    assert not issubclass(UnicodeDecodeError, subprocess.TimeoutExpired)


def test_the_launch_fails_closed_on_any_error_not_just_timeout() -> None:
    """A launch/decode crash must leave the run ``failed``, not stuck on
    ``running``. The inner ``try`` caught only ``TimeoutExpired``, so the row the
    caller wrote before launch was never completed on any other error.

    Anchored to the region *after* the timeout handler's ``504)`` return and
    *before* the launch ``try``'s ``finally`` — so it cannot be satisfied by the
    ``except Exception: pass`` guard that lives *inside* the timeout handler
    (around ``exc.process.kill()``), only by a real sibling handler on the launch
    ``try`` itself.
    """
    src = Path(cs.__file__).read_text(encoding="utf-8")
    seg = src[src.index('[py, "-c", script]') :]
    launch_try = seg[: seg.index("\n        finally:")]
    after_timeout = launch_try.split("504)", 1)[1]
    assert "except Exception" in after_timeout, (
        "the launch must fail closed on any error, not only on timeout"
    )
    assert 'status="failed"' in after_timeout, (
        "a crashed launch must complete the run as failed, not leave it running"
    )
