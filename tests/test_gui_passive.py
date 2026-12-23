# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# Edits change the canvas behind mypy's back.
# mypy: disable-error-code="unreachable"
"""Polish R3.2 on the canvas: the router pill and the viewer.

Runs headless, in the real window, with the small test nodes copied into the
project (so that a run takes a moment).
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QPointF
from pytestqt.qtbot import QtBot

from trifola.engine import editing, passive
from trifola.engine.patch import Link
from trifola.gui.app import create_application
from trifola.gui.patch.passive_items import RouterItem, ViewerItem
from trifola.gui.theme import Mode, ThemeManager
from trifola.gui.window import MainWindow
from trifola_sdk.declaration import Declaration

NODES = Path(__file__).parent / "support" / "nodes"
WAIT_MS = 60_000


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    application = create_application()
    themes = ThemeManager(application, Mode.LIGHT)
    themes.apply()
    main = MainWindow(themes)
    qtbot.addWidget(main)
    main.resize(1400, 900)
    main.show()
    folder = tmp_path / "project"
    main.project.create_folder(folder)
    shutil.copytree(NODES, folder / "nodes", dirs_exist_ok=True)
    main.node_index.reload()
    main.show_section("patch")
    yield main
    main.patch.shutdown()
    main.tasks.wait()


def node(window: MainWindow, node_id: str) -> Declaration:
    return next(d for d in window.node_index.latest() if d.id == node_id)


def settle(qtbot: QtBot, window: MainWindow) -> None:
    qtbot.waitUntil(lambda: not window.patch.runs.busy, timeout=WAIT_MS)
    qtbot.wait(80)


def viewer_of(window: MainWindow, key: str) -> ViewerItem:
    item = window.patch.scene.node_items[key]
    assert isinstance(item, ViewerItem)
    return item


def constant_and_triple(window: MainWindow) -> None:
    """constant -> triple, the link to be cut by a router."""
    section = window.patch
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 0))
    section.add_node(node(window, "tests.basic.triple"), QPointF(500, 0))
    section.document.apply(
        editing.add_link(
            section.document.patch,
            Link("constant", "value", "triple", "value"),
            window.node_index.lookup,
        ),
        "link",
    )


def test_router_and_viewer_are_found_in_the_search_and_the_library(
    window: MainWindow,
) -> None:
    names = {d.id: d for d in window.node_index.latest()}
    assert names[passive.ROUTER].category == "Patch"
    assert names[passive.VIEWER].name == "Viewer"
    search = window.patch.search
    search.open_at(QPointF(10, 10), ("Scalar", True))  # what takes a Scalar
    shown = [search.list.item(i).text() for i in range(search.list.count())]
    assert any(s.startswith("Router  ·  Patch\n") for s in shown)
    assert any(s.startswith("Viewer  ·  Patch\n") for s in shown)
    search.hide()
    window.show_section("library")
    tree = window.library.tree
    items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    texts = [item.text(0) for item in items if item is not None]
    assert "Patch" in texts


def test_a_double_click_on_a_link_puts_a_router_there(
    window: MainWindow, qtbot: QtBot
) -> None:
    constant_and_triple(window)
    section, scene = window.patch, window.patch.scene
    link = scene.link_items[0]
    router = scene.router_on_link(link.link, QPointF(250, 30))
    assert router == "router"
    item = scene.node_items[router]
    assert isinstance(item, RouterItem)
    patch = section.document.patch
    assert Link("constant", "value", "router", "in") in patch.links
    assert Link("router", "out_1", "triple", "value") in patch.links
    # the pill carries the type, and keeps one output free, drawn hollow
    assert item.carried == "Scalar"
    outputs = [p for (_n, out), p in item.pins.items() if out]
    assert [p.name for p in outputs] == ["out_1", "out_2"]
    assert all(p.hollow_when_free for p in outputs)
    assert item.height > 2 * 18  # one row per output
    # nothing changes in what the patch computes
    assert editing.same_computation(patch, editing.remove_nodes(patch, [router]))
    # selected, the router says what it carries; deleted, the links stay joined
    scene.select_keys([router])
    assert "carries the Scalar of constant.value" in (
        section.inspector.banner.text.text()
    )
    scene.delete_selection()
    assert Link("constant", "value", "triple", "value") in section.document.patch.links


def test_a_viewer_shows_the_result_and_fades_when_out_of_date(
    window: MainWindow, qtbot: QtBot
) -> None:
    constant_and_triple(window)
    section, scene = window.patch, window.patch.scene
    key = section.add_node(passive.VIEWER_DECLARATION, QPointF(500, 200))
    assert key == "viewer"
    viewer = viewer_of(window, key)
    assert viewer.shown.kind == "empty"
    section.document.apply(
        editing.add_link(
            section.document.patch,
            Link("triple", "value", key, "in"),
            window.node_index.lookup,
        ),
        "view",
    )
    viewer = viewer_of(window, key)
    assert viewer.kind == "Scalar"
    assert section.run()
    settle(qtbot, window)
    assert viewer.shown.kind == "page" and not viewer.faded
    assert "3" in viewer.text_document.toPlainText()  # 1 times 3, from the page
    # the run left no trace of the viewer: only the computing nodes ran
    result = section.runs.last_result
    assert result is not None and set(result.outcomes) == {"constant", "triple"}
    # a change upstream: the same picture, faded, until the next run
    section.document.apply(
        editing.set_param(section.document.patch, "constant", "value", 2.0), "two"
    )
    qtbot.waitUntil(lambda: viewer.faded, timeout=WAIT_MS)
    assert viewer.shown.kind == "page"
    assert section.run()
    settle(qtbot, window)
    qtbot.waitUntil(lambda: not viewer.faded, timeout=WAIT_MS)
    assert "6" in viewer.text_document.toPlainText()
    # selected, the viewer's Preview shows the value that reaches it
    scene.select_keys([key])
    assert section.preview.title.text() == "Preview · Triple"
    # unlinked, it forgets
    section.document.apply(
        editing.remove_links(
            section.document.patch, [Link("triple", "value", key, "in")]
        ),
        "unlink",
    )
    settle(qtbot, window)
    qtbot.waitUntil(lambda: viewer.shown.kind == "empty", timeout=WAIT_MS)


def test_a_viewer_is_resized_and_remembers_its_size(
    window: MainWindow, qtbot: QtBot
) -> None:
    section, scene = window.patch, window.patch.scene
    key = section.add_node(passive.VIEWER_DECLARATION, QPointF(0, 0))
    assert key is not None
    viewer = viewer_of(window, key)
    viewer.size = (420.0, 260.0)  # as a drag from the corner leaves it
    scene.viewer_resized(viewer)
    entry = section.document.patch.node(key)
    assert entry is not None and entry.params == {"width": 420.0, "height": 260.0}
    assert scene.node_items[key].body_rect().width() == pytest.approx(424.0)
    # the size is how the patch looks, never what it computes
    assert editing.same_computation(
        section.document.patch, editing.remove_nodes(section.document.patch, [key])
    )
    # the theme changes, the viewer follows
    window.themes.apply(Mode.DARK)
    assert scene.node_items[key].scene_theme().dark


def test_routers_and_viewers_are_saved_at_revision_1_2(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    constant_and_triple(window)
    section = window.patch
    scene = section.scene
    scene.router_on_link(scene.link_items[0].link, QPointF(250, 30))
    section.add_node(passive.VIEWER_DECLARATION, QPointF(500, 200))
    path = tmp_path / "project" / "patches" / "routed.json"
    section.document.patch.save(path)
    text = path.read_text()
    assert '"revision": "1.2"' in text
    assert passive.ROUTER in text and passive.VIEWER in text
