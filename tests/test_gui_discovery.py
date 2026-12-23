# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The windows of discovery packages: making one, and doing one again.

Runs headless; the windows are filled and their work done without showing
them modally.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox
from pytestqt.qtbot import QtBot

from test_discovery import made, plan_of
from test_reproduction import receipt_for
from trifola.cli import catalogue as catalogue_cli
from trifola.cli.commands import registry_for
from trifola.core import catalogue as catalogues
from trifola.engine import discovery, reproduction
from trifola.engine.discovery import DiscoveryError
from trifola.engine.reports import export_reports
from trifola.gui.app import create_application
from trifola.gui.discovery import STEPS, DiscoveryWindow, OpenDiscoveryWindow
from trifola.gui.theme import Mode, ThemeManager
from trifola.gui.window import MainWindow

__all__ = ["made"]  # the fixture, shared with the discovery's tests


@pytest.fixture
def window(qtbot: QtBot) -> Iterator[MainWindow]:
    application = create_application()
    themes = ThemeManager(application, Mode.LIGHT)
    themes.apply()
    main = MainWindow(themes)
    qtbot.addWidget(main)
    main.show()
    yield main
    main.tasks.wait()


def to_step(dialog: DiscoveryWindow, name: str) -> None:
    while STEPS[dialog.step] != name:
        assert dialog.missing() == "", dialog.missing()
        dialog.next()


