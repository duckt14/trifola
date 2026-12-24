# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# State changes behind mypy's back (clicks change the sheet, the project):
# its narrowing would call the later assertions unreachable.
# mypy: disable-error-code="unreachable"
"""The interface of stage 3: import, check and look at a session without a terminal.

Runs headless (Qt's offscreen platform). Every test drives the real window;
file dialogs are bypassed by calling the methods they would call.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QTreeWidget, QTreeWidgetItem
from pytestqt.qtbot import QtBot

from trifola.core import settings, structure
from trifola.core.project import Project
from trifola.gui import icons
from trifola.gui.app import create_application, install_translation
from trifola.gui.plots import saturation_zones, signal_arrays
from trifola.gui.sections.data import RECORDING, ROLE, RecordingView
from trifola.gui.theme import DARK, LIGHT, Mode, ThemeManager, resolve, stylesheet
from trifola.gui.widgets import duration, number
from trifola.gui.window import SECTIONS, MainWindow

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)
NAME = FIXTURE.name
WAIT_MS = 60000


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


@pytest.fixture
def session(tmp_path: Path) -> Path:
    copy = tmp_path / "sessions" / NAME
    shutil.copytree(FIXTURE, copy)
    return copy


def first(tree: QTreeWidget) -> QTreeWidgetItem:
    item = tree.topLevelItem(0)
    assert item is not None
    return item


def idle(qtbot: QtBot, main: MainWindow) -> None:
    qtbot.waitUntil(
        lambda: main.tasks.busy == 0 and not main.data.importing, timeout=WAIT_MS
    )
    qtbot.wait(20)


def import_fixture(
    qtbot: QtBot, main: MainWindow, tmp_path: Path, session: Path
) -> None:
    main.project.create_folder(tmp_path / "project")
    assert main.state.project is not None
    main.show_section("data")
    main.data.import_folder(session)
    idle(qtbot, main)


# ------------------------------------------------------------------ window --


def test_the_window_has_seven_sections_and_shortcuts(
    window: MainWindow, qtbot: QtBot
) -> None:
    assert window.navigation.count() == len(SECTIONS) == 7
    for key in SECTIONS:
        window.show_section(key)
        assert window.current_section() == key
    keys = {k for k, _ in window.shortcuts}
    assert len(keys) == len(window.shortcuts)  # no shortcut used twice
    actions = {a for _, a in window.shortcuts}
    assert {
        "Import session",
        "Import CSV files",
        "Confirm sheet",
        "Keyboard shortcuts",
        "Manual",
    } <= actions
    assert dict(window.shortcuts)["F1"] == "Manual"
    qtbot.keyClick(window, Qt.Key.Key_2, Qt.KeyboardModifier.ControlModifier)  # type: ignore[no-untyped-call]
    assert window.current_section() == "data"
    assert window.project.pages.currentWidget() is window.project.welcome


def test_creating_and_reopening_a_project(window: MainWindow, tmp_path: Path) -> None:
    folder = tmp_path / "project"
    window.project.create_folder(folder)
    assert window.state.project is not None
    assert window.windowTitle() == "project — TRIFOLA"
    assert window.project.pages.currentWidget() is window.project.overview
    window.state.close_project()
    assert window.project.pages.currentWidget() is window.project.welcome
    recent = window.project.welcome.recent
    assert recent.count() == 1 and Path(recent.item(0).data(ROLE)) == folder.resolve()
    window.project.open_folder(folder)
    assert window.state.project is not None
    window.state.close_project()
    window.project.open_folder(tmp_path / "nothing")
    assert window.state.project is None
    assert window.project.problem.isVisible()
    window.project.create_folder(folder)  # not empty: refused, said in words
    assert window.state.project is None


# ------------------------------------------------------------------- data --


def test_importing_shows_the_recording_and_its_checks(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    import_fixture(qtbot, window, tmp_path, session)
    data = window.data
    assert data.current == (NAME, 1)
    assert data.pages.currentWidget() is data.recording
    assert "Imported" in data.banner.text.text()
    view: RecordingView = data.recording
    assert view.title.text() == "Node 1" and "Monstera" in view.subtitle.text()
    assert view.checks.topLevelItemCount() == 11
    assert view.segments.topLevelItemCount() >= 1
    assert view.plots.signal_plot is not None
    view.checks.setCurrentItem(first(view.checks))
    assert view.evidence.toPlainText()
    # the tree tells the sheet's state in words, not only by colour
    items = [
        it
        for it in data.tree.findItems(
            "", Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive
        )
        if it.data(0, ROLE) == (RECORDING, NAME, 1)
    ]
    assert items and items[0].text(1) == "To look at"
    # the Project section sees the session, its files in place
    window.show_section("project")
    idle(qtbot, window)
    sessions = window.project.overview.sessions
    assert sessions.topLevelItemCount() == 1
    assert first(sessions).text(1) == "in place"


def test_reviewing_a_sheet_from_the_interface(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    import_fixture(qtbot, window, tmp_path, session)
    review = window.data.review
    assert review.active() and review.sheet is not None
    assert review.sheet.pending
    review.confirm.click()  # refused, inline: fields to look at first
    assert review.banner.isVisible() and not review.sheet.reviewed
    for card in (review.role_card, review.transient_card, review.windows_card):
        if card.accept.isVisible():
            card.accept.click()
    assert review.sheet.pending == []
    review.confirm.click()
    assert review.sheet.reviewed
    project = window.state.project
    assert project is not None
    saved = project.sheet(NAME, 1)
    assert saved is not None and saved.reviewed and saved.version == 1
    # a correction after confirmation opens version 2, with its reason
    review.reason.setText("settling seen on the plot")
    review.transient.setValue(0.05)
    assert review.sheet.version == 2 and not review.sheet.reviewed
    field = review.sheet.current.fields["transient_s"]
    assert (
        field.origin.value == "manual" and field.reason == "settling seen on the plot"
    )
    assert review.transient_card.origin.text() == "manual"
    # Other needs a note before confirming
    review.role.setCurrentIndex(review.role.findData("other"))
    review._role_chosen(review.role.currentIndex())
    review.confirm.click()
    assert "note" in review.banner.text.text()
    review.note.setPlainText("electrode in the pot, not the plant")
    review._note_chosen()
    window._confirm_sheet()  # the Ctrl+Return route
    assert review.sheet.reviewed and review.sheet.version == 2
    assert review.history.count() == 2
    # revert to version 1: a new draft, history kept
    assert review.revert.isEnabled()
    review._revert(1)
    assert review.sheet.version == 3 and review.sheet.current.reverted_from == 1
    assert review.sheet.current.fields["role"].value == "living specimen"


def test_editing_on_the_plot_corrects_the_sheet(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    import_fixture(qtbot, window, tmp_path, session)
    plots = window.data.recording.plots
    review = window.data.review
    assert plots.transient_line is not None
    plots.transient_line.setValue(plots.start_t + 120.0)
    plots._transient_done()
    assert review.sheet is not None
    assert review.sheet.current.fields["transient_s"].value == pytest.approx(120.0)
    assert review.transient.value() == pytest.approx(120.0 / 3600.0, abs=0.01)
    review.add_window_requested.emit()
    windows = review.sheet.current.fields["excluded"].value
    assert len(windows) == 1 and windows[0][2] == "excluded by hand"
    assert len(plots.windows) == 1 and review.windows.count() == 1
    review.windows.setCurrentRow(0)
    review._remove_window()
    assert review.sheet.current.fields["excluded"].value == []
    assert plots.windows == []


def test_a_moved_session_can_be_located(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    import_fixture(qtbot, window, tmp_path, session)
    moved = tmp_path / "moved" / NAME
    moved.parent.mkdir()
    session.rename(moved)
    window.state.sessions.clear()
    window.data.current = None
    window.data.open_recording(NAME, 1)
    idle(qtbot, window)
    banner = window.data.banner
    assert banner.isVisible() and "not where the project expects" in banner.text.text()
    assert banner.action.isVisible()
    project = window.state.project
    assert project is not None
    project.relink_session(NAME, moved)
    window.data.open_recording(NAME, 1)
    idle(qtbot, window)
    assert window.data.pages.currentWidget() is window.data.recording


def test_a_changed_session_offers_to_import_again(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    import_fixture(qtbot, window, tmp_path, session)
    gaps = session / "buchi.csv"
    gaps.write_text(gaps.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    window.state.sessions.clear()
    window.data.open_recording(NAME, 1)
    idle(qtbot, window)
    assert "changed since it was imported" in window.data.banner.text.text()
    window.data.banner.action.click()
    idle(qtbot, window)
    assert "Files changed since the last import" in window.data.banner.text.text()


def test_a_session_of_csv_files_is_shown_and_imported_again(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = tmp_path / "logger"
    for name, start in (("plant", 1_790_000_000), ("soil", 1_790_000_000)):
        rows = [f"{start + i * 0.5},{(i % 7) * 0.3}" for i in range(400)]
        (folder / name).mkdir(parents=True)
        (folder / name / "a.csv").write_text("time,v\n" + "\n".join(rows) + "\n")
    found, _, _ = structure.parse(
        {
            "format": "trifola-input-structure",
            "revision": "1.0",
            "name": "logger",
            "title": "Garden logger",
            "files": {"pattern": "*.csv"},
            "recordings": {"split": "subfolder"},
            "time": {"kind": "unix", "column": "time"},
            "signal": {"columns": ["v"], "unit": "mV"},
        }
    )
    window.project.create_folder(tmp_path / "project")
    project = window.state.project
    assert project is not None
    project.import_session(folder, structure=found)
    window.show_section("data")
    window.data.refresh()
    window.data.open_recording("logger", 2)
    idle(qtbot, window)
    view: RecordingView = window.data.recording
    assert window.data.pages.currentWidget() is view
    assert view.title.text() == "Node 2" and "soil" in view.subtitle.text()
    assert view.checks.topLevelItemCount() == 11
    assert view.plots.signal_plot is not None
    # changed files: imported again with the structure it was imported with
    (folder / "soil" / "a.csv").write_text("time,v\n1790000000,1\n1790000001,2\n")
    window.state.sessions.clear()
    window.data.open_recording("logger", 2)
    idle(qtbot, window)
    assert "changed since it was imported" in window.data.banner.text.text()
    window.data.banner.action.click()
    idle(qtbot, window)
    assert "Files changed since the last import" in window.data.banner.text.text()
    assert project.entry("logger")["importer"] == "csv"


def test_confirming_a_campaign_link(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    import_fixture(qtbot, window, tmp_path, session)
    view = window.data.campaign
    window.data._show_campaign("Monstera")
    assert window.data.pages.currentWidget() is view
    view.members.setCurrentItem(first(view.members))
    assert view.confirm.isEnabled()
    view.confirm.click()
    project = window.state.project
    assert project is not None
    campaign = project.campaigns().get("Monstera")
    assert campaign is not None and campaign.confirmed
    assert first(view.members).text(5) == "confirmed"


# ---------------------------------------------------------------- results --


def test_results_are_listed_rendered_and_compared(
    window: MainWindow, tmp_path: Path
) -> None:
    project = Project.create(tmp_path / "project", "R")
    for run, value in (("run_2026-11-20", "0.1"), ("run_2026-11-21", "0.2")):
        report = project.folder / "results" / run / "summary" / "report.md"
        report.parent.mkdir(parents=True)
        report.write_text(
            f"# Summary\n\nValue **{value}**\n\n![fig](figure.png)\n", encoding="utf-8"
        )
    window.project.open_folder(project.folder)
    results = window.results
    window.show_section("results")
    assert results.pages.currentWidget() is results.views
    assert results.list.count() == 2
    assert "0.2" in results.left.toPlainText()  # newest first
    results.compare.setChecked(True)
    assert results.right.isVisible() and "0.1" in results.right.toPlainText()
    results.filter.setText("11-20")
    hidden = [results.list.item(i).isHidden() for i in range(2)]
    assert hidden == [True, False]


def test_no_results_invites_a_run(window: MainWindow, tmp_path: Path) -> None:
    window.project.create_folder(tmp_path / "empty")
    assert window.results.pages.currentWidget() is window.results.empty
    assert "trifola run" in window.results.empty.text.text()


# --------------------------------------------------------- theme and kit --


def test_the_theme_follows_the_choice_and_is_remembered(window: MainWindow) -> None:
    window.show_section("settings")
    buttons = {b.property("mode"): b for b in window.settings.modes.buttons()}
    buttons["dark"].setChecked(True)
    assert window.themes.theme is DARK
    assert settings.get("theme") == "dark"
    buttons["light"].setChecked(True)
    assert window.themes.theme is LIGHT
    window.tasks.wait()


def test_both_themes_are_complete_and_distinct() -> None:
    assert resolve(Mode.LIGHT) is LIGHT and resolve(Mode.DARK) is DARK
    for theme in (LIGHT, DARK):
        sheet = stylesheet(theme, "Inter")
        assert theme.accent in sheet and theme.window in sheet
        assert len(theme.series) >= 3
    assert LIGHT.window != DARK.window and LIGHT.accent != DARK.accent


def test_every_status_has_a_shape(qtbot: QtBot) -> None:
    create_application()
    for shape in set(icons.STATUS_SHAPE.values()) | {"dot"}:
        image = icons.pixmap(shape, LIGHT).toImage()
        assert not image.isNull() and image.width() > 0


def test_translation_hook_finds_nothing_for_british_english(qtbot: QtBot) -> None:
    from PySide6.QtCore import QLocale

    application = create_application()
    assert isinstance(application, QApplication)
    assert install_translation(application, QLocale("en_GB")) is False


def test_plot_helpers_break_the_line_at_interruptions() -> None:
    from trifola.core.usnea import read_session

    session = read_session(FIXTURE)
    x, y = signal_arrays(session, 1, 1000.0)
    assert len(x) == len(y) >= len(session.recordings[1].samples)
    assert saturation_zones(session, 1) == [] or all(
        a <= b for a, b in saturation_zones(session, 1)
    )


def test_people_read_durations_and_numbers() -> None:
    assert duration(45) == "45 s" and duration(723) == "12 min 03 s"
    assert duration(12000) == "3 h 20 min" and duration(190000) == "2 d 4 h"
    assert duration(None) == "—" and number(float("nan")) == "—"
    assert number(123456.0) == "123\u2009456" and number(0.012345) == "0.0123"


def test_wrapped_texts_get_the_height_they_need(window: MainWindow) -> None:
    words = window.project.welcome.words
    assert words.wordWrap()
    assert words.minimumHeight() >= words.heightForWidth(words.width()) > 0
    assert words.minimumHeight() > words.fontMetrics().height()  # two lines at least
    empty = window.results.no_project.text
    assert empty.minimumHeight() >= empty.heightForWidth(empty.width())


def test_describing_a_campaign_s_organism(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    import_fixture(qtbot, window, tmp_path, session)
    data = window.data
    campaigns = data.tree.topLevelItem(data.tree.topLevelItemCount() - 1)
    assert campaigns is not None
    item = campaigns.child(0)
    assert item is not None and item.text(1).endswith("· to describe")
    data._show_campaign("Monstera")
    view = data.campaign
    assert view.organism_title.text() == "Not described yet"
    assert view.organism_state.text().startswith("Needed to share: what it is")
    dialog = data.describe_organism("Monstera")
    assert dialog is not None
    qtbot.addWidget(dialog)
    assert dialog.state.text().startswith("Still needed to share: what it is")
    dialog.kind.setCurrentIndex(dialog.kind.findData("plant"))
    dialog.unidentified.setChecked(True)
    assert not dialog.description_row.isHidden()
    assert not dialog.name_row.isEnabled()
    dialog.description.setPlainText("a climbing aroid with split leaves")
    dialog.electrode_material.setText("Ag/AgCl discs")
    dialog.electrode_placement.setPlainText("two discs on one leaf")
    assert dialog.state.text() == "Ready to share."
    # a control: no name to give
    dialog.kind.setCurrentIndex(dialog.kind.findData("none"))
    assert not dialog.unidentified.isEnabled() and dialog.description_row.isHidden()
    dialog.kind.setCurrentIndex(dialog.kind.findData("plant"))
    data.save_organism(dialog.result_organism())
    project = window.state.project
    assert project is not None
    saved = project.organisms().get("Monstera")
    assert saved.unidentified and saved.electrode_material == "Ag/AgCl discs"
    assert view.organism_title.text() == "not identified yet (plant)"
    assert view.organism_state.text() == "Ready to share."
    campaigns = data.tree.topLevelItem(data.tree.topLevelItemCount() - 1)
    assert campaigns is not None
    item = campaigns.child(0)
    assert item is not None and item.text(1) == "Proposed"


def test_an_open_package_is_imported_with_what_it_says(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    from trifola.engine import sharing

    source = Project.create(tmp_path / "source")
    source.import_session(session)
    source.describe(
        "Monstera",
        kind="plant",
        scientific_name="Monstera deliciosa",
        electrode_material="Ag/AgCl discs",
        electrode_placement="two discs on one leaf",
    )
    out = tmp_path / "package"
    sharing.write_package(
        source,
        sharing.SharePlan(title="T", authors=(sharing.Author("Ada"),)),
        out,
    )
    window.project.create_folder(tmp_path / "project")
    window.show_section("data")
    window.data.import_folder(out)
    idle(qtbot, window)
    project = window.state.project
    assert project is not None
    assert project.entry(NAME)["importer"] == "package"
    assert project.organisms().get("Monstera").complete
    assert window.data.banner.text.text().startswith(
        "Imported 1 session(s) from an open package"
    )


def test_sharing_step_by_step(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    from trifola.engine import sharing
    from trifola.gui.share import STEPS

    import_fixture(qtbot, window, tmp_path, session)
    data = window.data
    assert data.share_button.isEnabled()
    share = data.share_window()
    assert share is not None
    qtbot.addWidget(share)

    def step() -> str:
        return STEPS[share.step]

    # 1 what: a title is needed
    assert step() == "What to share" and not share.back_button.isEnabled()
    share.title.setText("")
    share.next()
    assert step() == "What to share"
    assert share.strip.full == "Give the package a title."
    share.title.setText("A Monstera's day")
    share.next()
    # 2 organisms: nothing goes on until each is described
    assert step() == "Organisms"
    assert share.organisms.rowCount() == 1
    item = share.organisms.item(0, 1)
    assert item is not None and item.text().startswith("Needed: what it is")
    share.next()
    assert step() == "Organisms" and share.strip.full == "Describe first: Monstera."
    described = share.describe_window("Monstera")
    qtbot.addWidget(described)
    described.kind.setCurrentIndex(described.kind.findData("plant"))
    described.scientific_name.setText("Monstera deliciosa")
    described.electrode_material.setText("Ag/AgCl discs")
    described.electrode_placement.setPlainText("two discs on one leaf")
    share.save_organism(described.result_organism())
    item = share.organisms.item(0, 1)
    assert item is not None
    assert item.text() == "Ready: Monstera deliciosa (plant)"
    share.next()
    # 3 authors and licence
    assert step() == "Authors and licence"
    share.next()
    assert share.strip.full.startswith("Name at least one author")
    author = share.authors.item(0, 0)
    assert author is not None
    author.setText("Ada Lovelace")
    cc0 = next(
        b for b in share.licences.buttons() if b.property("licence") == "cc0-1.0"
    )
    cc0.setChecked(True)
    share.next()
    # 4 place: none by default; each level asks for what it needs
    assert step() == "Place"
    assert share.chosen_place().level == "none"
    assert share.place_preview.text() == "What leaves: nothing about the place."
    near = next(b for b in share.levels.buttons() if b.property("level") == "1km")
    near.setChecked(True)
    share.next()
    assert step() == "Place" and share.strip.full.startswith("Write the latitude")
    share.latitude.setText("45,0378")
    share.longitude.setText("7.5512")
    assert "latitude 45.04, longitude 7.55" in share.place_preview.text()
    share.next()
    # 5 names and notes, read in the background
    assert step() == "Names and notes"
    window.tasks.wait()
    assert share.text_table.rowCount() == len(share.texts) > 0
    keys = [t.key for t in share.texts]
    row = keys.index(f"session/{NAME}")
    renamed = share.text_table.item(row, 1)
    assert renamed is not None
    renamed.setText("kitchen day")
    notes = keys.index("organism/Monstera")
    out = share.text_table.cellWidget(notes, 2)
    assert isinstance(out, QCheckBox)
    out.setChecked(True)
    assert share.chosen_texts() == {
        f"session/{NAME}": "kitchen day",
        "organism/Monstera": "",
    }
    share.next()
    # 6 files
    assert step() == "Files"
    share.parent_folder.setText(str(tmp_path))
    share.package_name.setText("")
    share.go(share.step)  # a name is proposed for the folder chosen
    assert share.package_name.text().startswith("A_Monstera_s_day_20")
    share.next()
    # 7 review
    assert step() == "Review" and share.next_button.text() == "Write the package"
    summary = share.summary.text()
    assert "Ada Lovelace" in summary and "CC0" in summary
    assert "latitude 45.04, longitude 7.55 (to about 1 km)" in summary
    assert "1 changed, 1 left out" in summary
    share.next()
    # 8 written and checked
    assert step() == "Writing"
    window.tasks.wait()
    assert share.report is not None
    target = share.target()
    assert sharing.verify_package(target).ok
    assert target.with_suffix(".zip").is_file()
    assert "Every file checks against its SHA-256." in share.outcome.text()
    assert (target / "signals" / "kitchen_day" / "node_01.csv").is_file()
    recordings = (target / "recordings.csv").read_text("utf-8")
    assert "organism 1" in recordings and "Monstera" not in recordings
    assert share.close_button.text() == "Close" and not share.back_button.isEnabled()
    # the authors and the licence are remembered; the place is not
    assert settings.get("sharing") == {
        "authors": [["Ada Lovelace", ""]],
        "licence": "cc0-1.0",
    }
    again = data.share_window()
    assert again is not None
    qtbot.addWidget(again)
    first = again.authors.item(0, 0)
    assert first is not None and first.text() == "Ada Lovelace"
    assert again.chosen_place().level == "none"
    # a folder that is not empty is refused before anything is written
    again.go(STEPS.index("Files"))
    again.parent_folder.setText(str(tmp_path))
    again.package_name.setText(target.name)
    again.next()
    assert again.strip.full.endswith("exists and is not empty: choose another name.")


def test_a_package_s_zip_is_imported_from_data(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, session: Path
) -> None:
    from trifola.engine import sharing

    source = Project.create(tmp_path / "source")
    source.import_session(session)
    source.describe(
        "Monstera",
        kind="plant",
        scientific_name="Monstera deliciosa",
        electrode_material="Ag/AgCl discs",
        electrode_placement="two discs on one leaf",
    )
    out = tmp_path / "package"
    sharing.write_package(
        source, sharing.SharePlan(title="T", authors=(sharing.Author("Ada"),)), out
    )
    archive = sharing.zip_package(out)
    window.project.create_folder(tmp_path / "project")
    window.show_section("data")
    assert window.data.package_button.isEnabled()
    assert "open package" in window.data.import_button.toolTip()
    window.data.import_folder(archive)
    idle(qtbot, window)
    project = window.state.project
    assert project is not None and project.entry(NAME)["importer"] == "package"
    assert (project.folder / "received" / "package").is_dir()
