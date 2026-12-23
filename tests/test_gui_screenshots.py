# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The pictures of the window the manual shows, made through its first session."""

from __future__ import annotations

import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from support.regression import ARCHIVE, STRUCTURE
from trifola.gui import screenshots

MANUAL = Path(__file__).resolve().parents[1] / "manual"


def test_every_picture_a_page_shows_is_made() -> None:
    shown = {
        name
        for page in MANUAL.rglob("*.qmd")
        for name in re.findall(r"images/window/([\w-]+)\.png", page.read_text("utf-8"))
    }
    assert shown, "the manual shows no picture of the window"
    assert shown <= set(screenshots.SHOTS), sorted(shown - set(screenshots.SHOTS))


def test_the_window_is_pictured_through_the_first_session(tmp_path: Path) -> None:
    example = tmp_path / "trifola-example"
    example.mkdir()
    with tarfile.open(ARCHIVE) as archive:
        archive.extractall(example, filter="data")
    out = tmp_path / "pictures"
    # in a process of its own, as the manual's generator runs it
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "trifola.gui.screenshots",
            str(out),
            "--example",
            str(example),
            "--structure",
            STRUCTURE,
        ],
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    for name in screenshots.SHOTS:
        picture = out / f"{name}.png"
        assert picture.is_file(), name
        assert picture.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert picture.stat().st_size > 20_000, f"{name} looks empty"


def test_the_window_can_be_pictured_in_the_dark_theme(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[bool] = []

    def pretend(
        out: Path,
        example: Path,
        structure: str | None,
        session: str,
        dark: bool = False,
    ) -> list[Path]:
        asked.append(dark)
        return []

    monkeypatch.setattr(screenshots, "shoot", pretend)
    # main points these at a scratch folder: put them back afterwards
    for name in ("TRIFOLA_SETTINGS", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name))
    assert (
        screenshots.main([str(tmp_path), "--example", str(tmp_path), "--theme", "dark"])
        == 0
    )
    assert screenshots.main([str(tmp_path), "--example", str(tmp_path)]) == 0
    assert asked == [True, False]
