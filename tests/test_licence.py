# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""MYCELIA's licence: the texts are there, every source file says it, and
the program shows its notice.

The repository follows the REUSE specification: files that can carry a
comment carry two SPDX lines at the top; the others are covered by
``REUSE.toml``. This test keeps the first half true for every new file.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mycelia import __version__, licence
from mycelia.cli.main import main

ROOT = Path(__file__).resolve().parents[1]
# REUSE-IgnoreStart
HEADER = (
    "# SPDX-FileCopyrightText: 2026 Enrico Turletti",
    "# SPDX-License-Identifier: GPL-3.0-or-later",
)
# REUSE-IgnoreEnd
SKIPPED = {"__pycache__", ".venv", ".mypy_cache", ".ruff_cache", ".pytest_cache"}


def _sources() -> list[Path]:
    found = []
    for folder in ("src", "sdk", "tests", "scripts", ".github"):
        for path in (ROOT / folder).rglob("*"):
            if SKIPPED.intersection(path.parts) or not path.is_file():
                continue
            if path.suffix in (".py", ".sh", ".yml") or path.name == "pyproject.toml":
                found.append(path)
    return [*found, ROOT / "pyproject.toml"]


def test_the_licence_texts_are_there() -> None:
    gpl = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in gpl
    assert "Version 3, 29 June 2007" in gpl
    assert (ROOT / "sdk" / "LICENSE").read_text(encoding="utf-8") == gpl
    for name in ("GPL-3.0-or-later", "CC-BY-4.0", "OFL-1.1"):
        assert (ROOT / "LICENSES" / f"{name}.txt").is_file()
    assert (ROOT / "REUSE.toml").is_file()


def test_every_source_file_says_its_licence() -> None:
    sources = _sources()
    assert len(sources) > 300
    missing = []
    for path in sources:
        lines = path.read_text(encoding="utf-8").splitlines()
        if lines and lines[0].startswith("#!"):
            lines = lines[1:]
        if tuple(lines[:2]) != HEADER:
            missing.append(str(path.relative_to(ROOT)))
    assert missing == []


@pytest.mark.parametrize("pyproject", ["pyproject.toml", "sdk/pyproject.toml"])
def test_the_packages_declare_it(pyproject: str) -> None:
    text = (ROOT / pyproject).read_text(encoding="utf-8")
    assert re.search(r'^license = "GPL-3\.0-or-later', text, re.MULTILINE)
    assert "license-files" in text


def test_the_citation_names_this_version() -> None:
    text = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert f"version: {__version__}\n" in text
    assert "license: GPL-3.0-or-later" in text


def test_the_command_line_shows_the_notice(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    shown = capsys.readouterr().out
    assert shown.splitlines()[0] == f"MYCELIA {__version__}"
    assert len(shown.splitlines()) == 6
    assert "GPL-3.0-or-later" in shown
    assert "NO WARRANTY" in shown
    assert main(["info"]) == 0
    assert "GPL-3.0-or-later" in capsys.readouterr().out


def test_the_full_text_is_found() -> None:
    found = licence.licence_file()
    assert found is not None
    assert "GNU GENERAL PUBLIC LICENSE" in found.read_text(encoding="utf-8")
