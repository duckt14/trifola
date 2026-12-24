# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# State changes behind mypy's back (clicks change the form and the project).
# mypy: disable-error-code="unreachable"
"""Stage 4c.2: the guided import of CSV files and the Library's structures.

Runs headless, in the real window. File dialogs are bypassed by calling the
methods they would call.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from support.regression import ARCHIVE, unpack
from trifola.core import structure
from trifola.core.structure import Place
from trifola.gui.app import create_application
from trifola.gui.structure_dialog import StructureDialog
from trifola.gui.structures_page import describe
from trifola.gui.theme import Mode, ThemeManager
from trifola.gui.window import MainWindow

WAIT_MS = 60000

october_data = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    application = create_application()
    themes = ThemeManager(application, Mode.LIGHT)
    themes.apply()
    main = MainWindow(themes)
    qtbot.addWidget(main)
    main.resize(1500, 950)
    main.show()
    main.project.create_folder(tmp_path / "project")
    yield main
    main.tasks.wait()


def settled(qtbot: QtBot, dialog: StructureDialog) -> None:
    """Wait for the preview the last change asked for."""
    qtbot.waitUntil(
        lambda: not dialog.timer.isActive() and not dialog.previewing, timeout=WAIT_MS
    )
    qtbot.wait(20)


def imported(qtbot: QtBot, main: MainWindow) -> None:
    qtbot.waitUntil(lambda: not main.data.importing, timeout=WAIT_MS)
    qtbot.waitUntil(lambda: main.tasks.busy == 0, timeout=WAIT_MS)
    qtbot.wait(20)


def garden(folder: Path) -> Path:
    for name, amplitude in (("plant_a", 2.5), ("control", 0.3)):
        rows = ["Date;CH1 (mV);Temp;RH"]
        for i in range(300):
            value = f"{amplitude * np.sin(i / 20):.4f}".replace(".", ",")
            rows.append(f"2026-11-20 00:{i // 60:02d}:{i % 60:02d};{value};20,5;55,0")
        (folder / name).mkdir(parents=True, exist_ok=True)
        (folder / name / "log_20261120.csv").write_text("\n".join(rows) + "\n")
    return folder


# ----------------------------------------------------------- the import --


@october_data
def test_a_saved_structure_that_fits_is_offered_and_imported(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = unpack(tmp_path / "october")
    window.show_section("data")
    dialog = window.data.start_csv_import(folder)
    assert dialog is not None
    settled(qtbot, dialog)
    assert "October 2026 recorder" in dialog.start_from.currentText()
    assert "can read this folder" in dialog.banner.text.text()
    assert dialog.save_where.currentData() == ""  # already saved
    assert dialog.summary.topLevelItemCount() == 3
    assert dialog.summary.topLevelItem(2).text(1) == "inert substrate"  # type: ignore[union-attr]
    headers = [
        dialog.raw.horizontalHeaderItem(i).text()  # type: ignore[union-attr]
        for i in range(dialog.raw.columnCount())
    ]
    assert headers == ["t\nwall clock", "timestamp_ns\ntime", "channel_0\nsignal"]
    dialog.session_name.setText("october")
    dialog.finish()
    imported(qtbot, window)
    project = window.state.project
    assert project is not None
    entry = project.entry("october")
    assert entry["structure"]["name"] == "october_2026_recorder"
    assert not list((project.folder / "structures").glob("*.json"))
    assert "Imported october: 3 recording(s)" in window.data.banner.text.text()


def test_a_proposal_corrected_by_hand_then_imported_and_saved(
    window: MainWindow,
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TZ", "Europe/Rome")
    folder = garden(tmp_path / "garden")
    dialog = window.data.start_csv_import(folder)
    assert dialog is not None
    settled(qtbot, dialog)
    assert dialog.start_from.currentData() == "proposal"
    assert dialog.save_where.currentData() == Place.PROJECT.value
    reasons = [
        dialog.reasons.topLevelItem(i).text(0)  # type: ignore[union-attr]
        for i in range(dialog.reasons.topLevelItemCount())
    ]
    assert "time" in reasons and "unit" in reasons
    assert dialog.document()["signal"]["unit"] == "mV"
    # the humidity is not wanted; the temperature column is said to be ignored
    dialog.assign("RH", "ignore")
    assert "humidity_pct" not in dialog.document()["environment"]
    # names and roles of the recordings, from the table of parts
    settled(qtbot, dialog)
    assert dialog.parts_table.rowCount() == 2
    dialog.parts_table.item(1, 1).setText("Monstera")  # type: ignore[union-attr]
    dialog._role_chosen("control", "inert substrate")
    settled(qtbot, dialog)
    labels = [
        dialog.summary.topLevelItem(i).text(0)  # type: ignore[union-attr]
        for i in range(dialog.summary.topLevelItemCount())
    ]
    assert labels == ["control", "Monstera"]
    assert dialog.summary.topLevelItem(0).text(1) == "inert substrate"  # type: ignore[union-attr]
    dialog.structure_name.setText("garden_logger")
    dialog.structure_title.setText("Garden logger")
    dialog.finish()
    imported(qtbot, window)
    project = window.state.project
    assert project is not None
    saved = json.loads(
        (project.folder / "structures" / "garden_logger.json").read_text()
    )
    assert saved["recordings"]["names"] == {"plant_a": "Monstera"}
    assert saved["recordings"]["roles"] == {"control": "inert substrate"}
    assert saved["time"]["zone"] == "Europe/Rome"
    session = project.open_session("garden")
    assert [r.point for r in session.recordings.values()] == ["control", "Monstera"]
    assert sorted(session.environment[3].sensors) == ["temperature_c"]
    # the second time, the saved structure is offered for the same files
    again = window.data.start_csv_import(folder)
    assert again is not None
    settled(qtbot, again)
    assert again.start_from.currentText().startswith("Garden logger")
    again.reject()


def test_an_unfinished_structure_cannot_be_imported(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = garden(tmp_path / "garden")
    dialog = window.data.start_csv_import(folder)
    assert dialog is not None
    settled(qtbot, dialog)
    dialog.assign("CH1 (mV)", "ignore")  # no signal left
    settled(qtbot, dialog)
    assert "Not a structure yet" in dialog.preview_title.text()
    assert not dialog.done_button.isEnabled()
    dialog.finish()
    assert dialog.outcome is None and dialog.banner.isVisible()
    dialog.assign("CH1 (mV)", "signal")
    dialog.time_column.setCurrentIndex(dialog.time_column.findData("Temp"))
    dialog.time_kind.setCurrentIndex(dialog.time_kind.findData("unix"))
    settled(qtbot, dialog)  # numbers of 20 are not dates: nothing to read
    dialog.assign("Date", "time")
    dialog.time_kind.setCurrentIndex(dialog.time_kind.findData("datetime"))
    settled(qtbot, dialog)
    assert dialog.summary.topLevelItemCount() == 2
    # a structure of that name is already in the project
    structure.store(dialog.structure()[0], Place.PROJECT, window.state.project.folder)  # type: ignore[arg-type, union-attr]
    dialog.finish()
    assert dialog.outcome is None and "already there" in dialog.banner.text.text()
    dialog.reject()


# ------------------------------------------------------------- library --


def test_the_library_lists_and_manages_structures(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    window.show_section("library")
    library = window.library
    library.tabs.setCurrentWidget(library.structures)
    page = library.structures
    assert page.select("october_2026_recorder", Place.BUNDLED)
    assert (
        not page.delete_button.isEnabled()
        and page.edit_button.text() == "View and copy…"
    )
    assert "timestamp_ns" in page.page.toPlainText()
    copy = page.duplicate(Place.PROJECT)
    assert copy is not None and copy.place is Place.PROJECT
    assert (
        page.current is not None and page.current.structure.name == copy.structure.name
    )
    assert page.delete_button.isEnabled()
    renamed = page.rename_to("my_recorder")
    assert renamed is not None and renamed.path is not None and renamed.path.exists()
    assert (
        page.rename_to("Bad Name") is None and "lower-case" in page.banner.text.text()
    )
    exported = tmp_path / "shared.json"
    structure.export(renamed, exported)
    page.ask_delete()
    assert "keep their own copy" in page.banner.text.text()
    page.banner.action.click()
    assert not renamed.path.exists() and "deleted" in page.banner.text.text()
    added = page.import_file(exported)
    assert added is not None and added.place is Place.PROJECT
    assert page.import_file(exported) is None  # the name is taken now
    assert "already there" in page.banner.text.text()
    mine = page.import_file(exported, Place.USER)
    assert mine is not None and mine.place is Place.USER
    (structure.user_folder() / "broken.json").write_text("{")
    page.refresh()
    texts = [
        page.tree.topLevelItem(i).text(0)  # type: ignore[union-attr]
        for i in range(page.tree.topLevelItemCount())
    ]
    assert texts[-1] == "Cannot be used (1)"
    page_text = describe(added)
    assert "| Files | `data_*.csv`, in subfolders too |" in page_text
    assert "`raw_data_corto`: Shorted input (shorted input)" in page_text


def test_editing_a_structure_saves_it_in_place_or_as_a_copy(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    project = window.state.project
    assert project is not None
    page = window.library.structures
    page.refresh()
    assert page.select("october_2026_recorder", Place.BUNDLED)
    dialog = page.edit_current()
    assert dialog is not None and not dialog.importing
    assert "cannot be changed" in dialog.banner.text.text()
    assert "Choose a folder" in dialog.preview_title.text()
    dialog.instrument_name.setText("Old recorder")
    dialog.finish()  # saved as a copy in the project, the bundled one untouched
    QApplication.processEvents()
    saved = project.folder / "structures" / "october_2026_recorder.json"
    assert json.loads(saved.read_text())["instrument"] == {"name": "Old recorder"}
    assert page.current is not None and page.current.place is Place.PROJECT
    # edited again where it is now, and renamed: the old file goes
    dialog = page.edit_current()
    assert dialog is not None
    dialog.structure_name.setText("old_recorder")
    dialog.finish()
    QApplication.processEvents()
    assert not saved.exists()
    assert (project.folder / "structures" / "old_recorder.json").exists()
    # a new structure from a folder of files
    folder = garden(tmp_path / "garden")
    dialog = page.new_from(folder)
    settled(qtbot, dialog)
    dialog.save_where.setCurrentIndex(dialog.save_where.findData(Place.USER.value))
    dialog.finish()
    QApplication.processEvents()
    assert (structure.user_folder() / "garden.json").exists()


# ------------------------------------------------- correcting an import --


def test_a_session_read_wrong_is_corrected_and_imported_again(
    window: MainWindow,
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TZ", "Europe/Rome")
    folder = garden(tmp_path / "garden")
    first = window.data.start_csv_import(folder)
    assert first is not None
    settled(qtbot, first)
    first.assign("RH", "ignore")  # the humidity forgotten
    settled(qtbot, first)
    assert "humidity_pct" not in first.document()["environment"]
    first.structure_name.setText("garden_logger")
    first.finish()
    imported(qtbot, window)
    project = window.state.project
    assert project is not None
    before = project.entry("garden")
    window.show_section("data")
    window.data.select("garden", 1)
    qtbot.waitUntil(lambda: window.data.recording.correctable, timeout=WAIT_MS)
    hint = window.data.recording.checks.topLevelItem(0)
    assert hint is not None and "Double-click" in hint.toolTip(1)
    # the double click opens the session as it was read, under its own name
    asked: list[str] = []

    def agree(name: str) -> bool:
        asked.append(name)
        return True

    monkeypatch.setattr(window.data, "confirm_reimport", agree)
    window.data.recording.correct_requested.emit()
    dialog = window.data.csv_dialog
    assert dialog is not None and dialog.fixed_name == "garden"
    settled(qtbot, dialog)
    assert dialog.session_name.text() == "garden" and dialog.session_name.isReadOnly()
    assert dialog.done_button.text() == "Import again"
    assert dialog.start_from.currentData() == "start"
    assert dialog.save_where.currentData() == ""
    assert dialog.document()["environment"] == before["structure"]["environment"]
    dialog.assign("RH", "humidity_pct")
    settled(qtbot, dialog)
    assert "humidity_pct" in dialog.document()["environment"]
    dialog.finish()
    imported(qtbot, window)
    assert asked == ["garden"]
    after = project.entry("garden")
    assert after["recordings"] != before["recordings"]  # read differently
    assert after["structure"] != before["structure"]
    assert [e["name"] for e in project.sessions()] == ["garden"]  # in its place


def test_a_session_that_describes_itself_has_nothing_to_correct(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    project = window.state.project
    assert project is not None
    assert window.data.correct_import("nowhere") is None  # no such session
    assert "nowhere" in window.data.banner.text.text()
