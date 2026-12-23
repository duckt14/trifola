# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The command line: real commands work, planned ones say when they arrive."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import trifola
from support.usnea import SessionBuilder
from trifola.cli.main import EXIT_CHECKS_FAILED, EXIT_OK, EXIT_REFUSED, main

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    shown = capsys.readouterr().out.strip().splitlines()
    assert shown[0] == f"TRIFOLA {trifola.__version__}"
    assert any("GPL-3.0-or-later" in line for line in shown)


def test_info_lists_versions_and_formats(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["info"]) == EXIT_OK
    out = capsys.readouterr().out
    assert trifola.__version__ in out
    assert "usnea-sessione" in out
    assert "1.2" in out


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_OK
    assert "usage: trifola" in capsys.readouterr().out


def test_module_entry_point() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "trifola", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines()[0] == f"TRIFOLA {trifola.__version__}"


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


# -------------------------------------------------------------------- run --

NODES = Path(__file__).parent / "support" / "nodes"


def project_with_nodes(tmp_path: Path) -> tuple[Path, Path]:
    project = tmp_path / "project"
    project.mkdir()
    shutil.copytree(NODES, project / "nodes")
    patch = {
        "format": "trifola-patch",
        "revision": "1.0",
        "name": "sum",
        "nodes": [
            {
                "key": "a",
                "node": "tests.basic.constant",
                "version": "1.0.0",
                "params": {"value": 2},
            },
            {"key": "t", "node": "tests.basic.triple", "version": "1.0.0"},
        ],
        "links": [{"from": ["a", "value"], "to": ["t", "value"]}],
    }
    path = tmp_path / "sum.json"
    path.write_text(json.dumps(patch))
    return project, path


def test_run_a_patch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project, patch = project_with_nodes(tmp_path)
    assert (
        main(["run", str(patch), "--project", str(project), "--workers", "1"])
        == EXIT_OK
    )
    out = capsys.readouterr().out
    assert "Created a TRIFOLA project" in out and "Done      t" in out
    assert (project / "project.json").is_file() and (project / "nodes").is_dir()
    assert main(["run", str(patch), "--project", str(project), "--quiet"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Cached" in out and "Done      t" not in out
    assert (
        main(
            [
                "run",
                str(patch),
                "--project",
                str(project),
                "--set",
                "a.value=5",
                "--quiet",
            ]
        )
        == EXIT_OK
    )
    assert "t                        Done" in capsys.readouterr().out
    logs = list((project / "logs").glob("run_*_sum*.json"))
    assert len(logs) == 3


def test_run_reports_failures_and_refusals(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project, patch = project_with_nodes(tmp_path)
    document = json.loads(patch.read_text())
    document["nodes"][0] = {"key": "a", "node": "tests.basic.fail", "version": "1.0.0"}
    failing = tmp_path / "failing.json"
    failing.write_text(json.dumps(document))
    assert main(["run", str(failing), "--project", str(project)]) == 1
    out = capsys.readouterr().out
    assert "fault in  a: The node stopped because of a fault" in out
    assert "why: What it said: this node always fails" in out and "Blocked" in out
    assert main(["run", "no-such-patch", "--project", str(project)]) == EXIT_REFUSED
    assert "bundled: cleaning, environment, first_look" in capsys.readouterr().err
    assert main(
        ["run", str(patch), "--project", str(project), "--set", "nonsense"]
    ) == (EXIT_REFUSED)
    assert (
        main(["run", str(patch), "--project", str(project), "--set", "a.value=high"])
        == EXIT_REFUSED
    )
    assert "must be a number" in capsys.readouterr().err


def test_node_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["node", "check", str(NODES / "constant.py")]) == EXIT_OK
    out = capsys.readouterr().out
    assert "tests.basic.constant" in out and "Example   ran" in out and "passed" in out
    bad = tmp_path / "bad.py"
    bad.write_text("NODE = {'id': 'x'}\n")
    assert main(["node", "check", str(bad)]) == 1
    assert "error     'name' is required" in capsys.readouterr().out
    launcher = tmp_path / "python"
    launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    launcher.chmod(0o755)
    assert (
        main(["node", "check", str(NODES / "constant.py"), "--python", str(launcher)])
        == EXIT_OK
    )
    bare = tmp_path / "bare"
    bare.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S "$@"\n')
    bare.chmod(0o755)
    assert (
        main(["node", "check", str(NODES / "constant.py"), "--python", str(bare)])
        == EXIT_REFUSED
    )


def test_env_commands(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    assert main(["env", "list"]) == EXIT_OK
    assert "TRIFOLA" in capsys.readouterr().out
    assert main(["env", "check", sys.executable]) == EXIT_OK
    assert "It can run nodes." in capsys.readouterr().out
    bare = tmp_path / "bare"
    bare.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S "$@"\n')
    bare.chmod(0o755)
    assert main(["env", "check", str(bare)]) == 1
    assert "pip install" in capsys.readouterr().out
    assert main(["env", "check", str(tmp_path / "absent")]) == 1
    assert main(["env", "default", sys.executable]) == EXIT_OK
    assert main(["env", "list"]) == EXIT_OK
    assert "(default)" in capsys.readouterr().out
    assert main(["env", "default", str(bare)]) == 1
    assert main(["env", "default", "--clear"]) == EXIT_OK
    assert main(["env", "default"]) == EXIT_REFUSED
