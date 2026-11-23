"""The command line: real commands work, planned ones say when they arrive."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import mycelia
from mycelia.cli.main import (
    EXIT_CHECKS_FAILED,
    EXIT_NOT_YET,
    EXIT_OK,
    EXIT_REFUSED,
    main,
)
from support.usnea import SessionBuilder

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)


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
    assert "1.2" in out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_OK
    assert "usage: mycelia" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("command", "stage"),
    [(["run", "p"], 2), (["node", "check"], 2)],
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


def test_import_without_a_project_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["import", str(FIXTURE)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Node 1 · Monstera · 12912 samples · 1 continuous segment" in out
    assert "Initial transient" in out and "Plausibility" in out
    assert "1 informational notice hidden" in out
    assert list(tmp_path.iterdir()) == []


def test_import_lists_information_on_request(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["import", str(FIXTURE), "--all-notices"]) == EXIT_OK
    assert "time.before-start" in capsys.readouterr().out


def test_import_into_a_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "Monstera"
    assert main(["import", str(FIXTURE), "--project", str(project)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "review sheet proposed (version 1, unreviewed)" in out
    assert "proposed for new campaign 'Monstera', to confirm" in out
    sessions = json.loads((project / "sessions.json").read_text())
    assert sessions["sessions"][0]["name"] == FIXTURE.name
    assert main(["import", str(FIXTURE), "--project", str(project)]) == EXIT_OK
    assert "review sheet kept" in capsys.readouterr().out


def test_import_refuses_what_is_not_a_session(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["import", str(tmp_path)]) == EXIT_REFUSED
    assert "not a USNEA session" in capsys.readouterr().err


def test_import_signals_failed_checks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.nodes[1].split_at = 200
    path = builder.build()
    (path / "nodo_01" / "campioni_2026-11-24.csv").unlink()
    assert main(["import", str(path)]) == EXIT_CHECKS_FAILED
    assert "FAIL  Completeness" in capsys.readouterr().out
