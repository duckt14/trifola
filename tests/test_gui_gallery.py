# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The template gallery and frames that explain a step, in the real window.

The gallery shows a card for every template, grouped by theme; choosing one
asks for the session and the role of each channel it compares, warns when
the session has no recording of a role, and opens the patch filled in. The
October session gives the roles of a real import.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from pytestqt.qtbot import QtBot

from support import templates
from support.regression import ARCHIVE, SESSION, october_project
from support.station import days_with_environment
from trifola.cli.commands import bundled_patches
from trifola.core.project import Project
from trifola.engine import editing
from trifola.engine.patch import Patch
from trifola.gui.app import create_application
from trifola.gui.patch import gallery
from trifola.gui.patch.gallery import SessionRoles, TemplateGallery
from trifola.gui.patch.scene import FrameItem
from trifola.gui.sections.patch import FrameDialog
from trifola.gui.theme import Mode, ThemeManager
from trifola.gui.window import MainWindow

OCTOBER = SessionRoles(
    SESSION, {"living specimen": 1, "shorted input": 1, "inert substrate": 1}
)
ALONE = SessionRoles("alone", {"living specimen": 2}, environment=True)


@pytest.fixture
def window(qtbot: QtBot) -> Iterator[MainWindow]:
    application = create_application()
    themes = ThemeManager(application, Mode.LIGHT)
    themes.apply()
    main = MainWindow(themes)
    qtbot.addWidget(main)
    main.show()
    yield main
    main.patch.shutdown()
    main.tasks.wait()


def test_the_gallery_lists_the_templates_by_theme() -> None:
    found = gallery.templates(bundled_patches())
    assert [t.name for t in found] == [t.__name__ for t in templates.TEMPLATES]
    first = found[0]
    assert first.title == "First look" and first.theme == "The recording"
    assert gallery.needs_text(first) == "a session"
    assert gallery.needs_text(found[2]) == "a session and a control channel"
    assert first.steps == len(editing.frames(Patch.load(first.path)))
    assert gallery.size_text(first).endswith(f"{first.nodes} nodes")
    # a bundled patch without a card is not a template
    assert gallery.templates({"plain": Path(__file__)}) == []


def test_choosing_a_template_and_a_session(qtbot: QtBot) -> None:
    found = gallery.templates(bundled_patches())
    dialog = TemplateGallery(found, [ALONE, OCTOBER])
    qtbot.addWidget(dialog)
    headings = [c.template.theme for c in dialog.cards]
    assert headings == (
        ["The recording"] * 3
        + ["Events"] * 4
        + ["Surroundings"] * 2
        + ["Rhythms"] * 2
        + ["States"] * 2
        + ["Motifs"] * 2
        + ["Long campaigns"]
    )
    pulses = next(c for c in dialog.cards if c.template.name == "pulses")
    pulses.use.click()
    assert dialog.pages.currentIndex() == 1
    assert set(dialog.role_boxes) == {"specimen", "control"}
    assert dialog.roles() == {
        "specimen": "living specimen",
        "control": "inert substrate",
    }
    # the first session has no control: a warning, but the patch can open
    assert dialog.current_session() == ALONE
    assert not dialog.warning.isHidden()
    assert "lacks: control (inert substrate)." in dialog.warning.text.text()
    assert dialog.open_button.isEnabled()
    dialog.session.setCurrentIndex(1)
    assert dialog.warning.isHidden()
    assert "1\u00a0inert substrate" in dialog.present.text()
    assert dialog.present.text().endswith("No environmental readings.")
    control = dialog.role_boxes["control"]
    control.setCurrentIndex(control.findData("shorted input"))
    patch = dialog.patch()
    assert patch is not None
    assert patch.node("load").params["session"] == SESSION  # type: ignore[union-attr]
    assert patch.node("pick_control").params["role"] == "shorted input"  # type: ignore[union-attr]
    assert patch.node("pick_specimen").params["role"] == "living specimen"  # type: ignore[union-attr]
    # back to the cards, then a template without a control: one role only
    dialog.back()
    assert dialog.pages.currentIndex() == 0
    dialog.cards[0].use.click()
    assert set(dialog.role_boxes) == {"specimen"}
    assert dialog.form.rowCount() == 2
    # origin: two controls
    card = next(c for c in dialog.cards if c.template.name == "origin")
    card.use.click()
    assert dialog.roles() == {
        "specimen": "living specimen",
        "instrument": "shorted input",
        "substrate": "inert substrate",
    }
    assert dialog.warning.isHidden()  # October has all three
    # propagation: at least two specimens; environment: readings
    card = next(c for c in dialog.cards if c.template.name == "propagation")
    card.use.click()
    assert "specimen (living specimen: 2 needed, 1 found)" in dialog.warning.text.text()
    dialog.session.setCurrentIndex(0)
    assert dialog.warning.isHidden()
    card = next(c for c in dialog.cards if c.template.name == "environment")
    card.use.click()
    assert dialog.warning.isHidden()
    dialog.session.setCurrentIndex(1)
    assert "environmental readings" in dialog.warning.text.text()
    patch = dialog.patch()
    assert patch is not None
    assert patch.node("environment").params["session"] == SESSION  # type: ignore[union-attr]


