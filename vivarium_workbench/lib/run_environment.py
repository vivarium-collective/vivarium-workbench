"""A run's environment settings: variables a model reads when it is imported, such as v2ecoli's DnaA switches.

A compose-api run carries them as its document's top-level ``environment`` mapping (beside ``state``). compose-api's
runner sets them before the model is imported, and only for the name prefixes the environment's registry entry declares
(``run_environment``); any other name, or a mapping in an environment that declares none, fails the run before it
starts, with the allowed prefixes in its error (``compose_api/environments/runner.py``, ``apply_environment``,
compose-api 0.7.116). The API does not list those prefixes, so the workbench checks what the runner checks of every name
and value, and leaves the prefixes to compose-api.

Only compose-api runs take them today (``composite_test_run_views``): a local run would set them in the user's own
process, where nothing restricts which variables a request may set.
"""
from __future__ import annotations

import math
import re
from typing import Any

#: compose-api's runner's own rule for a name (``_ENV_NAME``).
NAME = re.compile(r"[A-Z][A-Z0-9_]*")


def _encodable(text: str) -> bool:
    """Whether the operating system can hold ``text`` as an environment value (a lone surrogate cannot be encoded)."""
    try:
        text.encode()
    except UnicodeEncodeError:
        return False
    return True


class InvalidEnvironment(ValueError):
    """A setting the runner would refuse: the message names it."""


def checked(mapping: Any) -> dict[str, str]:
    """``mapping`` as the runner applies it: names that are upper-case variable names, each value as the string the
    model reads (``true`` is ``"1"``, ``false`` is ``"0"``, a number its decimal form). ``None`` or an empty mapping is
    ``{}``. Raises :class:`InvalidEnvironment` for anything the runner would refuse (a name that is not an upper-case
    variable name, a value that is not a string, a number or a boolean), and for what the model could not read back: a
    non-finite number, or a value an environment cannot hold (a NUL character, a lone surrogate)."""
    if mapping is None:
        return {}
    if not isinstance(mapping, dict):
        raise InvalidEnvironment("`environment` must be a mapping of variable names to values")
    values: dict[str, str] = {}
    for name, value in mapping.items():
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise InvalidEnvironment(f"`environment` name {name!r} is not an upper-case variable name")
        if isinstance(value, bool):
            text = "1" if value else "0"
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise InvalidEnvironment(f"`environment` value of {name} is not a finite number")
            text = str(value)
        elif isinstance(value, (str, int)):
            text = str(value)
        else:
            raise InvalidEnvironment(f"`environment` value of {name} must be a string, number or boolean")
        if "\x00" in text or not _encodable(text):
            raise InvalidEnvironment(f"`environment` value of {name} cannot be set in a process's environment")
        values[name] = text
    return values
