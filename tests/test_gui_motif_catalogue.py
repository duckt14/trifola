# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Motif catalogue section: deciding proposals, keeping catalogues.

Runs headless; dialogs are filled and applied without being shown.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtWidgets import QComboBox
from pytestqt.qtbot import QtBot

from mycelia.cli import catalogue as cli
from mycelia.core import catalogue as catalogues
from mycelia.core import settings
from mycelia.engine import catalogue_package, catalogue_proposals
from mycelia.engine.sharing import Author
from mycelia.gui.app import create_application
from mycelia.gui.motif_catalogue import prototype_chart
from mycelia.gui.patch.inspector import ParamField
from mycelia.gui.sections.motif_catalogue import MotifCatalogueSection
from mycelia.gui.theme import Mode, ThemeManager
from mycelia.gui.window import SECTIONS, MainWindow, section_titles
from mycelia.library.motifs import catalogue_match as match
from mycelia.library.motifs import catalogue_propose as propose
from mycelia_sdk.declaration import Param
from test_catalogue_nodes import PROPOSE, context, matching, recording, run_of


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


def opened(main: MainWindow, tmp_path: Path) -> Path:
    main.project.create_folder(tmp_path / "project")
    assert main.state.project is not None
    return main.state.project.folder


def propose_into(folder: Path, tmp_path: Path, described: bool = True) -> None:
    ctx = context(tmp_path)
    inputs, _ = propose.example(ctx)
    if not described:
        inputs["recordings"] = [recording({})]
    out = propose.run(inputs, PROPOSE, ctx)
    catalogue_proposals.collect(run_of(dict(out)), folder)


def section(main: MainWindow) -> MotifCatalogueSection:
    main.show_section("catalogue")
    main.motif_catalogue.refresh()
    return main.motif_catalogue


def test_the_section_sits_after_results_and_is_not_the_library(
    window: MainWindow,
) -> None:
    assert SECTIONS.index("catalogue") == SECTIONS.index("results") + 1
    assert section_titles()["catalogue"] == "Motif catalogue"
    assert section_titles()["library"] == "Library"
    shown = section(window)
    assert window.current_section() == "catalogue"
    assert shown.decide_stack.currentIndex() == 0  # no project open
    assert shown.entry_stack.currentWidget() is shown.empty  # no catalogue yet
    assert not shown.share_button.isEnabled()


def test_a_proposal_is_accepted_with_a_name(window: MainWindow, tmp_path: Path) -> None:
    folder = opened(window, tmp_path)
    propose_into(folder, tmp_path)
    shown = section(window)
    assert shown.decide_stack.currentIndex() == 1
    assert shown.proposals.topLevelItemCount() == 3
    assert shown.tabs.tabText(0) == "To decide (3)"
    assert shown.accept_button.isEnabled() and not shown.record_button.isVisible()
    assert "A family found beyond chance" in shown.proposal_detail.page.toPlainText()
    assert shown.proposal_detail.chart.isVisible()

    dialog = shown.accept_dialog()
    assert dialog is not None
    dialog.name.setText("")
    assert dialog.missing() == "Give the entry a name."
    dialog.name.setText("Slow rise, quick fall")
    dialog.author.setText("Ada <https://orcid.org/0000>")
    assert dialog.missing() == ""
    shown.apply_accept(dialog)
    assert shown.strip.kind == "good"
    own = catalogues.mine()
    [entry] = own.entries()
    assert entry.name == "Slow rise, quick fall"
    assert own.owner.identifier == "https://orcid.org/0000"
    assert shown.proposals.topLevelItemCount() == 2
    assert shown.tabs.tabText(0) == "To decide (2)"

    shown.show_entry(entry.id)
    assert shown.tabs.currentIndex() == 1
    page = shown.entry_detail.page.toPlainText()
    assert "Slow rise, quick fall" in page and "found once, not yet seen again" in page
    assert shown.entry_detail.chart.isVisible()
    assert shown.edit_button.isEnabled() and shown.retire_button.isEnabled()
    assert shown.default_author() == "Ada <https://orcid.org/0000>"


