# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pictures of the real window, for the manual.

``python -m trifola.gui.screenshots OUT --example FOLDER [--structure NAME]
[--session NAME]`` opens the window without a screen, in a scratch project
and with scratch settings, goes through the first session of the manual with
its recording (import, look, choose a template, run, read the report), and
saves what each step looks like as a PNG in ``OUT``. The manual's generator
runs it when the window is installed; the pictures are made again whenever
the recording or TRIFOLA's version change, so they always show the window
as it is.

Nothing of the person's own (settings, recent projects, catalogues,
structures) is read or touched: every place TRIFOLA keeps things is pointed
to the scratch folder before the window starts.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

SHOTS = (
    "project",
    "import",
    "data",
    "gallery",
    "patch",
    "results",
    "library",
    "settings",
)
"""The pictures made, by file name (``<name>.png``)."""

SIZE = (1440, 900)
"""The window's size, as on a laptop's screen."""


def _wait(until: Callable[[], bool], seconds: float) -> bool:
    """Let the window work until ``until`` holds, for at most ``seconds``."""
    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if until():
            return True
        time.sleep(0.02)
    return until()


def _settle(seconds: float = 0.4) -> None:
    _wait(lambda: False, seconds)


def _save(widget: object, path: Path) -> None:
    _settle()
    pixmap = widget.grab()  # type: ignore[attr-defined]
    if not pixmap.save(str(path), "PNG"):
        raise SystemExit(f"cannot write {path.name}")


def shoot(
    out: Path, example: Path, structure: str | None, session: str, dark: bool = False
) -> list[Path]:
    """Go through the first session and picture every step, in one theme."""
    from PySide6.QtWidgets import QApplication

    from trifola.core import structure as structures
    from trifola.gui.app import create_application
    from trifola.gui.structure_dialog import StructureDialog
    from trifola.gui.theme import Mode, ThemeManager
    from trifola.gui.window import MainWindow

    out.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="trifola-shots-") as scratch_name:
        scratch = Path(scratch_name)
        application = create_application()
        application.setApplicationDisplayName("TRIFOLA")
        themes = ThemeManager(application, Mode.DARK if dark else Mode.LIGHT)
        themes.apply()
        window = MainWindow(themes)
        window.resize(*SIZE)
        window.show()
        _settle()

        project = window.state.create_project(scratch / "First steps", "First steps")

        found = structures.find(structure) if structure else None
        if found is not None:
            # as Import CSV files… opens it: the saved structure is found by itself
            dialog = StructureDialog(
                window.tasks, themes.theme, project.folder, example, parent=window
            )
            dialog.resize(1280, 860)
            dialog.show()
            _wait(lambda: False, 6.0)  # the preview reads the first files
            # the folder as a reader would have it, not the scratch folder
            dialog.folder_label.setText(f"~/Downloads/{example.name}")
            _save(dialog, out / "import.png")
            made.append(out / "import.png")
            dialog.close()

        project.import_session(example, structure=found, name=session)
        window.state.open_project(project.folder)
        window.data.refresh()
        window.show_section("data")
        entry = next(e for e in project.sessions() if e["name"] == session)
        nodes = sorted(int(n) for n in entry.get("recordings", {}))

        def role(node: int) -> str:
            sheet = project.sheet(session, node)
            return "" if sheet is None else str(sheet.current.fields["role"].value)

        living = [n for n in nodes if role(n) == "living specimen"]
        window.data.select(session, (living or nodes)[0])
        _settle(1.0)
        _save(window, out / "data.png")
        made.append(out / "data.png")

        window.show_section("patch")
        gallery = window.patch.gallery()
        if gallery is None:
            raise SystemExit("the template gallery did not open")
        gallery.resize(1100, 760)
        gallery.show()
        _settle()
        _save(gallery, out / "gallery.png")
        made.append(out / "gallery.png")
        card = next(c for c in gallery.cards if c.template.name == "first_look")
        card.use.click()
        patch = gallery.patch()
        chosen = gallery.chosen
        gallery.close()
        if patch is None or chosen is None:
            raise SystemExit("First look could not be filled in")
        window.patch.open_bundled(chosen.path, patch, ask=False)
        _settle()
        if not window.patch.run():
            raise SystemExit("the patch did not start")
        if not _wait(lambda: not window.patch.runs.busy, 900):
            raise SystemExit("the patch did not finish in 15 minutes")
        window.patch.view.fit()
        _settle(1.0)
        _save(window, out / "patch.png")
        made.append(out / "patch.png")

        window.show_section("results")
        window.results.refresh()
        if window.results.list.count():
            window.results.list.setCurrentRow(0)
        _settle(1.5)
        _save(window, out / "results.png")
        made.append(out / "results.png")

        window.show_section("project")
        window.project.refresh()
        # the folder as a reader would have it, not the scratch folder
        window.project.overview.folder.setText("~/Documents/First steps")
        _save(window, out / "project.png")
        made.append(out / "project.png")

        window.show_section("library")
        window.library.select("trifola.events.short_pulses")
        _settle(1.0)
        _save(window, out / "library.png")
        made.append(out / "library.png")

        window.show_section("settings")
        _save(window, out / "settings.png")
        made.append(out / "settings.png")

        window.patch.shutdown()
        window.tasks.wait()
        window.close()
        QApplication.processEvents()
    return made


def main(argv: list[str]) -> int:
    """Entry point of ``python -m trifola.gui.screenshots``."""
    parser = argparse.ArgumentParser(
        prog="python -m trifola.gui.screenshots",
        description="Picture the window through the manual's first session.",
    )
    parser.add_argument("out", type=Path, help="the folder the pictures go into")
    parser.add_argument("--example", type=Path, required=True, help="the recording")
    parser.add_argument("--structure", default=None, help="its input structure")
    parser.add_argument("--session", default=None, help="the session's name")
    parser.add_argument(
        "--theme",
        choices=("light", "dark"),
        default="light",
        help="the theme of the window (the manual uses the light one)",
    )
    arguments = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="trifola-shots-home-") as home:
        # nothing of the person's own is read or touched
        os.environ["TRIFOLA_SETTINGS"] = str(Path(home) / "settings.json")
        os.environ["XDG_CONFIG_HOME"] = str(Path(home) / "config")
        os.environ["XDG_DATA_HOME"] = str(Path(home) / "data")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        made = shoot(
            arguments.out.resolve(),
            arguments.example.resolve(),
            arguments.structure,
            arguments.session or arguments.example.name,
            dark=arguments.theme == "dark",
        )
    print(f"{len(made)} picture(s) of the window")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
