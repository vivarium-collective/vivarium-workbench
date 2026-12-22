"""``vivarium-workbench --version`` is the first thing a bug report needs."""
import pytest

from vivarium_workbench import __version__
from vivarium_workbench.cli import _build_parser


def test_version_flag_prints_the_installed_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        _build_parser(commands=()).parse_args(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"vivarium-workbench {__version__}"
