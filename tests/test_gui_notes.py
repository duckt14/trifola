# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# Typing changes the patch behind mypy's back.
# mypy: disable-error-code="unreachable"
"""Polish R3.1: notes on the canvas and comments above nodes.

Runs headless, in the real window: the keys are typed as a person would,
and the canvas must leave every one of them to the text being written.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from pytestqt.qtbot import QtBot

from mycelia.core.revisions import PATCH
from mycelia.engine import editing
from mycelia.gui.app import create_application
from mycelia.gui.patch.notes import COMMENT_GAP, COMMENT_HEIGHT, NoteItem
from mycelia.gui.theme import DARK, Mode, ThemeManager
from mycelia.gui.window import MainWindow
from support import full_analysis


@pytest.fixture
def window(qtbot: QtBot, tmp_path: Path) -> Iterator[MainWindow]:
    application = create_application()
    themes = ThemeManager(application, Mode.LIGHT)
    themes.apply()
    main_window = MainWindow(themes)
    qtbot.addWidget(main_window)
    main_window.resize(1400, 900)
    main_window.show()
    main_window.activateWindow()
    main_window.project.create_folder(tmp_path / "project")
    main_window.show_section("patch")
    assert main_window.patch.open_bundled(full_analysis.PATH)
    yield main_window
    main_window.tasks.wait()


def type_in(window: MainWindow, text: str) -> None:
    QTest.keyClicks(window.patch.view.viewport(), text)


def key(
    window: MainWindow,
    which: Qt.Key,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> None:
    QTest.keyClick(window.patch.view.viewport(), which, modifiers)


def settle(qtbot: QtBot) -> None:
    qtbot.wait(20)  # what is written is saved once the key's event is over


def test_a_note_is_written_in_place(window: MainWindow, qtbot: QtBot) -> None:
    patch = window.patch
    nodes = len(patch.document.patch.nodes)
    zoom = patch.view.zoom
    note_id = patch.add_note(QPointF(-600, 40))
    assert note_id == "note_1" and patch.scene.writing()
    # keys the canvas uses for itself go to the text while writing
    type_in(window, "**October**: f + - ")
    key(window, Qt.Key.Key_Backspace)
    type_in(window, "x")
    key(window, Qt.Key.Key_Return)
    type_in(window, "- electrodes")
    key(window, Qt.Key.Key_Delete)
    key(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert patch.scene.selected_keys() == []  # Ctrl+A selects text, not nodes
    key(window, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    key(window, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    settle(qtbot)
    assert not patch.scene.writing()
    [note] = editing.notes(patch.document.patch)
    assert note.text == "**October**: f + -x\n- electrodes"
    assert len(patch.document.patch.nodes) == nodes and patch.view.zoom == zoom
    # drawn from its Markdown: no stars left on the sheet
    item = patch.scene.note_items[note_id]
    assert "**" not in item.text_document.toPlainText()
    assert "October" in item.text_document.toPlainText()
    # one step of undo each: the writing, then the note itself
    patch.undo()
    assert editing.notes(patch.document.patch)[0].text == ""
    patch.undo()
    assert editing.notes(patch.document.patch) == []


def test_esc_gives_up_and_a_click_elsewhere_keeps(
    window: MainWindow, qtbot: QtBot
) -> None:
    patch = window.patch
    note_id = patch.add_note(QPointF(-600, 40))
    assert note_id is not None
    type_in(window, "kept")
    patch.view.setFocus()
    patch.scene.clearFocus()  # the focus leaves the note
    settle(qtbot)
    assert editing.notes(patch.document.patch)[0].text == "kept"
    patch.scene.start_note(note_id)
    type_in(window, " and lost")
    key(window, Qt.Key.Key_Escape)
    settle(qtbot)
    assert editing.notes(patch.document.patch)[0].text == "kept"


def test_a_long_note_grows_to_show_it_all(window: MainWindow, qtbot: QtBot) -> None:
    patch = window.patch
    note_id = patch.add_note(QPointF(-600, 40))
    assert note_id is not None
    for n in range(14):
        type_in(window, f"- line {n}")
        key(window, Qt.Key.Key_Return)
    key(window, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    settle(qtbot)
    [note] = editing.notes(patch.document.patch)
    item = patch.scene.note_items[note_id]
    assert note.rect[3] > 120 and note.rect[3] >= item.height_for(
        note.text, note.rect[2]
    )


def test_notes_are_selected_shown_and_deleted(window: MainWindow, qtbot: QtBot) -> None:
    patch = window.patch
    note_id = patch.add_note(QPointF(-600, 40))
    assert note_id is not None
    key(window, Qt.Key.Key_Escape)
    settle(qtbot)
    item = patch.scene.note_items[note_id]
    patch.scene.clearSelection()
    item.setSelected(True)
    inspector = patch.inspector
    assert inspector.pages.currentWidget() is inspector.note_page
    inspector.note_text.setPlainText("from the *Inspector*")
    inspector.note_text.finished.emit()
    assert editing.notes(patch.document.patch)[0].text == "from the *Inspector*"
    patch.scene.note_items[note_id].setSelected(True)
    patch.view.setFocus()
    key(window, Qt.Key.Key_Delete)
    assert editing.notes(patch.document.patch) == []
    # N on the canvas puts a note where the pointer is
    patch.view.setFocus()
    key(window, Qt.Key.Key_N)
    assert len(editing.notes(patch.document.patch)) == 1
    key(window, Qt.Key.Key_Escape)


def test_a_comment_sits_above_its_node(window: MainWindow, qtbot: QtBot) -> None:
    patch = window.patch
    target = patch.document.patch.nodes[3].key
    patch.scene.select_keys([target])
    assert patch.comment_selected()
    type_in(window, "windows of 5 s, as in October")
    key(window, Qt.Key.Key_Return)
    settle(qtbot)
    node = patch.document.patch.node(target)
    assert node is not None and node.comment == "windows of 5 s, as in October"
    item = patch.scene.node_items[target]
    assert item.comment.isVisible() and item.comment.text == node.comment
    assert item.comment.pos().y() == -(COMMENT_HEIGHT + COMMENT_GAP)
    assert item.outline().top() < item.sceneBoundingRect().top()
    # the Inspector shows it and writes it
    inspector = patch.inspector
    assert inspector.comment.text() == node.comment
    inspector.comment.setText("five-second windows")
    inspector.comment.editingFinished.emit()
    assert patch.document.patch.node(target).comment == "five-second windows"  # type: ignore[union-attr]
    # a double-click on the line writes it in place; Esc keeps what was there
    editor = item.comment.start_editing()
    assert editor.toPlainText() == "five-second windows"
    type_in(window, " and more")
    key(window, Qt.Key.Key_Escape)
    settle(qtbot)
    assert patch.document.patch.node(target).comment == "five-second windows"  # type: ignore[union-attr]
    # emptied, the line disappears; nothing to comment if not one node is selected
    item.comment.start_editing()
    key(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    key(window, Qt.Key.Key_Delete)
    key(window, Qt.Key.Key_Return)
    settle(qtbot)
    assert patch.document.patch.node(target).comment == ""  # type: ignore[union-attr]
    assert not patch.scene.node_items[target].comment.isVisible()
    patch.scene.clearSelection()
    assert not patch.comment_selected()


def test_a_too_long_comment_is_refused_in_words(
    window: MainWindow, qtbot: QtBot
) -> None:
    patch = window.patch
    target = patch.document.patch.nodes[0].key
    patch.scene.comment_written(target, "x" * 200)
    assert "160 characters" in patch.banner.full
    assert patch.document.patch.node(target).comment == ""  # type: ignore[union-attr]


def test_comments_and_notes_survive_saving_and_themes(
    window: MainWindow, qtbot: QtBot
) -> None:
    patch = window.patch
    target = patch.document.patch.nodes[0].key
    patch.scene.comment_written(target, "the session")
    note_id = patch.add_note(QPointF(-600, 40))
    type_in(window, "a *note*")
    key(window, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    settle(qtbot)
    assert patch.save()
    path = patch.document.path
    assert path is not None
    text = path.read_text()
    assert f'"revision": "{PATCH}"' in text and '"comment": "the session"' in text
    assert '"notes"' in text
    window.themes.apply(Mode.DARK)
    assert patch.scene.theme == DARK
    assert isinstance(patch.scene.note_items[str(note_id)], NoteItem)
    assert patch.open_patch(path)
    assert patch.document.patch.node(target).comment == "the session"  # type: ignore[union-attr]
    assert editing.notes(patch.document.patch)[0].text == "a *note*"