def test_a_campaign_template_asks_for_a_campaign(qtbot: QtBot) -> None:
    found = gallery.templates(bundled_patches())
    joined = SessionRoles(
        "Monstera, Ficus", {"living specimen": 2}, True, ("week_1", "week_2")
    )
    dialog = TemplateGallery(found, [ALONE, OCTOBER], campaigns=[joined])
    qtbot.addWidget(dialog)
    campaign = next(c for c in dialog.cards if c.template.name == "long_campaign")
    assert "a campaign of several sessions" in gallery.needs_text(campaign.template)
    assert not gallery.needs_text(campaign.template).startswith("a session")
    campaign.use.click()
    assert dialog.form.labelForField(dialog.session).text() == "Campaign"  # type: ignore[attr-defined]
    assert dialog.session.itemText(0) == "Monstera, Ficus (2 sessions)"
    assert dialog.present.text().startswith("In its sessions: 2\u00a0living specimen.")
    assert dialog.warning.isHidden()
    patch = dialog.patch()
    assert patch is not None
    loads = {n.key: n.params["session"] for n in patch.nodes if "session" in n.params}
    assert loads == {
        "load": "week_1",
        "environment": "week_1",
        "load_2": "week_2",
        "environment_2": "week_2",
    }
    into_join = sorted(k.source for k in patch.links if k.target == "join")
    assert into_join == ["environment", "environment_2", "load", "load_2"]
    # the copies sit inside the first frame, grown to hold them
    first = editing.frames(patch)[0]
    copy = patch.node("load_2")
    assert copy is not None
    assert first.rect[1] + first.rect[3] > copy.position[1] + 100
    # back to a session template: sessions again
    dialog.back()
    dialog.cards[0].use.click()
    assert dialog.form.labelForField(dialog.session).text() == "Session"  # type: ignore[attr-defined]
    assert dialog.session.count() == 2


def test_campaigns_through_the_same_sessions_are_offered_once(tmp_path: Path) -> None:
    project = Project.create(tmp_path / "project", "Campaign")
    for name, first in (("05_week", 0), ("06_week", 1)):
        week = days_with_environment(tmp_path / name, days=1, rate=0.2, first=first)
        project.import_session(week, when=datetime(2026, 11, 30, 12, tzinfo=UTC))
    [campaign] = gallery.campaign_roles(project, gallery.session_roles(project))
    assert campaign.sessions == ("05_week", "06_week")
    assert campaign.name == "node 1, node 2, node 3, node 4"
    assert gallery.short_names(campaign.name) == "node 1, node 2 and 2 more"
    assert gallery.short_names("a, b, c") == "a, b, c"
    assert campaign.environment and campaign.counts == {"living specimen": 4}


def test_a_project_without_sessions_cannot_open_a_template(qtbot: QtBot) -> None:
    dialog = TemplateGallery(gallery.templates(bundled_patches()), [])
    qtbot.addWidget(dialog)
    dialog.cards[0].use.click()
    assert not dialog.open_button.isEnabled()
    assert "no session" in dialog.present.text()
    assert dialog.patch() is None


@pytest.mark.skipif(not ARCHIVE.is_file(), reason="the October recordings are not here")
def test_the_roles_of_a_real_session(tmp_path: Path) -> None:
    project = october_project(tmp_path)
    assert gallery.session_roles(project) == [
        SessionRoles(
            SESSION, {"living specimen": 1, "shorted input": 1, "inert substrate": 1}
        )
    ]


def test_a_session_with_environment_is_seen(tmp_path: Path) -> None:
    week = days_with_environment(tmp_path / "data" / "03_week", days=1, rate=0.2)
    project = Project.create(tmp_path / "project", "Days")
    project.import_session(week, when=datetime(2026, 11, 30, 12, tzinfo=UTC))
    [found] = gallery.session_roles(project)
    assert found.environment and found.counts == {"living specimen": 4}
    assert gallery.has_environment({"files": {"ambiente.csv": "x"}})
    assert not gallery.has_environment({"files": {"nodo_01/campioni.csv": "x"}})


def test_the_gallery_opens_the_patch_in_the_project(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "project"
    window.project.create_folder(folder)
    window.show_section("patch")
    section = window.patch
    dialog = section.gallery()
    assert dialog is not None and dialog.sessions == []
    chosen = gallery.templates(bundled_patches())[1]
    filled = gallery.filled(chosen, "october", {"specimen": "living specimen"})

    class Chosen:
        def __init__(self, *_args: object) -> None:
            self.chosen = chosen

        def exec(self) -> int:
            return 1

        def patch(self) -> Patch:
            return filled

    monkeypatch.setattr(section, "gallery", lambda: Chosen())
    section.open_gallery()
    saved = folder / "patches" / "cleaning.json"
    assert saved.is_file()
    assert section.document.path == saved
    opened = section.document.patch
    assert opened.node("load").params["session"] == "october"  # type: ignore[union-attr]
    assert len(editing.frames(opened)) == chosen.steps
    assert section.banner.kind == "info"


def test_a_frame_keeps_its_text(window: MainWindow, tmp_path: Path) -> None:
    patch, frame_id = editing.add_frame(Patch("p", ()), "Step", (0, 0, 300, 200))
    patch = editing.change_frame(patch, frame_id, text="Why this step.")
    again = Patch.from_json(patch.to_json())
    assert editing.frames(again)[0].text == "Why this step."
    # an empty text is not written
    plain = editing.change_frame(patch, frame_id, text="")
    assert "text" not in plain.view["frames"][0]
    folder = tmp_path / "project"
    window.project.create_folder(folder)
    window.show_section("patch")
    section = window.patch
    section.document.replace(patch, None)
    items = [i for i in section.scene.items() if isinstance(i, FrameItem)]
    assert len(items) == 1 and items[0].frame.text == "Why this step."
    dialog = FrameDialog("Step", "Why this step.")
    dialog.title.setText(" New title ")
    dialog.text.setPlainText("Another reason.\n")
    assert dialog.values() == ("New title", "Another reason.")
