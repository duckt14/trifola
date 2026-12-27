# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# State changes behind mypy's back (clicks change the patch): its narrowing
# would call later assertions unreachable.
# mypy: disable-error-code="unreachable"
"""Stage 4a: the node editor and the Library, driven in the real window.

Runs headless. The test nodes of ``tests/support/nodes`` are copied into the
project's own ``nodes/`` folder, so runs take a fraction of a second; the
exit criterion (the October analysis built by hand in the editor, now the
test patch ``full_analysis``) is checked against that patch, and its
fingerprints against those of that patch on the imported October session.
"""

from __future__ import annotations

import json
import shutil
import tarfile
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
)
from pytestqt.qtbot import QtBot

from support import full_analysis
from trifola.cli.commands import registry_for
from trifola.core import structure
from trifola.core.project import Project
from trifola.engine import editing, passive
from trifola.engine.patch import Link, Patch
from trifola.engine.runner import Engine, NodeEvent, State
from trifola.gui import pages
from trifola.gui.app import create_application
from trifola.gui.pages import receipt_page
from trifola.gui.patch.inspector import Inspector, ParamField
from trifola.gui.patch.passive_items import Shown, ViewerItem
from trifola.gui.patch.scene import FOOTER, RESULT_LINE, NodeItem, PatchScene
from trifola.gui.rich import Html, RichView, grid
from trifola.gui.theme import Mode, ThemeManager
from trifola.gui.widgets import guarded
from trifola.gui.window import MainWindow
from trifola_sdk.declaration import Declaration

NODES = Path(__file__).parent / "support" / "nodes"
ARCHIVE = Path(__file__).parent / "regression" / "october" / "recordings.tar.xz"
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
    main.patch.shutdown()
    main.tasks.wait()


@pytest.fixture
def project(window: MainWindow, tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    window.project.create_folder(folder)
    shutil.copytree(NODES, folder / "nodes", dirs_exist_ok=True)
    window.node_index.reload()
    window.show_section("patch")
    return folder


def node(window: MainWindow, node_id: str) -> Declaration:
    return next(d for d in window.node_index.latest() if d.id == node_id)


def settle(qtbot: QtBot, window: MainWindow) -> None:
    qtbot.waitUntil(lambda: not window.patch.runs.busy, timeout=WAIT_MS)
    qtbot.wait(60)


def pin(scene: PatchScene, key: str, name: str, output: bool):  # type: ignore[no-untyped-def]
    item = scene.pin_item(key, name, output)
    assert item is not None, (key, name)
    return item


def build_sum(window: MainWindow) -> None:
    section = window.patch
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 0))
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 160))
    section.add_node(node(window, "tests.basic.add"), QPointF(320, 80))
    scene = section.scene
    assert scene.connect_pins(
        pin(scene, "constant", "value", True), pin(scene, "add", "a", False)
    )
    assert scene.connect_pins(
        pin(scene, "add", "b", False), pin(scene, "constant_2", "value", True)
    )


# ------------------------------------------------------------- editing --


def test_the_patch_section_replaces_the_placeholder(window: MainWindow) -> None:
    assert window.pages["patch"] is window.patch
    assert window.pages["library"] is window.library
    window.show_section("data")
    assert not any(a.isEnabled() for a in window.patch_actions)
    window.show_section("patch")
    assert all(a.isEnabled() for a in window.patch_actions)
    actions = {a for _, a in window.shortcuts}
    assert {"Run", "Run to here", "Stop", "Undo", "Paste", "Add node"} <= actions
    keys = [k for k, _ in window.shortcuts]
    assert len(keys) == len(set(keys))


def test_building_linking_and_refusing(window: MainWindow, project: Path) -> None:
    build_sum(window)
    section = window.patch
    patch = section.document.patch
    assert {n.key for n in patch.nodes} == {"constant", "constant_2", "add"}
    assert set(patch.links) == {
        Link("constant", "value", "add", "a"),
        Link("constant_2", "value", "add", "b"),
    }
    scene = section.scene
    refused: list[str] = []
    scene.refused.connect(refused.append)
    assert not scene.connect_pins(
        pin(scene, "add", "total", True), pin(scene, "add", "a", False)
    )
    assert refused and "itself" in refused[-1]
    # every pin says what it carries: its type as people read it, and in words
    item = pin(scene, "add", "total", True)
    assert "Number" in item.toolTip() and "a single number" in item.toolTip()
    assert "Scalar" not in item.toolTip()
    assert section.title.text().endswith("•")  # unsaved


def test_a_refused_link_says_why_and_what_instead(
    window: MainWindow, project: Path
) -> None:
    """Dragging over a pin that refuses, the reason shows before letting go."""
    build_sum(window)
    section = window.patch
    section.add_node(node(window, "tests.basic.collect"), QPointF(0, 320))
    scene = section.scene
    table = pin(scene, "collect", "table", True)
    target = pin(scene, "add", "a", False)
    scene.start_link(table, table.scenePos())
    assert target not in scene.candidates
    why = scene.refusal_at(target.scenePos())
    assert why.startswith("Not linked: ") and "gives a table" in why
    assert "takes a number" in why and "Pin types" in why
    assert scene.refusal_at(QPointF(-5000, -5000)) == ""  # away from any pin
    refused: list[str] = []
    scene.refused.connect(refused.append)
    assert not scene.connect_pins(table, target)
    assert refused[-1] == why


def test_the_page_of_pin_types(window: MainWindow) -> None:
    page = pages.types_page(window.themes.theme, window.node_index.latest())
    text = page.text()
    assert "Recording set" in text and "RecordingSet" in text
    assert "Load session" in text  # gives a recording set
    assert "moments when something happened" in text.lower()


def test_undo_redo_and_merged_parameter_steps(
    window: MainWindow, project: Path
) -> None:
    build_sum(window)
    section = window.patch
    steps = section.document.undo.count()
    section.scene.select_keys(["constant"])
    for value in (2.0, 3.0, 4.0):
        section.inspector._set_param("value", value)
    assert section.document.undo.count() == steps + 1  # one step for one field
    assert section.document.patch.node("constant").params == {"value": 4.0}  # type: ignore[union-attr]
    section.undo()
    assert section.document.patch.node("constant").params == {}  # type: ignore[union-attr]
    section.redo()
    assert section.document.patch.node("constant").params == {"value": 4.0}  # type: ignore[union-attr]
    section.inspector._set_param("value", "not a number")
    assert section.inspector.banner.isVisible()
    for _ in range(section.document.undo.count()):
        section.undo()
    assert section.document.patch.nodes == ()


