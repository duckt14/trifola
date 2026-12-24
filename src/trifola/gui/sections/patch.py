# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Patch: build analyses from nodes, run them, look at what they produce.

The canvas in the middle, the inspector on the right, the preview under the
canvas. *Run* runs the whole patch, *Run to here* only what the selected node
needs, *Stop* asks the running nodes to end. With *Auto-run* on, every change
runs again what it made stale; the cache makes that cheap.

The open patch is saved by itself every 30 seconds, and before every run, in
``patches/.recovery/``; after a crash the section offers to bring it back.
"""

from __future__ import annotations

import contextlib
import json
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    QPointF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from trifola.engine import editing, passive
from trifola.engine.editing import EditError
from trifola.engine.patch import Link, Patch, PatchError
from trifola.engine.reports import Exported
from trifola.engine.runner import NodeEvent, RunResult, State
from trifola.gui.node_index import NodeIndex
from trifola.gui.panels import Panel, PanelGroup
from trifola.gui.patch import gallery
from trifola.gui.patch.document import PatchDocument
from trifola.gui.patch.gallery import TemplateGallery
from trifola.gui.patch.inspector import Inspector
from trifola.gui.patch.notes import COMMENT_GAP, COMMENT_HEIGHT, NOTE_SIZE
from trifola.gui.patch.prefs import EditorPrefs, EditorSettings
from trifola.gui.patch.preview import Preview
from trifola.gui.patch.runs import RunController
from trifola.gui.patch.scene import (
    NODE_WIDTH,
    NodeStatus,
    PatchScene,
    PinItem,
    first_compatible,
)
from trifola.gui.patch.view import NodeSearch, PatchView
from trifola.gui.state import AppState
from trifola.gui.theme import Theme, ThemeManager
from trifola.gui.widgets import ElidedLabel, StatusStrip, button, label
from trifola_sdk.declaration import Declaration

AUTOSAVE_MS = 30_000
PROBE_DELAY_MS = 500
GROUP_GAP = 18
"""Room between groups of buttons in the bar, more than inside a group."""
RECOVERY = ".recovery"


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("PatchSection", text)


def patch_file_name(name: str) -> str:
    """A file name for a patch called ``name``."""
    cleaned = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.strip())
    return (cleaned or "patch") + ".json"


class FrameDialog(QDialog):
    """The title of a comment frame, and the text that explains its step."""

    def __init__(self, title: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Comment frame"))
        layout = QVBoxLayout(self)
        layout.addWidget(label(tr("Title"), "label"))
        self.title = QLineEdit(title)
        layout.addWidget(self.title)
        layout.addWidget(label(tr("What this step does, and why"), "label"))
        self.text = QPlainTextEdit(text)
        self.text.setMinimumHeight(110)
        layout.addWidget(self.text)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(460, 280)

    def values(self) -> tuple[str, str]:
        """The title and the text, as written."""
        return self.title.text().strip(), self.text.toPlainText().strip()


class PatchSection(QWidget):
    """The node editor and its runs."""

    status_message = Signal(str)

    def __init__(
        self,
        state: AppState,
        node_index: NodeIndex,
        themes: ThemeManager,
        parent: QWidget | None = None,
        editor: EditorSettings | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.node_index = node_index
        self.themes = themes
        self.editor = editor if editor is not None else EditorSettings(self)
        self.document = PatchDocument(self)
        self.runs = RunController(self)
        self.auto_pending = False
        self.recovery_offer: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 10, 16, 8)
        bar.setSpacing(6)
        # the patch's name gives up its room first when the window is narrow
        # cut in the middle, so that the mark of unsaved changes stays seen
        self.title = ElidedLabel(
            natural=True, least=80, mode=Qt.TextElideMode.ElideMiddle
        )
        self.title.setObjectName("title")
        bar.addWidget(self.title)
        bar.addSpacing(GROUP_GAP)
        bar.addWidget(button(tr("New"), clicked=self.new_patch))
        bar.addWidget(button(tr("Open…"), clicked=self.choose_open))
        self.bundled = button(tr("From a template…"), clicked=self.open_gallery)
        self.bundled.setToolTip(
            tr("Start from a patch that answers one question, step by step")
        )
        bar.addWidget(self.bundled)
        bar.addWidget(button(tr("Save"), clicked=self.save))
        bar.addStretch(1)
        self.add = button(tr("Add node…"), clicked=lambda: self.open_search(None))
        self.add.setToolTip(tr("Search the nodes (Tab)"))
        bar.addWidget(self.add)
        bar.addSpacing(GROUP_GAP)
        self.run_button = button(tr("Run"), primary=True, clicked=self.run)
        self.run_button.setToolTip(tr("Run the whole patch (Ctrl+R)"))
        self.here_button = button(tr("Run to here"), clicked=self.run_to_here)
        self.here_button.setToolTip(
            tr("Run only what the selected node needs (Ctrl+Shift+R)")
        )
        self.stop_button = button(tr("Stop"), clicked=self.stop)
        self.stop_button.setToolTip(tr("Ask the running nodes to end (Ctrl+.)"))
        self.stop_button.setEnabled(False)
        self.auto = QCheckBox(tr("Auto-run"))
        self.auto.setToolTip(tr("Run again after every change"))
        for widget in (self.run_button, self.here_button, self.stop_button, self.auto):
            bar.addWidget(widget)
        bar.addSpacing(GROUP_GAP)
        self.zoom_label = label("100%", "caption")
        self.zoom_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        # as wide as the widest it can say, so that zooming never moves the row
        self.zoom_label.setFixedWidth(
            self.zoom_label.fontMetrics().horizontalAdvance("400%") + 6
        )
        arrange = button(tr("Arrange"), clicked=self.arrange)
        arrange.setToolTip(tr("Lay the nodes out in columns along the links (Ctrl+L)"))
        bar.addWidget(arrange)
        bar.addWidget(button(tr("Fit"), clicked=lambda: self.view.fit()))
        bar.addWidget(self.zoom_label)
        layout.addLayout(bar)
        banner_box = QVBoxLayout()
        banner_box.setContentsMargins(16, 0, 16, 6)
        # one line, always there and always the same height: what is going
        # on is said in it, and the canvas under it never moves
        self.banner = StatusStrip(
            tr(
                "Ready. Run runs the whole patch; Run to here, what the selected "
                "node needs."
            )
        )
        banner_box.addWidget(self.banner)
        self.cannot_run: list[str] = []  # why the patch cannot be planned, if so
        layout.addLayout(banner_box)

        self.scene = PatchScene(
            self.document,
            node_index,
            themes.theme,
            themes.family,
            self,
            prefs=self.editor.prefs,
        )
        self.view = PatchView(self.scene, themes.theme)
        self.preview = Preview(themes.theme)
        self.inspector = Inspector(self.document, node_index, themes.theme)
        self.inspector.setMinimumWidth(300)
        self.search = NodeSearch(node_index, self)
        self.panels = PanelGroup("patch", self, themes.theme)
        preview_panel = Panel(
            self.panels, "preview", tr("Preview"), self.preview, header=False
        )
        self.preview.head.addWidget(preview_panel.controls)
        inspector_panel = Panel(
            self.panels, "inspector", tr("Inspector"), self.inspector
        )
        left = QSplitter(Qt.Orientation.Vertical)
        left.addWidget(self.view)
        left.addWidget(preview_panel)
        left.setStretchFactor(0, 3)
        left.setStretchFactor(1, 1)
        left.setSizes([560, 220])
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(inspector_panel)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 340])
        self.panels.splitter("canvas", left)
        self.panels.splitter("main", split)
        self.panels.ready()
        layout.addWidget(split, 1)

        self.search_target: QPointF = QPointF(0, 0)
        self.search_pin: PinItem | None = None
        self.probe_timer = QTimer(self)
        self.probe_timer.setSingleShot(True)
        self.probe_timer.setInterval(PROBE_DELAY_MS)
        self.probe_timer.timeout.connect(self.probe)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setInterval(AUTOSAVE_MS)
        self.autosave_timer.timeout.connect(self.autosave)
        self.autosave_timer.start()

        self.document.changed.connect(self._patch_changed)
        self.document.file_changed.connect(self._show_title)
        self.scene.selectionChanged.connect(self._selection_changed)
        # a result that came while the preview was folded shows when it opens
        self.preview.shown.connect(self._selection_changed)
        self.scene.refused.connect(lambda why: self.banner.show_message(why, "caution"))
        self.scene.search_requested.connect(self._search_from_pin)
        self.scene.frame_rename_requested.connect(self._rename_frame)
        self.scene.node_opened.connect(self._node_opened)
        self.scene.warnings_requested.connect(self._show_warnings)
        self.view.search_wanted.connect(self.open_search)
        self.view.note_wanted.connect(lambda at: self.add_note(at))
        self.view.delete_wanted.connect(self.scene.delete_selection)
        self.view.zoom_changed.connect(
            lambda z: self.zoom_label.setText(f"{z * 100:.0f}%")
        )
        self.search.chosen.connect(self._chosen)
        self.runs.planned.connect(self._planned)
        self.runs.states.connect(self._states)
        self.runs.node_event.connect(self._event)
        self.runs.started.connect(self._started)
        self.runs.finished.connect(self._finished)
        self.runs.failed.connect(self._failed)
        self.runs.busy_changed.connect(self._busy)
        self.inspector.show_receipt(self._receipt)
        self.inspector.renamed.connect(lambda _old, new: self.scene.select_keys([new]))
        node_index.changed.connect(self._nodes_changed)
        state.project_changed.connect(self._project_changed)
        themes.changed.connect(self._theme_changed)
        self.editor.changed.connect(self._prefs_changed)
        self._project_changed()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    # ------------------------------------------------------------- keys --

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        """In this section Tab always opens the node search.

        Whatever has the focus (a button just clicked, a box of the
        inspector), except a field being written in; the canvas handles Tab
        itself. Ctrl+Tab and Ctrl+Shift+Tab move the focus from one control to
        the next instead, for whoever works with the keyboard alone.
        """
        if event.type() != QEvent.Type.KeyPress or not isinstance(event, QKeyEvent):
            return False
        key = event.key()
        if key not in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) or not self.isVisible():
            return False
        focus = QApplication.focusWidget()
        if focus is None or not (focus is self or self.isAncestorOf(focus)):
            return False
        if watched is not focus:
            return False
        control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if control:
            backwards = key == Qt.Key.Key_Backtab or bool(
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            )
            self._move_focus(focus, not backwards)
            return True
        if key != Qt.Key.Key_Tab or event.modifiers():
            return False
        if focus is self.view or self.view.isAncestorOf(focus):
            return False  # the canvas opens the search itself (or a note is written)
        if self._writes_text(focus):
            return False
        self.open_search(self.view.pointer_scene_position())
        return True

    @staticmethod
    def _writes_text(widget: QWidget) -> bool:
        """A field that takes typing, where Tab must stay the field's own."""
        if isinstance(
            widget, QLineEdit | QTextEdit | QPlainTextEdit | QAbstractSpinBox
        ):
            return True
        return isinstance(widget, QComboBox) and widget.isEditable()

    def _move_focus(self, start: QWidget, forwards: bool) -> None:
        """Give the focus to the next (or previous) control that takes it."""
        widget: QWidget | None = start
        for _ in range(500):
            assert widget is not None
            widget = (
                widget.nextInFocusChain() if forwards else widget.previousInFocusChain()
            )
            if widget is None or widget is start:
                return
            if (
                widget.isVisible()
                and widget.isEnabled()
                and widget.focusPolicy() & Qt.FocusPolicy.TabFocus
                and self.window().isAncestorOf(widget)
            ):
                widget.setFocus(Qt.FocusReason.TabFocusReason)
                return

    # ---------------------------------------------------------- project --

    @property
    def patches_folder(self) -> Path | None:
        """The project's ``patches/`` folder."""
        project = self.state.project
        return project.folder / "patches" if project is not None else None

    def _project_changed(self) -> None:
        project = self.state.project
        if self.runs.busy:
            self.runs.stop()
            self.runs.wait(15)
        self.node_index.set_project(project.folder if project else None)
        self.runs.set_project(
            project.folder if project else None,
            project.manifest.get("environment") if project else None,
        )
        self.banner.idle()
        self.cannot_run = []
        self.setEnabled(project is not None)
        latest = self._latest_patch()
        if latest is not None:
            try:
                self.document.open(latest)
            except PatchError:
                self.document.replace(Patch("untitled", ()), None)
        else:
            self.document.replace(Patch("untitled", ()), None)
        self.scene.set_statuses({})
        self.preview.show_folder(None, "")
        self._offer_recovery()
        QTimer.singleShot(0, self.view, self.view.fit)

    def _latest_patch(self) -> Path | None:
        folder = self.patches_folder
        if folder is None or not folder.is_dir():
            return None
        found = sorted(
            folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        return found[0] if found else None

    # ------------------------------------------------------------ files --

    def _show_title(self) -> None:
        self.title.set_line(self.document.title)

    def confirm_discard(self) -> bool:
        """Whether unsaved changes may be dropped (asks if there are some)."""
        if not self.document.dirty:
            return True
        answer = QMessageBox.question(
            self,
            tr("Unsaved changes"),
            tr("The patch '{name}' has changes that are not saved. Save them?").format(
                name=self.document.patch.name
            ),
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        if answer == QMessageBox.StandardButton.Discard:
            self._drop_recovery()
            return True
        return False

    def new_patch(self) -> None:
        """Start an empty patch."""
        if self.confirm_discard():
            self.document.replace(Patch("untitled", ()), None)
            self.scene.set_statuses({})
            self.view.fit()

    def choose_open(self) -> None:
        """Ask for a patch file and open it."""
        if not self.confirm_discard():
            return
        start = str(self.patches_folder or Path.home())
        chosen, _ = QFileDialog.getOpenFileName(
            self, tr("Open a patch"), start, tr("TRIFOLA patches (*.json)")
        )
        if chosen:
            self.open_patch(Path(chosen))

    def open_patch(self, path: Path) -> bool:
        """Open a patch file; say so if it cannot be read."""
        try:
            self.document.open(path)
        except PatchError as problem:
            self.banner.show_message(str(problem), "problem")
            return False
        self.banner.idle()
        self.scene.set_statuses({})
        self.preview.show_folder(None, "")
        QTimer.singleShot(0, self.view, self.view.fit)
        return True

    def gallery(self) -> TemplateGallery | None:
        """The template gallery for the open project (None without one)."""
        project = self.state.project
        if project is None:
            return None
        try:
            sessions = gallery.session_roles(project)
            campaigns = gallery.campaign_roles(project, sessions)
        except (OSError, ValueError):
            sessions, campaigns = [], []
        found = gallery.templates(self.node_index.bundled())
        return TemplateGallery(found, sessions, self, campaigns)

    def open_gallery(self) -> None:
        """Choose a template and a session; open the patch filled in."""
        if not self.confirm_discard():
            return
        dialog = self.gallery()
        if dialog is None or dialog.exec() != QDialog.DialogCode.Accepted:
            return
        patch, chosen = dialog.patch(), dialog.chosen
        if patch is not None and chosen is not None:
            self.open_bundled(chosen.path, patch, ask=False)

    def open_bundled(
        self, source: Path, patch: Patch | None = None, ask: bool = True
    ) -> bool:
        """Copy a bundled patch into the project and open the copy.

        ``patch``, made from the bundled one (a template filled in), is what
        is copied when given; ``ask`` is False when unsaved changes were
        already dealt with.
        """
        folder = self.patches_folder
        if folder is None or (ask and not self.confirm_discard()):
            return False
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / source.name
        number = 2
        while target.exists():
            target = folder / f"{source.stem}_{number}.json"
            number += 1
        try:
            copy = patch or Patch.load(source)
            copy.save(target)
        except (PatchError, OSError) as problem:
            self.banner.show_message(str(problem), "problem")
            return False
        card = copy.view.get("template")
        name = card.get("title", source.stem) if isinstance(card, dict) else ""
        opened = self.open_patch(target)
        if opened:
            self.banner.show_message(
                tr(
                    "A copy of '{name}' is now in the project's patches: {file}."
                ).format(name=name or source.stem, file=target.name),
                "info",
            )
        return opened

    def save(self) -> bool:
        """Save the patch to its file, asking for a name the first time."""
        if self.document.path is None:
            return self.save_as()
        try:
            self._drop_recovery()
            self.document.save()
        except OSError as problem:
            self.banner.show_message(str(problem), "problem")
            return False
        self._drop_recovery()
        self.status_message.emit(tr("Saved {file}").format(file=self.document.path))
        return True

    def save_as(self, name: str | None = None) -> bool:
        """Save under another name, in the project's ``patches/``."""
        folder = self.patches_folder
        if folder is None:
            return False
        if name is None:
            name, ok = QInputDialog.getText(
                self,
                tr("Save patch"),
                tr("Name of the patch:"),
                text=self.document.patch.name,
            )
            if not ok or not name.strip():
                return False
        from dataclasses import replace

        if name != self.document.patch.name:
            self.document.apply(
                replace(self.document.patch, name=name), tr("Rename patch")
            )
        target = folder / patch_file_name(name)
        self._drop_recovery()
        try:
            self.document.save(target)
        except OSError as problem:
            self.banner.show_message(str(problem), "problem")
            return False
        self._drop_recovery()
        self.status_message.emit(tr("Saved {file}").format(file=target))
        return True

    # --------------------------------------------------------- recovery --

    def recovery_path(self) -> Path | None:
        """Where the open patch is saved by itself."""
        folder = self.patches_folder
        if folder is None:
            return None
        stem = self.document.path.stem if self.document.path else "untitled"
        return folder / RECOVERY / f"{stem}.json"

    def autosave(self) -> Path | None:
        """Save the patch aside if it has unsaved changes."""
        target = self.recovery_path()
        if target is None or not self.document.dirty:
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        document = self.document.patch.to_json()
        document["recovery"] = {
            "file": str(self.document.path) if self.document.path else None,
            "saved_at": time.time(),
        }
        temporary = target.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(document, indent=1, ensure_ascii=False), "utf-8"
        )
        temporary.replace(target)
        return target

    def _drop_recovery(self) -> None:
        target = self.recovery_path()
        if target is not None and target.is_file():
            target.unlink()

    def _offer_recovery(self) -> None:
        folder = self.patches_folder
        if folder is None or not (folder / RECOVERY).is_dir():
            return
        found = sorted(
            (folder / RECOVERY).glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not found:
            return
        self.recovery_offer = found[0]
        when = time.strftime("%d %b %Y %H:%M", time.localtime(found[0].stat().st_mtime))
        self.banner.show_message(
            tr(
                "Changes to '{name}' saved by themselves on {when} were never saved by "
                "you."
            ).format(name=found[0].stem, when=when),
            "caution",
            tr("Bring them back"),
            self.restore_recovery,
        )

    def restore_recovery(self) -> bool:
        """Open the patch saved aside, as unsaved changes of its file."""
        source = self.recovery_offer
        if source is None:
            return False
        try:
            document = json.loads(source.read_text("utf-8"))
            meta = document.pop("recovery", {}) or {}
            patch = Patch.from_json(document)
        except (OSError, json.JSONDecodeError, PatchError) as problem:
            self.banner.show_message(str(problem), "problem")
            return False
        original = Path(meta["file"]) if meta.get("file") else None
        if original is not None and original.is_file():
            self.document.open(original)
        else:
            self.document.replace(Patch(patch.name, ()), original)
        self.document.apply(patch, tr("Bring back unsaved changes"))
        self.recovery_offer = None
        self.banner.show_message(
            tr("Unsaved changes brought back: save the patch to keep them."), "good"
        )
        return True

    # ------------------------------------------------------------ edits --

    def _patch_changed(self, _patch: Patch) -> None:
        self._show_title()
        self.inspector.refresh()
        self.auto_pending = self.auto.isChecked()
        self.probe_timer.start()

    def _nodes_changed(self) -> None:
        self.scene.sync(self.document.patch)
        self.inspector.refresh()
        self.probe_timer.start()

    def probe(self) -> None:
        """Check the patch in the background: problems, cached or stale."""
        self.runs.probe(self.document.patch, self.node_index.registry)

    def open_search(self, at: QPointF | None) -> None:
        """Open the node search; the node lands at ``at`` (or the view's centre)."""
        if at is None:
            at = self.view.mapToScene(self.view.viewport().rect().center())
        self.search_target = at
        self.search_pin = None
        where = self.view.mapToGlobal(self.view.mapFromScene(at))
        self.search.open_at(QPointF(where))

    def _search_from_pin(self, at: QPointF, pin: PinItem) -> None:
        self.search_target = at
        self.search_pin = pin
        where = self.view.mapToGlobal(self.view.mapFromScene(at))
        self.search.open_at(QPointF(where), (pin.pin.type, pin.output))

    def _chosen(self, declaration: Declaration) -> None:
        self.add_node(declaration, self.search_target, self.search_pin)

    def add_node(
        self,
        declaration: Declaration,
        at: QPointF | None = None,
        pin: PinItem | None = None,
    ) -> str | None:
        """Add a node (linked to ``pin`` if given); returns its key."""
        if at is None:
            at = self.view.mapToScene(self.view.viewport().rect().center())
        place = self.scene.prefs.place
        x = place(at.x() - (0 if pin is None or pin.output else NODE_WIDTH))
        position = (x, place(at.y() - 20))
        patch, key = editing.add_node(self.document.patch, declaration, position)
        if pin is not None:
            other = first_compatible(declaration, pin.pin.type, want_input=pin.output)
            if other is not None:
                link = (
                    Link(pin.key, pin.name, key, other)
                    if pin.output
                    else Link(key, other, pin.key, pin.name)
                )
                with contextlib.suppress(EditError):
                    patch = editing.add_link(patch, link, self.node_index.lookup)
        self.document.apply(patch, tr("Add {name}").format(name=declaration.name))
        self.scene.select_keys([key])
        self.view.setFocus()
        return key

    def _rename_frame(self, frame_id: str) -> None:
        frame = next(
            (f for f in editing.frames(self.document.patch) if f.id == frame_id), None
        )
        if frame is None:
            return
        dialog = FrameDialog(frame.title, frame.text, self)
        if dialog.exec():
            title, text = dialog.values()
            self.scene.edit(
                lambda p: editing.change_frame(p, frame_id, title=title, text=text),
                tr("Change frame"),
            )

    def arrange(self) -> None:
        """Lay the nodes out in columns along the links."""

        def height(node: Any) -> float:
            item = self.scene.node_items.get(node.key)
            return item.height if item is not None else 120.0

        def above(node: Any) -> float:
            return COMMENT_HEIGHT + COMMENT_GAP if node.comment else 0.0

        self.document.apply(
            editing.arrange(self.document.patch, height, NODE_WIDTH, above=above),
            tr("Arrange nodes"),
        )
        QTimer.singleShot(0, self.view, self.view.fit)

    def add_note(self, at: QPointF | None = None) -> str | None:
        """Put a note on the canvas and start writing in it.

        The note goes at ``at``, or in the middle of the view.
        """
        if self.state.project is None:
            return None
        if at is None:
            at = self.view.mapToScene(self.view.viewport().rect().center())
        place = self.scene.prefs.place
        rect = (place(at.x()), place(at.y()), *NOTE_SIZE)
        patch, note_id = editing.add_note(self.document.patch, "", rect)
        self.document.apply(patch, tr("Add note"))
        self.scene.clearSelection()
        item = self.scene.note_items.get(note_id)
        if item is not None:
            item.setSelected(True)
            self.view.setFocus()
            item.start_editing()
        return note_id

    def comment_selected(self) -> bool:
        """Write the comment of the one selected node, in place."""
        keys = self.scene.selected_keys()
        if len(keys) != 1:
            self.banner.show_message(tr("Select one node to comment on it."), "info")
            return False
        self.view.setFocus()
        return self.scene.start_comment(keys[0]) is not None

    def add_frame(self) -> str | None:
        """Put a comment frame around the selected nodes (or in the view)."""
        keys = self.scene.selected_keys()
        if keys:
            rects = [self.scene.node_items[k].outline() for k in keys]
            left = min(r.left() for r in rects) - 24
            top = min(r.top() for r in rects) - 40
            right = max(r.right() for r in rects) + 24
            bottom = max(r.bottom() for r in rects) + 24
        else:
            centre = self.view.mapToScene(self.view.viewport().rect().center())
            left, top, right, bottom = (
                centre.x() - 200,
                centre.y() - 120,
                centre.x() + 200,
                centre.y() + 120,
            )
        place = self.scene.prefs.place
        rect = (place(left), place(top), place(right - left), place(bottom - top))
        patch, frame_id = editing.add_frame(self.document.patch, tr("Comment"), rect)
        self.document.apply(patch, tr("Add frame"))
        return frame_id

    # -------------------------------------------------- clipboard, undo --

    def copy(self) -> bool:
        """Copy the selected nodes to the clipboard."""
        keys = self.scene.selected_keys()
        if not keys:
            return False
        fragment = editing.copy_fragment(self.document.patch, keys)
        QApplication.clipboard().setText(json.dumps(fragment, ensure_ascii=False))
        self.status_message.emit(tr("{n} node(s) copied").format(n=len(keys)))
        return True

    def cut(self) -> None:
        """Copy the selected nodes, then delete them."""
        if self.copy():
            self.scene.delete_selection()

    def paste(self) -> list[str]:
        """Paste nodes from the clipboard, a little offset."""
        try:
            fragment = json.loads(QApplication.clipboard().text())
            patch, keys = editing.paste_fragment(self.document.patch, fragment)
        except (json.JSONDecodeError, EditError) as problem:
            message = (
                str(problem)
                if isinstance(problem, EditError)
                else tr("the clipboard holds no TRIFOLA nodes")
            )
            self.banner.show_message(message.capitalize() + ".", "info")
            return []
        self.document.apply(patch, tr("Paste"))
        self.scene.select_keys(keys)
        return keys

    def duplicate(self) -> list[str]:
        """Copy and paste the selection in one go."""
        keys = self.scene.selected_keys()
        if not keys:
            return []
        fragment = editing.copy_fragment(self.document.patch, keys)
        patch, new = editing.paste_fragment(self.document.patch, fragment)
        self.document.apply(patch, tr("Duplicate"))
        self.scene.select_keys(new)
        return new

    def select_all(self) -> None:
        """Select every node."""
        self.scene.select_keys([n.key for n in self.document.patch.nodes])

    def undo(self) -> None:
        """Undo the last change."""
        self.document.undo.undo()

    def redo(self) -> None:
        """Redo the last change undone."""
        self.document.undo.redo()

    # ------------------------------------------------------------- runs --

    def run(self) -> bool:
        """Run the whole patch."""
        return self._run(None)

    def run_to_here(self) -> bool:
        """Run what the selected node needs."""
        keys = self.scene.selected_keys()
        if len(keys) != 1:
            self.banner.show_message(tr("Select one node to run up to it."), "info")
            return False
        return self._run(keys[0])

    def _run(self, target: str | None) -> bool:
        if not self.document.patch.nodes:
            self.banner.show_message(
                tr("The patch is empty: add a node first."), "info"
            )
            return False
        self.autosave()
        self.probe_timer.stop()  # the run plans the patch itself
        started = self.runs.run(self.document.patch, self.node_index.registry, target)
        if not started and self.runs.busy:
            self.banner.show_message(
                tr("A run is under way: wait for it, or stop it."), "info"
            )
        return started

    def stop(self) -> None:
        """Stop the run."""
        self.runs.stop()
        self.status_message.emit(tr("Stopping: the running nodes are asked to end…"))

    def _busy(self, busy: bool) -> None:
        self.run_button.setEnabled(not busy)
        self.here_button.setEnabled(not busy)
        self.stop_button.setEnabled(busy)

    def _result_of(self, key: str) -> tuple[Path | None, bool]:
        """A node's result folder, and whether it is that of the patch as it is."""
        fresh = self.runs.fresh_folder(key)
        if fresh is not None:
            return fresh, True
        return self.runs.output_folder(key), False

    def _refresh_viewers(self, stale: bool = False) -> None:
        if stale:  # the patch cannot be planned: whatever is shown is old
            self.scene.refresh_viewers(lambda k: (self.runs.output_folder(k), False))
        else:
            self.scene.refresh_viewers(self._result_of)

    def _node_opened(self, key: str) -> None:
        entry = self.document.patch.node(key)
        if passive.is_viewer(entry):
            self.panels.expand(self.panels.panels["preview"])
            return
        self.inspector.tabs.setCurrentIndex(0)

    def _planned(self, plan: Any, problems: list[str]) -> None:
        if problems:
            self._refresh_viewers(stale=True)
            self.cannot_run = list(problems)
            first = tr("The patch cannot run yet: {why}").format(why=problems[0])
            text = first + "".join(f"\n• {p}" for p in problems[1:12])
            self.banner.show_message(
                text,
                "caution",
                tr("See all {n}").format(n=len(problems)) if len(problems) > 1 else "",
                self._show_why_not,
            )
            self.auto_pending = False
            return
        if self.cannot_run:
            self.cannot_run = []
            if self.banner.kind == "caution":
                self.banner.idle()
        if self.auto_pending and not self.runs.busy and self.auto.isChecked():
            self.auto_pending = False
            self._run(None)

    def _show_why_not(self) -> None:
        """Every reason the patch cannot run yet, beside the strip."""
        QToolTip.showText(
            self.banner.action.mapToGlobal(self.banner.action.rect().bottomLeft()),
            "\n".join(f"• {p}" for p in self.cannot_run),
            self.banner.action,
        )

    def _states(self, states: dict[str, State]) -> None:
        if self.runs.busy:
            return
        # a node whose latest run made exactly this result keeps what that run
        # showed (Done, Warning, its warnings), rather than a plain Cached
        plan, result = self.runs.last_plan, self.runs.last_result
        shown: dict[str, NodeStatus] = {}
        for key, state in states.items():
            outcome = result.outcomes.get(key) if result is not None else None
            planned = plan.nodes.get(key) if plan is not None else None
            same = (
                outcome is not None
                and planned is not None
                and outcome.fingerprint == planned.fingerprint
                and key in self.scene.statuses
            )
            if same:
                shown[key] = self.scene.statuses[key]
            elif state is State.CACHED and key in self.runs.remembered:
                headline, warnings = self.runs.remembered[key]
                shown[key] = NodeStatus(state, None, "", warnings, headline)
            else:
                shown[key] = NodeStatus(state)
        self.scene.set_statuses(shown)
        self._refresh_viewers()
        self._selection_changed()

    def _started(self, plan: Any) -> None:
        self.running = list(plan.order)
        self._say_progress()
        self.scene.set_statuses(
            {**self.scene.statuses, **{k: NodeStatus(State.QUEUED) for k in plan.order}}
        )

    def _event(self, event: NodeEvent) -> None:
        previous = self.scene.statuses.get(event.key, NodeStatus())
        warnings = previous.warnings + (
            1 if event.state is State.WARNING and event.text else 0
        )
        self.scene.set_status(
            event.key,
            NodeStatus(event.state, event.fraction, event.phase, warnings),
        )
        if event.state in (State.DONE, State.CACHED, State.WARNING):
            self._refresh_viewers()
        self._say_progress()

    def _say_progress(self) -> None:
        """The strip while a run goes on: how far it has got."""
        keys = getattr(self, "running", [])
        ended = (State.DONE, State.CACHED, State.WARNING, State.FAILED, State.BLOCKED)
        done = sum(
            1 for k in keys if self.scene.statuses.get(k, NodeStatus()).state in ended
        )
        self.banner.show_message(
            tr("Running: {done} of {n} done…").format(done=done, n=len(keys))
            if len(keys) != 1
            else tr("Running {key}…").format(key=keys[0]),
            "info",
        )

    def _finished(self, result: RunResult, reports: list[Exported]) -> None:
        for key, outcome in result.outcomes.items():
            stopped = outcome.state in (State.FAILED, State.BLOCKED)
            self.scene.set_status(
                key,
                NodeStatus(
                    outcome.state,
                    None,
                    "",
                    len(outcome.warnings),
                    outcome.error if stopped else outcome.headline,
                ),
            )
        self._refresh_viewers()
        failed = [
            o
            for o in result.outcomes.values()
            if o.state in (State.FAILED, State.BLOCKED)
        ]
        seconds = (result.finished - result.started).total_seconds()
        if result.cancelled:
            self.banner.show_message(tr("The run was stopped."), "caution")
        elif failed:
            # the node that failed first, not the ones it blocked
            first = next((o for o in failed if o.state is State.FAILED), failed[0])
            if first.fault:
                words = tr(
                    "{key} stopped because of a fault in the node, not in your data "
                    "or settings."
                ).format(key=first.key)
            else:
                words = tr("{key} did not finish: {what}").format(
                    key=first.key, what=(first.error or first.state.value)[:300]
                )
            others = len(failed) - 1
            if others:
                words += " " + tr("{n} more node(s) did not run.").format(n=others)
            self.banner.show_message(
                words,
                "problem",
                tr("Why, and what to do"),
                lambda: self._show_receipt_of(first.key),
            )
        else:
            words = tr("Run complete in {s:.1f} s.").format(s=seconds)
            replaced = [r for r in reports if r.replaced is not None]
            if reports:
                words += " " + tr("{n} report(s) in Results.").format(n=len(reports))
            if replaced:
                words += " " + tr(
                    "Nothing changed since an earlier run: its result was replaced "
                    "rather than kept twice."
                )
            proposed = self.runs.last_proposals
            if proposed:
                words += " " + tr(
                    "{n} new proposal(s) for the motif catalogue, waiting for you."
                ).format(n=len(proposed))
                self.banner.show_message(
                    words,
                    "good",
                    tr("Open the motif catalogue"),
                    lambda: self.state.navigate.emit("catalogue"),
                )
            else:
                self.banner.show_message(words, "good")
        self.state.runs_changed.emit()
        if reports:
            self.state.results_changed.emit()
        self._selection_changed()

    def _failed(self, message: str, trace: str) -> None:
        self.banner.show_message(
            tr("The run could not start: {why}").format(why=message), "problem"
        )

    def _show_receipt_of(self, key: str) -> None:
        """Select a node and open its receipt, where its problem is explained."""
        self.scene.select_keys([key])
        self.inspector.tabs.setCurrentWidget(self.inspector.receipt)

    def _show_warnings(self, key: str) -> None:
        self.scene.select_keys([key])
        self.inspector.tabs.setCurrentIndex(2)

    # ------------------------------------------------------- selection --

    def _selection_changed(self) -> None:
        keys = self.scene.selected_keys()
        self.inspector.show_selection(
            keys, self.scene.selected_frames(), self.scene.selected_notes()
        )
        if len(keys) == 1:
            key, pin = keys[0], ""
            entry = self.document.patch.node(key)
            if passive.is_passive(entry):
                # a router or a viewer shows what passes through it
                patch = self.document.patch
                link = passive.feeding(patch, key)
                start = (
                    passive.origin(patch, link.source, link.source_pin)
                    if link
                    else None
                )
                if start is not None:
                    key, pin = start
                    entry = patch.node(key)
            declaration = self.node_index.lookup(entry) if entry is not None else None
            self.preview.show_folder(
                self.runs.output_folder(key) if entry is not None else None,
                key,
                declaration.name if declaration is not None else "",
                {
                    pin: spec.label or pin
                    for pin, spec in (
                        declaration.outputs.items() if declaration else ()
                    )
                },
            )
            if pin:
                self.preview.choose_pin(pin)
        else:
            self.preview.show_folder(None, "")
        self.inspector.show_receipt(self._receipt)

    def _receipt(self, key: str) -> tuple[Any, Any, Path | None]:
        plan = self.runs.last_plan
        planned = plan.nodes.get(key) if plan is not None else None
        return self.runs.outcome(key), planned, self.runs.output_folder(key)

    # ------------------------------------------------------------- theme --

    def _prefs_changed(self, prefs: EditorPrefs) -> None:
        self.scene.set_prefs(prefs)
        self.view.set_prefs(prefs)

    def _theme_changed(self, theme: Theme) -> None:
        self.panels.set_theme(theme)
        self.scene.set_theme(theme)
        self.inspector.set_theme(theme)
        self.view.set_theme(theme)
        self.preview.set_theme(theme)

    def shutdown(self) -> None:
        """Before the window closes: save aside, stop the run."""
        self.autosave()
        self.probe_timer.stop()
        self.autosave_timer.stop()
        self.runs.close()
