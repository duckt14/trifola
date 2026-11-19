"""The command line: real commands work, planned ones say when they arrive."""

from __future__ import annotations

import subprocess
import sys

import pytest

import mycelia
from mycelia.cli.main import EXIT_NOT_YET, EXIT_OK, main


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == f"MYCELIA {mycelia.__version__}"


def test_info_lists_versions_and_formats(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["info"]) == EXIT_OK
    out = capsys.readouterr().out
    assert mycelia.__version__ in out
    assert "usnea-sessione" in out
    assert "1.0" in out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_OK
    assert "usage: mycelia" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("command", "stage"),
    [(["import", "x"], 1), (["run", "p"], 2), (["node", "check"], 2)],
)
def test_planned_commands_say_when(
    command: list[str], stage: int, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(command) == EXIT_NOT_YET
    assert f"stage {stage}" in capsys.readouterr().err


def test_module_entry_point() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "mycelia", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == f"MYCELIA {mycelia.__version__}"