def test_inspector_controls_follow_the_declaration(
    window: MainWindow, project: Path
) -> None:
    build_sum(window)
    section = window.patch
    section.scene.select_keys(["add"])
    inspector = section.inspector
    assert inspector.pages.currentWidget() is inspector.node_page
    assert inspector.node_title.text() == "Add"
    assert inspector.form.rowCount() == 1  # the "warn" switch
    assert (
        "## Inputs" in inspector.docs.toMarkdown()
        or "Inputs" in inspector.docs.toPlainText()
    )
    inspector.key_field.setText("sum")
    inspector._rename_node()
    assert section.document.patch.node("sum") is not None
    assert Link("constant", "value", "sum", "a") in section.document.patch.links
    inspector.key_field.setText("constant")  # taken: refused, said
    inspector._rename_node()
    assert section.document.patch.node("sum") is not None
    assert inspector.banner.isVisible()
    section.scene.select_keys(["constant", "constant_2"])
    assert inspector.pages.currentWidget() is inspector.many_page
    section.scene.clearSelection()
    assert inspector.pages.currentWidget() is inspector.patch_page


def field(inspector: Inspector, name: str) -> ParamField:
    """The visible control of one parameter, as the inspector shows it now."""
    items = (inspector.form.itemAt(i) for i in range(inspector.form.count()))
    widgets = (item.widget() for item in items if item is not None)
    found = [w for w in widgets if isinstance(w, ParamField) and w.param.name == name]
    assert len(found) == 1, name
    return found[0]


def type_into(widget: QLineEdit, text: str) -> None:
    """Replace a field's text by typing, then press Enter, as a person does."""
    widget.setFocus()
    widget.selectAll()
    QTest.keyClicks(widget, text)
    QTest.keyClick(widget, Qt.Key.Key_Return)


def test_typing_in_the_inspector_does_not_crash(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    """Every kind of control edited with keyboard and mouse, not by calling code.

    Each edit changes the patch, which rebuilds the form while the edited
    widget is still sending its signal. The form used to delete that widget
    there and then, and TRIFOLA died (typing 96 in a ``dpi`` field did it).
    """
    window.resize(1600, 1000)  # room for the inspector beside the canvas
    section = window.patch
    section.add_node(node(window, "trifola.reports.save_figure"), QPointF(0, 0))
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 200))
    section.add_node(node(window, "tests.basic.add"), QPointF(0, 400))
    inspector = section.inspector

    def params(key: str) -> dict[str, object]:
        entry = section.document.patch.node(key)
        assert entry is not None
        return dict(entry.params)

    section.scene.select_keys(["save_figure"])
    dpi = field(inspector, "dpi").control
    assert isinstance(dpi, QAbstractSpinBox)
    type_into(dpi.lineEdit(), "96")  # the reported crash
    qtbot.wait(20)
    assert params("save_figure") == {"dpi": 96}
    rebuilt = field(inspector, "dpi").control
    assert isinstance(rebuilt, QAbstractSpinBox)
    # the cursor stays in the field just confirmed
    qtbot.waitUntil(lambda: QApplication.focusWidget() in (rebuilt, rebuilt.lineEdit()))

    name = field(inspector, "name").control
    assert isinstance(name, QLineEdit)
    type_into(name, "spectrum")
    qtbot.wait(20)
    assert params("save_figure")["name"] == "spectrum"

    folder = field(inspector, "folder").control.findChild(QLineEdit)
    assert folder is not None
    type_into(folder, "figures")
    qtbot.wait(20)
    assert params("save_figure")["folder"] == "figures"

    kind = field(inspector, "format").control
    assert isinstance(kind, QComboBox)
    kind.setFocus()
    QTest.keyClick(kind, Qt.Key.Key_Down)
    qtbot.wait(20)
    assert params("save_figure")["format"] == "jpg"

    back = field(inspector, "dpi").back
    assert back.isEnabled()
    QTest.mouseClick(back, Qt.MouseButton.LeftButton)
    qtbot.wait(20)
    assert "dpi" not in params("save_figure")

    section.scene.select_keys(["constant"])
    value = field(inspector, "value").control
    assert isinstance(value, QAbstractSpinBox)
    type_into(value.lineEdit(), "2.5")
    qtbot.wait(20)
    assert params("constant") == {"value": 2.5}

    section.scene.select_keys(["add"])
    warn = field(inspector, "warn").control
    assert isinstance(warn, QCheckBox)
    warn.setFocus()
    QTest.keyClick(warn, Qt.Key.Key_Space)
    qtbot.wait(20)
    assert "warn" in params("add")
    assert inspector.pages.currentWidget() is inspector.node_page


def test_copy_paste_duplicate_delete(window: MainWindow, project: Path) -> None:
    build_sum(window)
    section = window.patch
    section.scene.select_keys(["constant", "add"])
    assert section.copy()
    fragment = json.loads(QApplication.clipboard().text())
    assert fragment["format"] == editing.FRAGMENT_FORMAT
    pasted = section.paste()
    assert pasted == ["constant_3", "add_2"]
    assert Link("constant_3", "value", "add_2", "a") in section.document.patch.links
    assert section.scene.selected_keys() == pasted
    section.scene.delete_selection()
    assert section.document.patch.node("add_2") is None
    section.scene.select_keys(["constant_2"])
    assert section.duplicate() == ["constant_3"]
    section.select_all()
    assert len(section.scene.selected_keys()) == 4
    section.cut()
    assert section.document.patch.nodes == ()
    QApplication.clipboard().setText("hello")
    assert section.paste() == []
    assert section.banner.kind != "idle"