def test_a_proposal_is_declined_with_a_reason(
    window: MainWindow, tmp_path: Path
) -> None:
    folder = opened(window, tmp_path)
    propose_into(folder, tmp_path)
    shown = section(window)
    dialog = shown.decline_dialog()
    assert dialog is not None and dialog.missing() == "Say why."
    shown.apply_decline("too few occurrences")
    assert shown.proposals.topLevelItemCount() == 2
    shown.decided.setChecked(True)
    assert shown.proposals.topLevelItemCount() == 3
    states = {
        shown.proposals.topLevelItem(i).text(2)  # type: ignore[union-attr]
        for i in range(3)
    }
    assert states == {"declined", "to decide"}
    declined = [p for p in catalogue_proposals.load(folder) if p.state == "declined"]
    assert declined[0].reason == "too few occurrences"


def test_an_organism_not_described_is_described_first(
    window: MainWindow, tmp_path: Path
) -> None:
    folder = opened(window, tmp_path)
    propose_into(folder, tmp_path, described=False)
    shown = section(window)
    assert not shown.accept_button.isEnabled()
    assert shown.describe_button.isVisible()
    assert "It cannot be accepted yet" in shown.proposal_detail.page.toPlainText()
    assert shown.proposals.topLevelItem(0).text(2) == "cannot be accepted yet"  # type: ignore[union-attr]
    shown.describe_button.click()
    assert window.current_section() == "data"


def test_a_sighting_is_recorded(window: MainWindow, tmp_path: Path) -> None:
    folder = opened(window, tmp_path)
    inputs, params, ctx = matching(tmp_path, True)
    out = match.run(inputs, params, ctx)
    catalogue_proposals.collect(
        run_of({"sightings": out["sightings"]}, "match"), folder
    )
    shown = section(window)
    assert shown.record_button.isVisible() and not shown.accept_button.isVisible()
    assert "Seen before" in shown.proposal_detail.page.toPlainText()
    dialog = shown.record_dialog()
    assert dialog is not None and dialog.missing() == "Say who saw it."
    dialog.author.setText("Bo")
    shown.apply_record(dialog)
    assert [s.provenance.author for s in catalogues.mine().sightings("e1")] == ["Bo"]
    assert shown.proposals.topLevelItemCount() == 0


def accepted(window: MainWindow, tmp_path: Path) -> MotifCatalogueSection:
    folder = opened(window, tmp_path)
    propose_into(folder, tmp_path)
    first = catalogue_proposals.load(folder)[0]
    catalogue_proposals.accept(folder, first.id, "Slow rise", "Ada")
    shown = section(window)
    shown.show_entry(first.id)
    return shown


def test_an_entry_is_edited_into_a_new_version(
    window: MainWindow, tmp_path: Path
) -> None:
    shown = accepted(window, tmp_path)
    dialog = shown.edit_dialog()
    assert dialog is not None
    assert dialog.missing() == "Nothing has changed."
    dialog.notes.setPlainText("seen at dawn")
    assert dialog.missing() == "Say why it changes."
    dialog.reason.setText("a note from the diary")
    assert dialog.changes() == {"notes": "seen at dawn"}
    shown.apply_edit(dialog.changes(), dialog.reason.text())
    chosen = shown.current_entry()
    assert chosen is not None and chosen[1].version == 2
    page = shown.entry_detail.page.toPlainText()
    assert "a note from the diary" in page and "seen at dawn" in page


def test_an_entry_is_retired_and_stays(window: MainWindow, tmp_path: Path) -> None:
    shown = accepted(window, tmp_path)
    assert shown.retire_dialog() is not None
    shown.apply_retire("only an example")
    assert shown.strip.kind == "info"
    texts = [
        shown.tree.topLevelItem(0).child(i).text(0)  # type: ignore[union-attr]
        for i in range(shown.tree.topLevelItem(0).childCount())  # type: ignore[union-attr]
    ]
    assert texts == ["no entries"]
    shown.retired.setChecked(True)
    item = shown.tree.topLevelItem(0).child(0)  # type: ignore[union-attr]
    assert item is not None and "(retired)" in item.text(0)
    shown.tree.setCurrentItem(item)
    assert "Retired: only an example" in shown.entry_detail.page.toPlainText()
    assert not shown.retire_button.isEnabled()


