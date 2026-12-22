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

from mycelia.gui import screenshots
from support.regression import ARCHIVE, STRUCTURE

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
    example = tmp_path / "mycelia-example"
    example.mkdir()
    with tarfile.open(ARCHIVE) as archive:
        archive.extractall(example, filter="data")
    out = tmp_path / "pictures"
    # in a process of its own, as the manual's generator runs it
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "mycelia.gui.screenshots",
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
