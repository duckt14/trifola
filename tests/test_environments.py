# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Finding and choosing the Python environments that run nodes."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import trifola_sdk
from trifola.engine import environments


def fake_python(path: Path, target: str = sys.executable) -> Path:
    """A launcher that behaves as ``target`` but is a different file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\nexec "{target}" "$@"\n')
    path.chmod(0o755)
    return path


def no_python(path: Path) -> Path:
    """A launcher of a Python without the kit (isolated mode, no site)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S "$@"\n')
    path.chmod(0o755)
    return path


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("PYENV_ROOT", str(home / ".pyenv"))
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.delenv("CONDA_EXE", raising=False)
    monkeypatch.delenv("MAMBA_EXE", raising=False)
    monkeypatch.delenv("TRIFOLA_SETTINGS", raising=False)
    return home


def test_environments_are_found_where_they_live(
    isolated: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conda_env = tmp_path / "conda" / "envs" / "biodata"
    fake_python(conda_env / "bin" / "python")
    (isolated / ".conda").mkdir()
    (isolated / ".conda" / "environments.txt").write_text(f"{conda_env}\n\n")
    mamba_env = tmp_path / "mamba" / "envs" / "lab"
    fake_python(mamba_env / "bin" / "python")
    mamba = tmp_path / "bin" / "micromamba"
    mamba.parent.mkdir(parents=True)
    mamba.write_text(f"#!/bin/sh\necho '{json.dumps({'envs': [str(mamba_env)]})}'\n")
    mamba.chmod(0o755)
    monkeypatch.setenv("MAMBA_EXE", str(mamba))
    fake_python(isolated / ".pyenv" / "versions" / "3.12.7" / "bin" / "python")
    project = tmp_path / "project"
    fake_python(project / ".venv" / "bin" / "python")
    (project / ".venv" / "pyvenv.cfg").write_text("home = /usr\n")
    found = environments.candidates(project, home=isolated)
    kinds = {(e.kind, e.name) for e in found}
    assert {
        ("own", "TRIFOLA"),
        ("conda", "biodata"),
        ("micromamba", "lab"),
        ("pyenv", "3.12.7"),
        ("venv", ".venv"),
    } <= kinds
    probed = {e.name: e for e in environments.discover(project)}
    assert probed["biodata"].usable and probed["biodata"].version


def test_an_environment_without_the_kit_says_how_to_install_it(tmp_path: Path) -> None:
    python = no_python(tmp_path / "bare" / "python")
    env = environments.probe(str(python))
    assert env.version and env.sdk is None and not env.usable
    command = environments.sdk_install_command(str(python))
    assert command[:4] == [str(python), "-m", "pip", "install"]


def test_an_unusable_interpreter(tmp_path: Path) -> None:
    assert environments.probe(str(tmp_path / "absent")).problem
    broken = tmp_path / "broken"
    broken.write_text("#!/bin/sh\necho nonsense\n")
    broken.chmod(0o755)
    assert environments.probe(str(broken)).problem == "unexpected answer"
    failing = tmp_path / "failing"
    failing.write_text("#!/bin/sh\necho oops >&2\nexit 1\n")
    failing.chmod(0o755)
    assert environments.probe(str(failing)).problem == "oops"


def test_the_three_levels() -> None:
    assert environments.choose("node", "project", "default") == "node"
    assert environments.choose(None, "project", "default") == "project"
    assert environments.choose(None, None, "default") == "default"
    assert environments.choose(None, None, None) == sys.executable


def test_the_general_default_is_stored_in_the_settings(isolated: Path) -> None:
    assert environments.default_environment() is None
    path = environments.set_default_environment("/opt/python")
    assert path.is_relative_to(isolated)
    assert environments.default_environment() == "/opt/python"
    environments.set_default_environment(None)
    assert environments.default_environment() is None
    path.write_text("[1]")
    assert environments.default_environment() is None


def test_kit_compatibility() -> None:
    major, minor = trifola_sdk.__version__.split(".")[:2]
    assert environments.compatible_sdk(f"{major}.{minor}.99")
    assert not environments.compatible_sdk(f"{int(major) + 1}.0.0")