def test_a_discovery_is_made_step_by_step(
    window: MainWindow, made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, _ = made
    dialog = DiscoveryWindow(project, result, window.tasks, window)
    assert dialog.missing() == "Give the discovery a title."
    dialog.title.setText("Rhythms of a fungus")
    dialog.next()
    assert STEPS[dialog.step] == "Claims"
    drafted = len(dialog.drafted)
    assert dialog.claims.rowCount() == drafted > 0
    for row in range(drafted):
        dialog.claims.item(row, 0).setCheckState(Qt.CheckState.Unchecked)  # type: ignore[union-attr]
    assert dialog.missing() == "Keep at least one claim, or add a description."
    dialog.claims.item(0, 0).setCheckState(Qt.CheckState.Checked)  # type: ignore[union-attr]
    holder = dialog.claims.cellWidget(0, 1)
    assert holder is not None
    kind = holder.findChild(QComboBox)
    assert isinstance(kind, QComboBox)
    kind.setCurrentIndex(kind.findData("descriptive"))
    dialog.claims.item(0, 2).setText("In my own words")  # type: ignore[union-attr]
    dialog.add_description("The activity rises at night.")
    chosen = dialog.chosen_claims()
    assert [(c.kind, c.words) for c in chosen] == [
        ("descriptive", "In my own words"),
        ("descriptive", "The activity rises at night."),
    ]
    assert chosen[0].node and chosen[0].test
    dialog.next()
    dialog.authors.item(0, 0).setText("Ada")  # type: ignore[union-attr]
    to_step(dialog, "The data")
    assert dialog.chosen_embed() == "auto"
    assert dialog.chosen_texts() == {}
    dialog.notes.buttons()[1].setChecked(True)
    left = dialog.chosen_texts()
    assert left and all(text == "" for text in left.values())
    assert not any(key.startswith("session/") for key in left)
    dialog.notes.buttons()[0].setChecked(True)
    to_step(dialog, "Version")
    assert not dialog.another.isEnabled() or dialog.earlier.count() > 0
    to_step(dialog, "Folder")
    assert dialog.folder_name.text() == "Rhythms_of_a_fungus"
    dialog.parent_folder.setText(str(tmp_path))
    to_step(dialog, "Review")
    assert "Rhythms of a fungus" in dialog.summary.text()
    assert dialog.missing() == ""
    report, zipped = dialog.write(dialog.plan(), dialog.target(), True)
    dialog._written((report, zipped))
    assert "Written: version 1, 2 claim(s)" in dialog.outcome.text()
    assert zipped is not None and zipped.is_file()
    assert discovery.verify_discovery(report.folder).ok
    document = discovery.read(report.folder)
    assert [c["words"] for c in document["claims"]] == [
        "In my own words",
        "The activity rises at night.",
    ]

    again = DiscoveryWindow(project, result, window.tasks, window)
    assert again.another.isEnabled() and again.earlier.count() >= 1
    again.title.setText("Rhythms, said more plainly")
    again.another.setChecked(True)
    again.earlier.setCurrentIndex(again.earlier.findData(report.id))
    again.pages.setCurrentIndex(STEPS.index("Version"))
    assert again.missing() == "Say what changed since the version before."
    again.changes.setText("the claims said more plainly")
    assert again.plan().version_of == report.id


def test_a_discovery_is_checked_and_done_again(
    window: MainWindow, made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, _ = made
    written = discovery.write_discovery(
        project, result, plan_of(result, project), tmp_path / "found"
    )
    opened: list[Path] = []
    dialog = OpenDiscoveryWindow(
        written.folder, window.tasks, window.themes.theme, opened.append, registry_for
    )
    assert not dialog.data_row.isVisibleTo(dialog)
    assert not dialog.form.isRowVisible(dialog.data_row)
    assert dialog.check() and dialog.again_button.isEnabled()
    assert "As it was written" in dialog.page.toPlainText()
    assert dialog.into.text().endswith("found_again")
    done = reproduction.rerun(
        written.folder, Path(dialog.into.text()), installed=registry_for, workers=2
    )
    dialog.show_done(done)
    text = dialog.page.toPlainText()
    assert "Identical" in text and "Done again" in text
    assert not dialog.again_button.isEnabled()
    assert dialog.project_button.isVisibleTo(dialog)
    assert not dialog.record_button.isVisibleTo(dialog)
    dialog._open_project()
    assert opened == [done.project.folder]


def test_data_apart_are_asked_for(
    window: MainWindow, made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, _ = made
    written = discovery.write_discovery(
        project, result, plan_of(result, project, embed="never"), tmp_path / "found"
    )
    dialog = OpenDiscoveryWindow(
        written.folder, window.tasks, window.themes.theme, lambda _f: None
    )
    assert dialog.data_row.isVisibleTo(dialog)
    assert dialog.data.text() == str(tmp_path / "found_data")
    assert dialog.check()
    moved = tmp_path / "moved"
    (tmp_path / "found_data").rename(moved)
    dialog.data.setText("")
    assert not dialog.check() and not dialog.again_button.isEnabled()
    assert "Give the folder of its data package" in dialog.strip.full
    dialog.data.setText(str(moved))
    assert dialog.check() and dialog.again_button.isEnabled()


def test_the_results_make_a_discovery_from_a_report(
    window: MainWindow, made: tuple[Any, ...]
) -> None:
    project, result, _ = made
    export_reports(result, project.folder)
    window.state.open_project(project.folder)
    section = window.results
    section.refresh()
    assert section.list.count() >= 1
    section.list.setCurrentRow(0)
    assert section.discovery_button.isEnabled()
    entry = section.current_entry()
    assert entry is not None and entry.record is not None
    again = section.run_of(entry)
    assert again.ok
    assert section.discovery_window(again).drafted
    changed = type(entry)(
        entry.path, {**entry.record, "fingerprint": "blake2b:other"}, entry.run_time
    )
    with pytest.raises(DiscoveryError, match="changed since this report"):
        section.run_of(changed)
    assert section.open_discovery(project.folder) is None
    assert "not a discovery" in section.banner.text.text()


def test_a_receipt_is_recorded_from_the_catalogue(
    window: MainWindow, tmp_path: Path
) -> None:
    own = catalogues.mine()
    entry = catalogue_cli.example_entries()[0]
    own.add(entry)
    path = receipt_for(tmp_path / "r.json", entry.id, own.id, True)
    shown = window.motif_catalogue
    assert shown.record_receipt(path) == 1
    assert shown.strip.kind == "good"
    shown.refresh()
    shown.show_entry(entry.id)
    page = shown.entry_detail.page.toPlainText()
    assert "Reproductions" in page and "reproduced by 1 person" in page
    assert shown.record_receipt(path) == 0
    assert "already recorded" in shown.strip.full
    document = json.loads(path.read_text())
    assert document["seal"]