def test_dropping_a_node_on_a_link_inserts_it(
    window: MainWindow, project: Path
) -> None:
    section = window.patch
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 0))
    section.add_node(node(window, "tests.basic.add"), QPointF(640, 0))
    scene = section.scene
    scene.connect_pins(
        pin(scene, "constant", "value", True), pin(scene, "add", "a", False)
    )
    section.add_node(node(window, "tests.basic.triple"), QPointF(320, 400))
    item: NodeItem = scene.node_items["triple"]
    link_item = scene.link_items[0]
    middle = link_item.path().pointAtPercent(0.5)
    item.setPos(middle - item.boundingRect().center())
    scene.nodes_dropped(item)
    links = set(section.document.patch.links)
    assert links == {
        Link("constant", "value", "triple", "value"),
        Link("triple", "value", "add", "a"),
    }


def test_link_from_a_pin_to_empty_space_offers_matching_nodes(
    window: MainWindow, project: Path
) -> None:
    section = window.patch
    section.add_node(node(window, "tests.basic.collect"), QPointF(0, 0))
    scene = section.scene
    source = pin(scene, "collect", "table", True)
    section._search_from_pin(QPointF(400, 0), source)
    shown = [
        section.search.list.item(i).data(0x0100).id
        for i in range(section.search.list.count())
    ]
    # only nodes with a Table input are offered (no test node takes one),
    # with the router and the viewer, which take anything
    assert shown and not any(node_id.startswith("tests.") for node_id in shown)
    takes_table = {
        d.id
        for d in window.node_index.latest()
        if any(p.type == "Table" for p in d.inputs.values())
    }
    assert set(shown) <= takes_table | {passive.ROUTER, passive.VIEWER}
    assert {passive.ROUTER, passive.VIEWER} <= set(shown)
    section.search.hide()
    start = pin(scene, "collect", "values", False)
    section._search_from_pin(QPointF(-400, 0), start)
    shown = [
        section.search.list.item(i).data(0x0100).id
        for i in range(section.search.list.count())
    ]
    assert "tests.basic.constant" in shown and "tests.basic.collect" not in shown
    section.search.hide()
    key = section.add_node(
        node(window, "tests.basic.constant"), QPointF(-400, 0), start
    )
    assert Link(key, "value", "collect", "values") in section.document.patch.links  # type: ignore[arg-type]


def test_frames_and_arrange(window: MainWindow, project: Path) -> None:
    build_sum(window)
    section = window.patch
    section.scene.select_keys(["constant", "constant_2"])
    frame_id = section.add_frame()
    frames = editing.frames(section.document.patch)
    assert [f.id for f in frames] == [frame_id]
    frame_item = section.scene.frame_items[frame_id]  # type: ignore[index]
    frame_item.setSelected(True)
    section.scene.clearSelection()
    frame_item.setSelected(True)
    assert section.inspector.pages.currentWidget() is section.inspector.frame_page
    section.inspector.frame_title.setText("Sources")
    section.inspector._retitle_frame()
    assert editing.frames(section.document.patch)[0].title == "Sources"
    section.document.apply(
        editing.move_nodes(section.document.patch, {"add": (-900.0, 900.0)}), "scatter"
    )
    section.arrange()
    positions = {n.key: n.position for n in section.document.patch.nodes}
    assert positions["add"][0] > positions["constant"][0]


# ---------------------------------------------------------------- runs --


