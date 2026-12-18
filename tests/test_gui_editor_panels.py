# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# Clicks change the state behind mypy's back.
# mypy: disable-error-code="unreachable"
"""Polish R2: the editor's links and grid, and panels that close and expand.

Runs headless, in the real window. The preferences are the person's, kept in
the general settings (a private file for each test, see conftest.py).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QPainterPath
from pytestqt.qtbot import QtBot

from mycelia.core import settings
from mycelia.gui.app import create_application
from mycelia.gui.panels import RAIL, glyph
from mycelia.gui.patch.prefs import (
    EditorPrefs,
    LinkShape,
    angled_points,
    link_path,
)
from mycelia.gui.theme import Mode, ThemeManager
from mycelia.gui.window import MainWindow
from support import full_analysis


def make_window(qtbot: QtBot) -> MainWindow:
    application = create_application()
    themes = ThemeManager(application, Mode.LIGHT)
    themes.apply()
    main_window = MainWindow(themes)
    qtbot.addWidget(main_window)
    main_window.resize(1400, 900)
    main_window.show()
    return main_window


@pytest.fixture
def window(qtbot: QtBot) -> Iterator[MainWindow]:
    main_window = make_window(qtbot)
    yield main_window
    main_window.tasks.wait()


def open_full_analysis(window: MainWindow, tmp_path: Path) -> None:
    window.project.create_folder(tmp_path / "project")
    assert window.patch.open_bundled(full_analysis.PATH)
    assert window.patch.scene.link_items


# ------------------------------------------------------------ preferences --


def test_preferences_read_anything_and_place_by_the_grid() -> None:
    assert EditorPrefs.from_json(None) == EditorPrefs()
    assert EditorPrefs.from_json({"link_shape": "zigzag", "magnetic": "yes"}) == (
        EditorPrefs()
    )
    prefs = EditorPrefs.from_json(
        {"link_shape": "angled", "magnetic": False, "grid_visible": False}
    )
    assert prefs == EditorPrefs(LinkShape.ANGLED, False, False)
    assert EditorPrefs.from_json(prefs.to_json()) == prefs
    magnetic = EditorPrefs()
    assert magnetic.place(13.3) == 16.0 and magnetic.place(13.3, invert=True) == 13.0
    assert prefs.place(13.6) == 14.0 and prefs.place(13.6, invert=True) == 16.0


def corners(path: QPainterPath) -> list[tuple[float, float]]:
    return [
        (path.elementAt(i).x, path.elementAt(i).y) for i in range(path.elementCount())
    ]


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ((0, 0), (300, 120)),  # forwards
        ((0, 0), (300, 0)),  # forwards, level
        ((300, 0), (0, 200)),  # backwards, far below
        ((300, 0), (0, 10)),  # backwards, almost level
        ((0, 0), (20, 50)),  # forwards but too close to turn halfway
    ],
)
def test_angled_links_turn_at_right_angles(
    start: tuple[float, float], end: tuple[float, float]
) -> None:
    points = angled_points(QPointF(*start), QPointF(*end))
    assert (points[0].x(), points[0].y()) == start
    assert (points[-1].x(), points[-1].y()) == end
    for a, b in pairwise(points):
        assert a.x() == b.x() or a.y() == b.y()  # never a slanted stretch
    # it leaves the output to the right and enters the input from the left
    if len(points) > 2:
        assert points[1].x() > points[0].x()
        assert points[-2].x() < points[-1].x()
    # a corner where nothing turns is not kept
    for a, b, c in zip(points, points[1:], points[2:], strict=False):
        assert not (a.x() == b.x() == c.x() or a.y() == b.y() == c.y())


def test_the_three_shapes_of_a_link() -> None:
    start, end = QPointF(0, 0), QPointF(200, 100)
    straight = link_path(start, end, LinkShape.STRAIGHT)
    assert corners(straight) == [(0, 0), (200, 100)]
    curved = link_path(start, end, LinkShape.CURVED)
    assert curved.elementCount() == 4  # one cubic curve
    angled = link_path(start, end, LinkShape.ANGLED)
    assert angled.elementCount() > 4
    assert angled.pointAtPercent(0.5).x() == pytest.approx(100, abs=1)


# ------------------------------------------------- the editor follows them --


def test_settings_change_the_canvas_at_once(window: MainWindow, tmp_path: Path) -> None:
    patch, page = window.patch, window.settings
    open_full_analysis(window, tmp_path)
    link = patch.scene.link_items[0]
    assert link.path().elementCount() == 4  # curved, the default
    angled = next(
        b for b in page.shapes.buttons() if b.property("shape") == LinkShape.ANGLED
    )
    angled.click()
    assert patch.scene.prefs.link_shape is LinkShape.ANGLED
    assert link.path().elementCount() != 4
    page.grid_visible.click()
    assert not patch.scene.prefs.grid_visible
    page.magnetic.click()
    assert not patch.scene.prefs.magnetic
    stored = settings.get("editor")
    assert stored == {
        "link_shape": "angled",
        "magnetic": False,
        "grid_visible": False,
    }
    # changed elsewhere, the controls follow
    window.editor.update(link_shape=LinkShape.STRAIGHT, magnetic=True)
    checked = page.shapes.checkedButton()
    assert checked is not None and checked.property("shape") == "straight"
    assert page.magnetic.isChecked()
    assert page.sample.prefs.link_shape is LinkShape.STRAIGHT


def test_nodes_land_on_the_grid_or_where_let_go(
    window: MainWindow, tmp_path: Path
) -> None:
    patch = window.patch
    open_full_analysis(window, tmp_path)
    scene = patch.scene
    key = patch.document.patch.nodes[0].key
    item = scene.node_items[key]
    item.setPos(101.3, 57.6)
    scene.nodes_dropped(item)
    node = patch.document.patch.node(key)
    assert node is not None and node.position == (104.0, 56.0)
    window.editor.update(magnetic=False)
    item = scene.node_items[key]
    item.setPos(101.3, 57.6)
    scene.nodes_dropped(item)
    node = patch.document.patch.node(key)
    assert node is not None and node.position == (101.0, 58.0)
    # a node added from the search lands by the same rule
    declaration = patch.node_index.lookup(patch.document.patch.nodes[0])
    assert declaration is not None
    added = patch.add_node(declaration, QPointF(333.3, 222.2))
    assert added is not None
    placed = patch.document.patch.node(added)
    assert placed is not None and placed.position == (333.0, 202.0)


def test_a_dragged_node_snaps_while_it_moves(
    window: MainWindow, tmp_path: Path
) -> None:
    patch = window.patch
    open_full_analysis(window, tmp_path)
    scene = patch.scene
    item = next(iter(scene.node_items.values()))
    scene.hand_moving = True
    item.setPos(50.2, 31.9)
    assert (item.pos().x(), item.pos().y()) == (48.0, 32.0)
    scene.hand_moving = False
    item.setPos(50.2, 31.9)  # drawn from the patch: never moved by the grid
    assert (item.pos().x(), item.pos().y()) == (50.2, 31.9)


# ----------------------------------------------------------------- panels --


def test_a_panel_closes_to_its_rail_and_opens_at_its_size(
    window: MainWindow, tmp_path: Path
) -> None:
    window.project.create_folder(tmp_path / "project")  # the editor needs one
    window.show_section("patch")
    group = window.patch.panels
    inspector = group.panels["inspector"]
    splitter = inspector.splitter()
    assert splitter is not None
    before = splitter.sizes()
    assert inspector.edge() == "right"
    inspector.controls.fold_button.click()
    assert inspector.closed and inspector.rail.isVisible()
    assert not inspector.body.isVisible()
    assert splitter.sizes()[1] <= RAIL
    assert settings.get("panels")["patch"]["closed"] == ["inspector"]
    inspector.rail.mouseReleaseEvent(_left_click())
    assert not inspector.closed and inspector.body.isVisible()
    assert splitter.sizes() == before
    assert settings.get("panels")["patch"]["closed"] == []


def test_expanding_gives_the_whole_section(window: MainWindow, qtbot: QtBot) -> None:
    window.show_section("data")
    window.data.pages.setCurrentWidget(window.data.recording)
    group = window.data.panels
    signals = group.panels["signals"]
    signals.controls.expand_button.click()
    assert group.expanded is signals
    # the header says so, and offers the way back in words
    assert signals.header.property("expanded") is True
    assert "full view" in signals.header.title.text()
    controls, back = signals.controls, signals.header.back_button
    assert not back.isHidden() and controls.isHidden()
    for key in ("sessions", "details", "review"):
        assert group.panels[key].isHidden()
    assert not signals.isHidden()
    window.activateWindow()
    back.setFocus()
    qtbot.keyClick(back, Qt.Key.Key_Escape)  # type: ignore[no-untyped-call]
    assert group.expanded is None
    assert signals.header.property("expanded") is False
    assert back.isHidden() and not controls.isHidden()
    for panel in group.panels.values():
        assert not panel.isHidden()
    # the header's double-click does the same; the button with words goes back
    qtbot.mouseDClick(signals.header, Qt.MouseButton.LeftButton)
    assert group.expanded is signals
    back.click()
    assert group.expanded is None
    # a panel with its own title row gets the same header while expanded
    review = group.panels["review"]
    assert review.header.isHidden()
    review.controls.expand_button.click()
    assert not review.header.isHidden() and review.controls.isHidden()
    assert "full view" in review.header.title.text()
    review.header.back_button.click()
    assert review.header.isHidden() and not review.controls.isHidden()


def test_an_area_keeps_its_last_open_panel(window: MainWindow) -> None:
    group = window.data.panels
    signals, details = group.panels["signals"], group.panels["details"]
    details.close_panel()
    assert details.closed
    assert not signals.can_close()
    assert not signals.controls.fold_button.isEnabled()
    signals.close_panel()
    assert not signals.closed


def test_the_layout_is_remembered(qtbot: QtBot) -> None:
    first = make_window(qtbot)
    first.results.panels.close(first.results.panels.panels["reports"])
    first.data.panels.close(first.data.panels.panels["review"])
    first.tasks.wait()
    first.close()
    saved = json.loads(settings.settings_path().read_text())["panels"]
    assert saved["results"]["closed"] == ["reports"]
    second = make_window(qtbot)
    assert second.results.panels.panels["reports"].closed
    assert second.data.panels.panels["review"].closed
    assert not second.data.panels.panels["sessions"].closed
    second.show_section("data")
    second.show_all_panels()
    assert not second.data.panels.panels["review"].closed
    assert second.results.panels.panels["reports"].closed  # another section
    second.tasks.wait()


# what each panel may do, and the edge it folds to (None: it does not fold)
ALLOWED = {
    "patch": {"preview": ("bottom", True), "inspector": ("right", True)},
    "data": {
        "sessions": ("left", False),
        "signals": ("top", True),
        "details": ("bottom", True),
        "review": ("right", True),
    },
    "results": {"reports": ("left", False)},
}


def test_each_panel_offers_what_suits_it(window: MainWindow, tmp_path: Path) -> None:
    window.project.create_folder(tmp_path / "project")
    for section, panels in ALLOWED.items():
        window.show_section(section)
        [group] = window.panel_groups()
        assert set(group.panels) == set(panels)
        for key, (edge, expandable) in panels.items():
            panel = group.panels[key]
            assert panel.edge() == edge
            assert panel.expandable is expandable
            assert panel.controls.expand_button.isHidden() is not expandable
            assert not panel.controls.fold_button.isHidden()
            if not expandable:  # neither the button nor a gesture expands it
                group.expand(panel)
                assert group.expanded is None
    # the Library keeps its list and its page side by side, always
    window.show_section("library")
    assert window.panel_groups() == []


def test_the_fold_arrow_points_to_the_edge_and_the_rail_back() -> None:
    from mycelia.gui.panels import EDGE_ARROW, OPPOSITE

    assert EDGE_ARROW == {
        "left": "left",
        "right": "right",
        "top": "up",
        "bottom": "down",
    }
    assert {OPPOSITE[a] for a in EDGE_ARROW.values()} == {"left", "right", "up", "down"}
    assert not glyph("right", "#000000").isNull()


def _left_click() -> QMouseEvent:
    return QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(4, 4),
        QPointF(4, 4),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )


# ------------------------------------------------------------ type colours --


def test_types_of_different_families_never_share_a_colour() -> None:
    from mycelia.gui.patch.pins import FAMILIES, FAMILY_HUES, style
    from mycelia.gui.theme import DARK, LIGHT

    for theme in (LIGHT, DARK):
        # the outputs of Level changes, one of each family
        seen = {
            style(t, theme).colour
            for t in ("Events", "Table", "Verdict", "ReportSection")
        }
        assert len(seen) == 4
        for shape, names in FAMILIES.items():
            colours = [style(n, theme).colour for n in names]
            assert len(set(colours)) == len(colours)  # tones tell siblings apart
            assert colours[0] == FAMILY_HUES[shape][1 if theme.dark else 0].lower()
            for n in names:
                assert style(n, theme).shape == shape
        own = style("MyOwnType", theme)
        assert own.shape == "ring" and own == style("MyOwnType", theme)
        assert theme.accent not in {
            style(n, theme).colour for ns in FAMILIES.values() for n in ns
        }
