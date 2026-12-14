"""Check the console script installed from pyproject.toml."""

import subprocess
from importlib.metadata import version


def test_version() -> None:
    result = subprocess.run(
        ["castlestudio", "--version"], check=True, capture_output=True, text=True
    )
    assert result.stdout.strip() == f"castlestudio {version('castlestudio')}"
    assert not result.stderr


def test_no_arguments_shows_help() -> None:
    result = subprocess.run(
        ["castlestudio"], check=True, capture_output=True, text=True
    )
    assert "--version" in result.stdout