def test_run_shows_states_preview_and_receipt(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    build_sum(window)
    section = window.patch
    section.scene.select_keys(["constant"])
    section.inspector._set_param("value", 2.5)
    assert section.run()
    settle(qtbot, window)
    statuses = section.scene.statuses
    assert {statuses[k].state for k in ("constant", "constant_2", "add")} == {
        State.DONE
    }
    section.scene.select_keys(["add"])
    preview = section.preview
    assert preview.pages.currentWidget() is preview.text
    assert "3.5" in preview.text.toPlainText()
    receipt = section.inspector.receipt.toPlainText()
    assert "Fingerprint" in receipt and "Computed" in receipt
    assert "Preview · Add" in preview.title.text()
    assert "Run complete" in section.banner.full
    # a second run takes everything from the cache
    assert section.run()
    settle(qtbot, window)
    assert {s.state for s in section.scene.statuses.values()} == {State.CACHED}
    # the record is in logs/, and the Project section lists it
    assert list((project / "logs").glob("run_*.json"))
    assert window.project.overview.runs.topLevelItemCount() >= 1


def test_run_to_here_runs_only_what_is_needed(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    build_sum(window)
    section = window.patch
    section.add_node(node(window, "tests.basic.fail"), QPointF(0, 400))
    section.scene.clearSelection()
    assert not section.run_to_here()  # nothing selected: said in words
    section.scene.select_keys(["constant"])
    assert section.run_to_here()
    settle(qtbot, window)
    result = section.runs.last_result
    assert result is not None and set(result.outcomes) == {"constant"}


def test_problems_are_listed_before_running(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    section = window.patch
    section.add_node(node(window, "tests.basic.add"), QPointF(0, 0))
    section.probe()
    qtbot.waitUntil(lambda: bool(section.cannot_run), timeout=WAIT_MS)
    assert "required input 'a' is not linked" in section.banner.full
    assert section.banner.height() == section.banner.HEIGHT  # never taller
    assert section.run()  # the run refuses, with the reasons
    settle(qtbot, window)
    assert "could not start" in section.banner.full


def test_stop_cancels_a_running_node(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    section = window.patch
    section.add_node(node(window, "tests.basic.slow"), QPointF(0, 0))
    assert section.run()
    qtbot.waitUntil(
        lambda: (
            section.scene.statuses.get("slow") is not None
            and section.scene.statuses["slow"].state is State.RUNNING
        ),
        timeout=WAIT_MS,
    )
    assert not section.run()  # one run at a time
    section.stop()
    settle(qtbot, window)
    assert section.scene.statuses["slow"].state is State.CANCELLED
    assert "stopped" in section.banner.full


def test_auto_run_runs_after_a_change(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    section = window.patch
    section.auto.setChecked(True)
    build_sum(window)
    qtbot.waitUntil(lambda: section.runs.last_result is not None, timeout=WAIT_MS)
    settle(qtbot, window)
    assert section.runs.last_result.ok  # type: ignore[union-attr]


def test_reports_go_to_results(window: MainWindow, project: Path, qtbot: QtBot) -> None:
    # a tiny report node in the project, so the run produces a Report
    (project / "nodes" / "tiny_report.py").write_text(
        '"""A one-line report, for tests."""\n'
        "from trifola_sdk import Report\n"
        'NODE = {"id": "tests.basic.tiny_report", "name": "Tiny report",\n'
        '        "category": "Tests", "version": "1.0.0", "sdk": ">=0.1.dev0,<1",\n'
        '        "inputs": {}, "outputs": {"report": {"type": "Report"}}}\n'
        "def run(inputs, params, ctx):\n"
        "    folder = ctx.workdir / 'tiny'\n"
        "    folder.mkdir()\n"
        "    (folder / 'report.md').write_text('# Tiny\\n\\nAll well.\\n')\n"
        "    return {'report': Report(folder)}\n",
        encoding="utf-8",
    )
    window.node_index.reload()
    section = window.patch
    section.add_node(node(window, "tests.basic.tiny_report"), QPointF(0, 0))
    assert section.run()
    settle(qtbot, window)
    assert "report(s) in Results" in section.banner.full
    assert window.results.list.count() == 1
    section.scene.select_keys(["tiny_report"])
    assert "All well." in section.preview.text.toPlainText()


# -------------------------------------------------------- files, recovery --


def test_save_open_and_bundled_patches(window: MainWindow, project: Path) -> None:
    build_sum(window)
    section = window.patch
    assert section.save_as("my sum")
    saved = project / "patches" / "my_sum.json"
    assert saved.is_file() and not section.document.dirty
    assert Patch.load(saved).name == "my sum"
    section.new_patch()
    assert section.document.patch.nodes == ()
    assert section.open_patch(saved)
    assert len(section.document.patch.nodes) == 3
    broken = project / "patches" / "broken.json"
    broken.write_text("{}", encoding="utf-8")
    assert not section.open_patch(broken)
    assert section.banner.kind == "problem"
    assert section.open_bundled(full_analysis.PATH)
    assert (project / "patches" / "full_analysis.json").is_file()
    assert len(section.document.patch.nodes) == 51


def test_autosave_and_recovery(window: MainWindow, project: Path) -> None:
    build_sum(window)
    section = window.patch
    saved_aside = section.autosave()
    assert saved_aside is not None and saved_aside.parent.name == ".recovery"
    # as after a crash: the project opens again with the changes saved aside
    window.state.close_project()
    window.project.open_folder(project)
    assert section.recovery_offer is not None
    assert "never saved by you" in section.banner.full
    assert section.restore_recovery()
    assert len(section.document.patch.nodes) == 3 and section.document.dirty
    assert section.save_as("recovered")
    assert not saved_aside.exists()


# ------------------------------------------------------------- library --


def test_library_lists_documents_and_creates_nodes(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    library = window.library
    window.show_section("library")
    assert library.select("trifola.figures.noise_figure")
    assert "Noise figure" in library.page.toPlainText()
    assert library.add_button.isEnabled()
    library.filter.setText("zzzz nothing")
    hidden = [
        library.tree.topLevelItem(i).isHidden()  # type: ignore[union-attr]
        for i in range(library.tree.topLevelItemCount())
    ]
    assert all(hidden)
    library.filter.clear()
    path = library.create_node("Pulse rate", "My nodes")
    assert path is not None and path.parent == project / "nodes"
    assert library.current is not None and library.current.name == "Pulse rate"
    roots = [
        library.tree.topLevelItem(i).text(0)  # type: ignore[union-attr]
        for i in range(library.tree.topLevelItemCount())
    ]
    assert roots[0] == "This project"
    assert library.create_node("Pulse rate", "My nodes") is None  # exists: said
    library._check_current()
    qtbot.waitUntil(lambda: library.check_button.isEnabled(), timeout=WAIT_MS)
    assert "passes" in library.banner.text.text()
    library._add_current()
    assert window.current_section() == "patch"
    assert window.patch.document.patch.node("pulse_rate") is not None


def test_unreadable_nodes_are_listed_with_the_reason(
    window: MainWindow, project: Path
) -> None:
    (project / "nodes" / "broken.py").write_text(
        "NODE = {'id': 'x'}\n", encoding="utf-8"
    )
    window.node_index.reload()
    library = window.library
    roots = [
        library.tree.topLevelItem(i) for i in range(library.tree.topLevelItemCount())
    ]
    problems = [
        r for r in roots if r is not None and r.text(0).startswith("Cannot be read")
    ]
    assert problems
    child = problems[0].child(0)
    assert child is not None
    library.tree.setCurrentItem(child)
    assert "cannot be read" in library.page.toPlainText().lower()


# ---------------------------------------------------- the exit criterion --


def build_october_by_hand(window: MainWindow, session: str = "") -> Patch:
    """``full_analysis`` made in the editor, node by node, link by link."""
    bundled = Patch.load(full_analysis.PATH)
    if session:
        bundled = bundled.with_params("load", session=session)
    section = window.patch
    section.new_patch()
    for entry in bundled.nodes:
        declaration = node(window, entry.node)
        key = section.add_node(declaration, QPointF(*entry.position))
        assert key is not None
        if key != entry.key:
            section.scene.select_keys([key])
            section.inspector.key_field.setText(entry.key)
            section.inspector._rename_node()
        section.scene.select_keys([entry.key])
        for name, value in entry.params.items():
            section.inspector._set_param(name, value)
    scene = section.scene
    for link in bundled.links:
        assert scene.connect_pins(
            pin(scene, link.source, link.source_pin, True),
            pin(scene, link.target, link.target_pin, False),
        ), link
    return bundled


def test_the_october_analysis_can_be_built_in_the_editor(
    window: MainWindow, project: Path
) -> None:
    bundled = build_october_by_hand(window)
    built = window.patch.document.patch
    assert editing.same_computation(built, bundled)


@pytest.mark.skipif(not ARCHIVE.is_file(), reason="the October recordings are not here")
def test_the_hand_built_patch_has_the_october_fingerprints(
    window: MainWindow, project: Path
) -> None:
    with tarfile.open(ARCHIVE) as archive:
        archive.extractall(project / "october", filter="data")
    Project.open(project).import_session(
        project / "october", structure=structure.find("october_2026_recorder")
    )
    bundled = build_october_by_hand(window, "october")
    engine = Engine(project, registry_for(project), workers=1)
    by_hand = engine.plan(window.patch.document.patch)
    reference = engine.plan(bundled)
    assert {k: n.fingerprint for k, n in by_hand.nodes.items()} == {
        k: n.fingerprint for k, n in reference.nodes.items()
    }


# ------------------------------------------------- real mouse and keys --


def test_a_link_drawn_with_the_mouse(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    section = window.patch
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 0))
    section.add_node(node(window, "tests.basic.add"), QPointF(320, 0))
    section.view.resetTransform()
    section.view.centerOn(250, 60)
    qtbot.wait(20)
    view = section.view
    start = view.mapFromScene(pin(section.scene, "constant", "value", True).scenePos())
    end = view.mapFromScene(pin(section.scene, "add", "a", False).scenePos())
    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)  # type: ignore[no-untyped-call]
    qtbot.mouseMove(view.viewport(), pos=(start + end) / 2)  # type: ignore[no-untyped-call]
    qtbot.mouseMove(view.viewport(), pos=end)  # type: ignore[no-untyped-call]
    qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=end)  # type: ignore[no-untyped-call]
    assert Link("constant", "value", "add", "a") in section.document.patch.links
    # Tab on the canvas opens the search; Enter adds the first match
    view.setFocus()
    qtbot.keyClick(view, Qt.Key.Key_Tab)  # type: ignore[no-untyped-call]
    assert section.search.isVisible()
    section.search.field.setText("basic.slow")  # "slow" also finds Slow events
    qtbot.keyClick(section.search.field, Qt.Key.Key_Return)  # type: ignore[no-untyped-call]
    assert section.document.patch.node("slow") is not None
    # Delete on the canvas removes the selection (the new node)
    view.setFocus()
    qtbot.keyClick(view, Qt.Key.Key_Delete)  # type: ignore[no-untyped-call]
    assert section.document.patch.node("slow") is None
    before = view.zoom
    view.zoom_by(2.0)
    assert view.zoom == pytest.approx(before * 2.0)
    view.zoom_by(100.0)
    assert view.zoom == pytest.approx(3.0)
    view.fit()
    assert view.zoom <= 1.0


def test_the_preview_shows_every_kind_of_value(tmp_path: Path, qtbot: QtBot) -> None:
    import numpy as np
    import pandas as pd
    from PySide6.QtGui import QColor, QImage

    from trifola.gui.patch.preview import Preview
    from trifola.gui.theme import LIGHT
    from trifola_sdk.series import (
        AllanCurve,
        Events,
        RecordingSet,
        Spectrum,
        recording_from_arrays,
    )
    from trifola_sdk.values import (
        Data,
        Figure,
        Report,
        ReportSection,
        Scalar,
        Table,
        Verdict,
    )

    create_application()
    preview = Preview(LIGHT)
    qtbot.addWidget(preview)
    preview.show_value(
        Table.of(
            pd.DataFrame({"t": [0.0, 1.0, 2.0], "v": [1.0, 4.0, 9.0]}),
            {"v": "uV"},
            label="specimen",
        )
    )
    assert preview.pages.currentWidget() is preview.table_tabs
    assert preview.table.model().headerData(1, Qt.Orientation.Horizontal, 0) == "v (µV)"
    assert preview.column.currentText() == "v" and preview.table_tabs.isTabEnabled(2)
    overview = preview.overview.toPlainText()
    assert "specimen" in overview and "3 row(s), 2 column(s)" in overview
    # a recording: its overview, all its samples in the plot
    t = np.arange(20_000) / 5.0
    recording = recording_from_arrays(
        t, np.sin(t), label="Fruiting body", role="living specimen", transient_s=60.0
    )
    preview.show_value(recording)
    overview = preview.overview.toPlainText()
    assert "Fruiting body" in overview and "living specimen" in overview
    assert "Discarded at the start" in overview and "1 min 00 s" in overview
    assert preview.column.currentText() == "value_uv"
    assert len(preview.plot.panels[0].plot.listDataItems()) == 1
    # several recordings, one at a time
    other = recording.with_meta(label="Electrodes", role="inert substrate")
    preview.show_value(RecordingSet((recording, other)))
    assert preview.member.isVisibleTo(preview) and preview.member.count() == 2
    assert "Electrodes" in preview.overview.toPlainText()
    preview.member.setCurrentIndex(1)
    preview._show_member()
    assert preview.table_tabs.currentIndex() == 2
    events = Events.of(
        {"t_start": [1.0, 5.0], "t_end": [1.2, 5.4], "amplitude_uv": [6.0, -8.0]},
        label="Fruiting body",
        threshold_uv=4.7,
    )
    preview.show_value(events)
    assert "1 of 2" in preview.overview.toPlainText()
    assert "4.7 µV" in preview.overview.toPlainText()
    curve = AllanCurve.of({"tau_s": [1.0, 10.0], "adev": [2.0, 1.0], "n": [9, 3]})
    preview.show_value(curve)
    assert preview.column.currentText() == "adev"
    spectrum = Spectrum.of({"frequency_hz": [0.0, 0.1, 1.0], "asd": [1.0, 0.5, 0.1]})
    preview.show_value(spectrum)
    assert preview.column.currentText() == "asd"
    image = QImage(40, 20, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    path = tmp_path / "f.png"
    image.save(str(path))
    preview.show_value(Figure(path, "A figure"))
    assert preview.pages.currentWidget() is preview.text
    assert "A figure" in preview.text.toPlainText()
    assert "f.png" in preview.text.toPlainText()
    preview.show_value(Scalar(2.5, "uV", 0.1, "note"))
    assert "2.5" in preview.text.toPlainText() and "0.1" in preview.text.toPlainText()
    preview.show_value(
        Verdict("rate", "inconclusive", 1.5, 0.2, ("small sample",), False, "FDR")
    )
    text = preview.text.toPlainText()
    assert "rate: inconclusive" in text and "not checked" in text
    assert "small sample" in text and "FDR" in text
    preview.show_value(Data("me.Thing", {"a": 1, "b": {"c": 2}}))
    text = preview.text.toPlainText()
    assert "me.Thing" in text and '"c": 2' in text
    preview.show_value(ReportSection("Title", "line one\nline two", (("k", "v"),)))
    assert "line one" in preview.text.toPlainText()
    report = tmp_path / "report"
    report.mkdir()
    (report / "report.md").write_text(
        "# The report\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    )
    preview.show_value(Report(report))
    assert "The report" in preview.text.toPlainText()
    preview.show_value(object())
    assert "No view for this kind of value" in preview.text.toPlainText()
    preview.show_folder(tmp_path / "nothing", "x")
    assert preview.pages.currentWidget() is preview.empty
    preview.show_folder(None, "load_session", "Load session")
    assert preview.title.text() == "Preview · Load session"
    assert preview.title.toolTip() == "load_session"


def test_a_plan_made_during_a_run_does_not_hide_its_outcome(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    # On a slower computer the background check of the patch may finish
    # after the run: it must not turn the run's Done into Cached.
    section = window.patch
    section.add_node(node(window, "tests.basic.slow"), QPointF(0, 0))
    section.scene.select_keys(["slow"])
    section.inspector._set_param("seconds", 1.0)
    # The check starts as the node reports that it runs: waiting to see
    # Running on the canvas would miss it when a busy computer delivers
    # Running and Done together. The run's thread may be over by then, but
    # for the window the run is under way until its end has been delivered.
    checked: list[bool] = []

    def check_while_running(event: NodeEvent) -> None:
        if event.key == "slow" and event.state is State.RUNNING and not checked:
            checked.append(section.runs.busy)
            section.probe()

    section.runs.node_event.connect(check_while_running)
    assert section.run()
    qtbot.waitUntil(lambda: bool(checked) and not section.runs.busy, timeout=WAIT_MS)
    assert checked == [True]  # the check did start during the run
    settle(qtbot, window)
    qtbot.wait(500)  # time for a late check to arrive
    assert section.scene.statuses["slow"].state is State.DONE


def test_a_run_is_under_way_until_its_end_reaches_the_window(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    # the run's thread can end while its events still wait for the window
    section = window.patch
    section.add_node(node(window, "tests.basic.slow"), QPointF(0, 0))
    section.scene.select_keys(["slow"])
    section.inspector._set_param("seconds", 0.1)
    seen: list[bool] = []
    section.runs.node_event.connect(lambda _event: seen.append(section.runs.busy))
    assert section.run()
    worker = section.runs.worker
    assert worker is not None
    worker.join(WAIT_MS / 1000)  # the window does nothing meanwhile
    assert not worker.is_alive()
    assert section.runs.busy  # its end has not been delivered yet
    qtbot.waitUntil(lambda: not section.runs.busy, timeout=WAIT_MS)
    assert seen and all(seen)  # every event found the run under way
    assert section.scene.statuses["slow"].state is State.DONE


def test_a_check_after_the_run_keeps_the_run_outcome(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    build_sum(window)
    section = window.patch
    assert section.run()
    settle(qtbot, window)
    section.probe()  # as when the delayed check of an edit arrives late
    qtbot.wait(800)
    assert {section.scene.statuses[k].state for k in ("constant", "add")} == {
        State.DONE
    }
    section.scene.select_keys(["constant"])
    section.inspector._set_param("value", 9.0)  # a real change: stale again
    section.probe()
    qtbot.waitUntil(
        lambda: section.scene.statuses["constant"].state is State.STALE, timeout=WAIT_MS
    )
    assert section.scene.statuses["add"].state is State.STALE


# ------------------------------------------------- sessions, guardrails --


def test_session_parameters_and_guardrail_overrides(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    fixture = (
        Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
    )
    copy = project.parent / "sessions" / fixture.name
    shutil.copytree(fixture, copy)
    from trifola.core.project import Project

    Project.open(project).import_session(copy)
    section = window.patch
    section.add_node(node(window, "trifola.input.load_session"), QPointF(0, 0))
    section.scene.select_keys(["load_session"])
    inspector = section.inspector
    item = inspector.form.itemAt(0, inspector.form.ItemRole.FieldRole)
    assert item is not None
    combo = item.widget().control  # type: ignore[union-attr]
    assert combo.findData(fixture.name) > 0
    combo.setCurrentIndex(combo.findData(fixture.name))
    combo.activated.emit(combo.currentIndex())
    params = section.document.patch.node("load_session").params  # type: ignore[union-attr]
    assert params == {"session": fixture.name}
    assert section.run()
    settle(qtbot, window)
    assert section.scene.statuses["load_session"].state is State.WARNING
    assert f"Session (session)\n{fixture.name}" in inspector.receipt.toPlainText()
    # the node's block guardrail can be overridden only with a reason
    inspector._set_override("units.microvolts", "values checked by hand")
    assert section.document.patch.overrides_of("load_session") == {
        "units.microvolts": "values checked by hand"
    }
    inspector._set_override("units.microvolts", "")
    assert section.document.patch.overrides == ()


def test_a_preset_fills_its_fields_in_one_step(
    window: MainWindow, project: Path
) -> None:
    section = window.patch
    section.add_node(node(window, "trifola.events.band_events"), QPointF(0, 0))
    section.scene.select_keys(["band_events"])
    inspector = section.inspector
    preset = "S. commune, fast (Adamatzky 2023)"
    inspector._set_param("preset", preset)
    params = section.document.patch.node("band_events").params  # type: ignore[union-attr]
    assert params["preset"] == preset
    assert params["f_low_hz"] == pytest.approx(1 / 300) and params["f_high_hz"] == 0.1
    assert params["refractory_s"] == 5.0
    # the filled fields stay editable, and one undo takes the whole preset back
    inspector._set_param("f_high_hz", 0.05)
    assert section.document.patch.node("band_events").params["f_high_hz"] == 0.05  # type: ignore[union-attr]
    section.document.undo.undo()
    section.document.undo.undo()
    assert "f_low_hz" not in section.document.patch.node("band_events").params  # type: ignore[union-attr]
    assert field(inspector, "preset").param.fills


def test_tab_opens_the_search_whatever_has_the_focus(
    qtbot: QtBot, window: MainWindow, project: Path
) -> None:
    """Enrico's report: after a click on *From a template…*, Tab moved the focus."""
    section = window.patch
    section.bundled.setFocus()
    qtbot.keyClick(section.bundled, Qt.Key.Key_Tab)  # type: ignore[no-untyped-call]
    assert section.search.isVisible()
    section.search.hide()
    # Ctrl+Tab moves the focus instead, for whoever works with the keyboard
    section.bundled.setFocus()
    qtbot.keyClick(  # type: ignore[no-untyped-call]
        section.bundled, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier
    )
    assert not section.search.isVisible()
    assert QApplication.focusWidget() is not section.bundled
    # a field being written in keeps its Tab
    field = QLineEdit(section.inspector)
    field.show()
    field.setFocus()
    qtbot.keyClick(field, Qt.Key.Key_Tab)  # type: ignore[no-untyped-call]
    assert not section.search.isVisible()


def test_a_moving_node_leaves_no_trail(
    qtbot: QtBot, window: MainWindow, project: Path
) -> None:
    """Enrico's report: dragging a node left a trail of its pins.

    The view repaints the rectangle of what moved; every pixel that changes
    must lie inside it, at any zoom, or it stays behind on the screen.
    """
    import numpy as np
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtGui import QImage, QPainter, QRegion

    section = window.patch
    section.add_node(node(window, "tests.basic.add"), QPointF(0, 0))
    view = section.view
    viewport = view.viewport()
    item = next(i for i in section.scene.items() if isinstance(i, NodeItem))
    item.setSelected(True)
    item.setPos(item.pos() + QPointF(1, 1))
    qtbot.wait(600)  # the banners and panels settle first: the view keeps its size
    painted: list[QRegion] = []

    class Watch(QObject):
        def eventFilter(self, _: QObject, event: QEvent) -> bool:  # noqa: N802
            if event.type() == QEvent.Type.Paint:
                painted.append(QRegion(event.region()))  # type: ignore[attr-defined]
            return False

    watch = Watch()
    viewport.installEventFilter(watch)

    def picture() -> np.ndarray:
        image = QImage(viewport.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        view.render(painter, source=viewport.rect())
        painter.end()
        bits = np.frombuffer(image.constBits(), np.uint8)
        return bits.reshape(image.height(), image.bytesPerLine() // 4, 4).copy()

    for zoom in (1.0, 1.37, 0.73):
        view.resetTransform()
        view.scale(zoom, zoom)
        view.centerOn(item)
        qtbot.wait(30)
        for _ in range(4):
            before = picture()
            painted.clear()
            item.setPos(item.pos() + QPointF(7.3, 3.1))
            qtbot.wait(40)
            after = picture()
            assert after.shape == before.shape
            changed = np.any(before != after, axis=2)
            covered = np.zeros_like(changed)
            for region in painted:
                r = region.boundingRect()
                covered[
                    max(r.top(), 0) : r.bottom() + 1, max(r.left(), 0) : r.right() + 1
                ] = True
            assert not (changed & ~covered).any(), zoom
    viewport.removeEventFilter(watch)


def test_a_failure_says_what_why_and_what_to_do(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    """R4.1: the problem in three plain parts; Python's words kept aside."""
    section = window.patch
    section.add_node(node(window, "tests.basic.problem"), QPointF(0, 0))
    section.add_node(node(window, "tests.basic.problem"), QPointF(0, 200))
    section.add_node(node(window, "tests.basic.problem"), QPointF(0, 400))
    section.scene.select_keys(["problem_2"])
    section.inspector._set_param("how", "library")
    section.scene.select_keys(["problem_3"])
    section.inspector._set_param("how", "headline")
    assert section.run()
    settle(qtbot, window)
    # the banner names the node and offers the way to the explanation
    assert "did not finish" in section.banner.full
    assert section.banner.action.isVisible()
    section.banner.action.click()
    assert section.scene.selected_keys() == ["problem"]
    assert section.inspector.tabs.currentWidget() is section.inspector.receipt
    receipt = section.inspector.receipt.toPlainText()
    for words in (
        "What happened",
        "The series has 46 windows.",
        "Why",
        "What to do",
        "Lower Longest lag fitted below 11 h.",
    ):
        assert words in receipt
    assert "Traceback" not in receipt
    # a fault of the node is said to be one; the details open on demand
    section.scene.select_keys(["problem_2"])
    receipt = section.inspector.receipt.toPlainText()
    assert "A fault in the node, not your error" in receipt
    assert "Show the technical details" in receipt
    dialog = section.inspector.show_details()
    assert dialog is not None
    text = dialog.findChild(QPlainTextEdit).toPlainText()  # type: ignore[union-attr]
    assert "Traceback" in text and "tests.basic.problem" in text
    dialog.close()
    # the result in one line, on the node and in the receipt
    status = section.scene.statuses["problem_3"]
    assert status.message == "42 things found"
    assert "42 things found" in section.scene.node_items["problem_3"].toolTip()
    section.scene.select_keys(["problem_3"])
    receipt = section.inspector.receipt.toPlainText()
    assert "Result" in receipt and "a line that is not the headline" in receipt
    # the log wraps to the panel: no preformatted block that widens it
    result = section.runs.last_result
    assert result is not None
    page = receipt_page(window.themes.theme, result.outcomes["problem_3"], None, None)
    assert "<pre" not in page.text()
    # the footer keeps the state and shows the result under it
    item = section.scene.node_items["problem_3"]
    assert item.state_words() == "Done"
    assert item.result_lines == ["42 things found"]
    assert item.footer_height == FOOTER + RESULT_LINE + 6  # one line more
    # a failed node says so, with what went wrong under it
    failed = section.scene.node_items["problem"]
    assert failed.state_words() == "Failed" and failed.result_lines


def test_a_cached_node_says_so_and_keeps_its_result(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    """Opened again, a node whose result is in the cache shows both."""
    section = window.patch
    section.add_node(node(window, "tests.basic.problem"), QPointF(0, 0))
    section.scene.select_keys(["problem"])
    section.inspector._set_param("how", "headline")
    assert section.run()
    settle(qtbot, window)
    section.runs.last_result = None  # as if the patch had just been opened
    section.scene.set_statuses({})
    section.probe()
    qtbot.waitUntil(lambda: section.scene.statuses.get("problem") is not None)
    qtbot.waitUntil(
        lambda: section.scene.statuses["problem"].state is State.CACHED, timeout=5000
    )
    item = section.scene.node_items["problem"]
    assert item.state_words() == "Cached"
    assert item.result_lines == ["42 things found"]
    # a change of setting: the result no longer holds, and the node says so
    section.inspector._set_param("how", "problem")
    qtbot.waitUntil(
        lambda: section.scene.statuses["problem"].state is State.STALE, timeout=5000
    )
    assert item.state_words() == "Needs running" and item.result_lines == []


def test_the_log_wraps_to_the_panel(window: MainWindow, qtbot: QtBot) -> None:
    """A long line of the log wraps: the panel never scrolls sideways."""
    page = Html(window.themes.theme)
    page.log(
        [
            "[info] " + "channel_0: moving median over 12 h removed; the baseline "
            "spans 6737 µV (1st to 99th percentile), and so on " * 3,
            "[warning] " + "x" * 300,
        ]
    )
    view = RichView(window.themes.theme)
    qtbot.addWidget(view)
    view.resize(300, 400)
    view.setHtml(page.text())
    view.show()
    qtbot.wait(50)
    assert view.horizontalScrollBar().maximum() == 0
    assert "warning" in view.toPlainText() and "[info]" not in view.toPlainText()


# --------------------------------------------- fixes after R4.2 (0041) --


def test_cancelling_an_import_stays_in_the_project(
    window: MainWindow, project: Path, monkeypatch: object
) -> None:
    monkeypatch.setattr(  # type: ignore[attr-defined]
        QFileDialog, "getExistingDirectory", lambda *a, **k: ""
    )
    window.show_section("project")
    window.project.import_requested()
    assert window.stack.currentWidget() is window.project
    window.project.import_csv_requested()
    assert window.stack.currentWidget() is window.project
    window._import()
    assert window.stack.currentWidget() is window.project


def test_a_viewer_page_that_does_not_fit_scrolls(
    window: MainWindow, project: Path
) -> None:
    section = window.patch
    key = section.add_node(passive.VIEWER_DECLARATION, QPointF(0, 0))
    assert key is not None
    item = section.scene.node_items[key]
    assert isinstance(item, ViewerItem)
    item.shown = Shown("page", html="".join(f"<p>line {k}</p>" for k in range(80)))
    item._lay_out()
    assert item.overflow() > 0
    item.scroll_to(1e9)
    assert item.scroll_y == item.overflow()  # never past the end
    handle = item.scroll_handle()
    assert handle.bottom() <= item.scroll_track().bottom() + 0.5
    item.scroll_to(-50)
    assert item.scroll_y == 0.0
    item.shown = Shown("page", html="<p>short</p>")
    item._lay_out()
    assert item.overflow() == 0 and item.scroll_y == 0.0


def test_the_preview_opened_after_a_run_shows_the_result(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    section = window.patch
    build_sum(window)
    panel = section.panels.panels["preview"]
    panel.close_panel()
    section.scene.select_keys(["add"])
    assert section.run()
    settle(qtbot, window)
    section.preview.show_folder(None, "add")  # as if it had missed the run
    panel.open_panel()
    qtbot.wait(50)
    assert section.preview.pages.currentWidget() is not section.preview.empty


def test_the_nodes_below_keep_their_distance(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    section = window.patch
    section.add_node(node(window, "tests.basic.problem"), QPointF(0, 0))
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 200))
    section.add_node(node(window, "tests.basic.constant"), QPointF(600, 200))
    scene = section.scene
    scene.select_keys(["problem"])
    section.inspector._set_param("how", "headline")
    above, below, aside = (
        scene.node_items[k] for k in ("problem", "constant", "constant_2")
    )
    gap = below.y() - (above.y() + above.height)
    assert section.run()
    settle(qtbot, window)
    assert above.growth > 0
    assert below.y() - (above.y() + above.height) == gap  # moved down with it
    placed = section.document.patch.node("constant")
    beside = section.document.patch.node("constant_2")
    assert placed is not None and beside is not None
    assert aside.y() == beside.position[1]  # not under it: stays
    assert below.y() > placed.position[1]  # shown lower, kept where it was put
    # the result goes (a setting changed): the node below goes back up
    section.inspector._set_param("how", "problem")
    qtbot.waitUntil(lambda: above.growth == 0, timeout=5000)
    assert below.y() == placed.position[1]


def test_the_columns_of_tables_of_one_kind_line_up(window: MainWindow) -> None:
    text = grid(window.themes.theme, ["A", "B"], [["x", "y"]], widths=(30, 70))
    assert text.count('width="30%"') == 2 and text.count('width="70%"') == 2
    assert 'valign="top"' in text


def test_a_number_field_takes_the_wheel_only_once_chosen(
    window: MainWindow, qtbot: QtBot
) -> None:
    area = QScrollArea()
    qtbot.addWidget(area)
    spin = QDoubleSpinBox()
    spin.setValue(5.0)
    guarded(spin)
    area.setWidget(spin)
    area.show()
    assert "arrows" in spin.toolTip()
    wheel = QWheelEvent(
        QPointF(5, 5),
        QPointF(spin.mapToGlobal(QPoint(5, 5))),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(spin, wheel)
    assert spin.value() == 5.0  # not chosen: the page scrolls instead


def test_run_to_here_leaves_the_other_results_fresh(
    window: MainWindow, project: Path, qtbot: QtBot
) -> None:
    """Running one branch does not fade the viewer of another, already run."""
    section = window.patch
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 0))
    section.add_node(node(window, "tests.basic.constant"), QPointF(0, 300))
    viewer = section.add_node(passive.VIEWER_DECLARATION, QPointF(400, 0))
    assert viewer is not None
    section.document.apply(
        editing.add_link(
            section.document.patch,
            Link("constant", "value", viewer, passive.INPUT),
            window.node_index.lookup,
        ),
        "link",
    )
    assert section.run()
    settle(qtbot, window)
    item = section.scene.node_items[viewer]
    assert isinstance(item, ViewerItem) and not item.faded
    section.scene.select_keys(["constant_2"])
    height = section.banner.height()
    kinds: list[str] = []
    section.runs.node_event.connect(lambda _e: kinds.append(section.banner.kind))
    assert section.run_to_here()
    settle(qtbot, window)
    assert "info" in kinds  # it said the run was going on, in its place
    assert not item.faded
    assert section.banner.height() == height and "Run complete" in section.banner.full