def test_a_catalogue_is_shared_and_another_received(
    window: MainWindow, tmp_path: Path
) -> None:
    shown = accepted(window, tmp_path)
    dialog = shown.share_dialog()
    assert dialog is not None
    assert dialog.author_list() == (Author("Ada"),)
    assert dialog.missing() == "Choose the folder to write it in."
    written = shown.apply_share(tmp_path / "shared", (Author("Ada"),), "cc0-1.0", True)
    assert written is not None and written.suffix == ".zip"
    assert settings.get("sharing")["licence"] == "cc0-1.0"
    assert shown.receive(written) is None
    assert "your own catalogue" in shown.strip.full

    theirs = cli.write_example(tmp_path / "theirs")
    report = catalogue_package.write_catalogue(
        theirs, tmp_path / "theirs-package", (Author("Bo"),)
    )
    got = shown.receive(report.folder)
    assert got is not None and got.read_only
    assert shown.tabs.currentIndex() == 1
    tops = [
        shown.tree.topLevelItem(i).text(0)  # type: ignore[union-attr]
        for i in range(shown.tree.topLevelItemCount())
    ]
    assert tops[0] == "My catalogue · yours"
    assert tops[1].startswith("Example catalogue (made up) · received from Bo")
    shown.show_entry("11111111000000000000000000000001")
    assert not shown.edit_button.isEnabled() and not shown.retire_button.isEnabled()
    assert shown.edit_dialog() is None
    page = shown.entry_detail.page.toPlainText()
    assert "seen in 2 organisms of Schizophyllum commune" in page
    top = shown.tree.topLevelItem(1)
    assert top is not None
    shown.tree.setCurrentItem(top)
    assert "Received: read-only" in shown.entry_detail.page.toPlainText()


def test_a_prototype_is_drawn_with_its_band() -> None:
    chart = prototype_chart("x", "shape", "shape", [0.0, 1.0, 0.0], [0.1] * 3, 7200)
    [panel] = chart.panels
    assert [s.kind for s in panel.series] == ["area", "line"]
    assert panel.x_label == "hours from the motif's start"
    assert panel.series[1].x[-1] == pytest.approx(2.0)
    rhythm = prototype_chart("y", "rhythm", "shape", [1.0, 2.5], (), 60)
    assert [s.kind for s in rhythm.panels[0].series] == ["line"]
    assert rhythm.panels[0].x_label == "interval"


def test_the_node_offers_the_catalogues_by_name(
    window: MainWindow, tmp_path: Path
) -> None:
    theirs = cli.write_example(tmp_path / "theirs")
    report = catalogue_package.write_catalogue(
        theirs, tmp_path / "package", (Author("Bo"),)
    )
    catalogues.receive(report.folder)
    param = Param("catalogues", "catalogue", default="all", label="Catalogues")
    field = ParamField(param, "all", True)
    combo = field.findChild(QComboBox)
    assert combo is not None
    data = [combo.itemData(i) for i in range(combo.count())]
    assert data == ["all", "mine", "Example catalogue (made up)"]
    assert combo.currentData() == "all"


def test_proposals_from_a_newer_mycelia_are_said_not_hidden(
    window: MainWindow, tmp_path: Path
) -> None:
    folder = opened(window, tmp_path)
    propose_into(folder, tmp_path)
    path = folder / "catalogue" / "proposals.json"
    document: dict[str, Any] = json.loads(path.read_text())
    path.write_text(json.dumps({**document, "revision": "2.0"}))
    shown = section(window)
    assert shown.strip.kind == "problem" and "update MYCELIA" in shown.strip.full
