# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The inspector: the selected node's parameters, documentation and receipt.

The controls are generated from the node's declaration: a number gets a
field with its bounds and unit, a choice a list, a path a field with
*Browse…*. A changed value is one step of the history; *↺* puts the default
back. The receipt says where the latest result came from.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QCoreApplication, Qt, QTimer, Signal
from PySide6.QtGui import QFocusEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from trifola.engine import editing, passive
from trifola.engine.editing import COMMENT_LIMIT, EditError
from trifola.engine.patch import Patch, PatchNode
from trifola.gui import pages
from trifola.gui.node_index import NodeIndex
from trifola.gui.patch.document import PatchDocument
from trifola.gui.rich import RichView
from trifola.gui.theme import LIGHT, Theme
from trifola.gui.widgets import Banner, guarded, label
from trifola_sdk.declaration import Declaration, Param, coerce
from trifola_sdk.guardrails import RULES


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("Inspector", text)


class CompactSpinBox(QDoubleSpinBox):
    """A number field that shows 1 h, not 1.000000 h."""

    def textFromValue(self, value: float) -> str:  # noqa: N802 - Qt's name
        """The shortest text that gives the value back."""
        text = f"{value:.10f}".rstrip("0").rstrip(".")
        return text if text not in ("", "-0") else "0"

    def valueFromText(self, text: str) -> float:  # noqa: N802 - Qt's name
        """Read the number, ignoring the unit."""
        cleaned = text.replace(self.suffix(), "").strip().replace(",", ".")
        try:
            return float(cleaned)
        except ValueError:
            return self.value()


class ParamField(QWidget):
    """The control of one parameter, with its reset button."""

    edited = Signal(str, object)  # name, value
    reset = Signal(str)

    def __init__(
        self,
        param: Param,
        value: Any,
        is_default: bool,
        sessions: list[str] | None = None,
    ) -> None:
        super().__init__()
        self.param = param
        self.sessions = sessions or []
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        column.addLayout(row)
        self.control = self._control(param, value)
        row.addWidget(self.control, 1)
        self.back = QToolButton()
        self.back.setText("↺")
        self.back.setToolTip(
            tr("Back to the default: {value}").format(value=param.default)
        )
        self.back.setAccessibleName(
            tr("Reset {name}").format(name=param.label or param.name)
        )
        self.back.setEnabled(not is_default)
        self.back.clicked.connect(lambda: self.reset.emit(param.name))
        row.addWidget(self.back)
        # what the parameter decides, always in view, in a quiet line
        self.about = label(param.description, "caption", wrap=True)
        column.addWidget(self.about)  # in the layout first: never a window of its own
        self.about.setVisible(bool(param.description))
        if param.description:
            self.control.setToolTip(
                param.description
                + ("\n\n" + self.control.toolTip() if self.control.toolTip() else "")
            )

    def _catalogues(self, name: str, value: Any) -> QWidget:
        """All catalogues, yours only, or one received, by name."""
        from trifola.core import catalogue as catalogues
        from trifola.core.catalogue import CatalogueError

        combo = QComboBox()
        combo.addItem(tr("All: yours and those received"), "all")
        combo.addItem(tr("Yours only"), "mine")
        try:
            received = catalogues.received()
        except CatalogueError:
            received = []
        for found in received:
            combo.addItem(tr("{name} (received)").format(name=found.name), found.name)
        if value and combo.findData(value) < 0:
            combo.addItem(tr("{name} (not found)").format(name=value), value)
        combo.setCurrentIndex(max(0, combo.findData(value or "all")))
        combo.activated.connect(lambda i: self.edited.emit(name, combo.itemData(i)))
        guarded(combo)
        return combo

    def _control(self, param: Param, value: Any) -> QWidget:
        name = param.name
        if param.type == "bool":
            box = QCheckBox()
            box.setChecked(bool(value))
            box.toggled.connect(lambda on: self.edited.emit(name, on))
            return box
        if param.type == "session":
            sessions = QComboBox()
            sessions.setEditable(False)
            sessions.addItem(tr("Choose a session…"), "")
            for session in self.sessions:
                sessions.addItem(session, session)
            if value and sessions.findData(value) < 0:
                sessions.addItem(
                    tr("{name} (not in the project)").format(name=value), value
                )
            sessions.setCurrentIndex(max(0, sessions.findData(value or "")))
            sessions.activated.connect(
                lambda i: self.edited.emit(name, sessions.itemData(i))
            )
            return sessions
        if param.type == "catalogue":
            return self._catalogues(name, value)
        if param.type == "choice":
            combo = QComboBox()
            for choice in param.choices:
                combo.addItem(str(choice), choice)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            combo.activated.connect(lambda i: self.edited.emit(name, combo.itemData(i)))
            guarded(combo)
            return combo
        if param.type in ("float", "int"):
            spin: QDoubleSpinBox | QSpinBox
            if param.type == "int":
                spin = QSpinBox()
                spin.setRange(
                    int(param.minimum) if param.minimum is not None else -(2**31),
                    int(param.maximum) if param.maximum is not None else 2**31 - 1,
                )
            else:
                spin = CompactSpinBox()
                spin.setDecimals(10)
                spin.setRange(
                    param.minimum if param.minimum is not None else -1e12,
                    param.maximum if param.maximum is not None else 1e12,
                )
                spin.setStepType(QDoubleSpinBox.StepType.AdaptiveDecimalStepType)
            if param.unit:
                spin.setSuffix(f" {param.unit}")
            spin.setKeyboardTracking(False)
            if value is not None:
                spin.setValue(value)
            spin.valueChanged.connect(lambda v: self.edited.emit(name, v))
            guarded(spin)
            return spin
        line = QLineEdit("" if value is None else str(value))
        line.editingFinished.connect(lambda: self.edited.emit(name, line.text()))
        if param.type != "path":
            return line
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(line, 1)
        browse = QToolButton()
        browse.setText(tr("Browse…"))

        def choose() -> None:
            chosen = QFileDialog.getExistingDirectory(self, tr("Choose a folder"))
            if chosen:
                line.setText(chosen)
                self.edited.emit(name, chosen)

        browse.clicked.connect(choose)
        row.addWidget(browse)
        return holder


class Inspector(QWidget):
    """What the selection is, and how to change it."""

    renamed = Signal(str, str)  # old key, new key
    help_requested = Signal(str)  # a node's id: open its page of the manual

    def __init__(
        self,
        document: PatchDocument,
        node_index: NodeIndex,
        theme: Theme | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self.node_index = node_index
        self.theme = theme or LIGHT
        self.keys: list[str] = []
        self.frame: str | None = None
        self.receipt_source: Any = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)

        # nothing selected: the patch itself
        self.patch_page = QWidget()
        patch_layout = QVBoxLayout(self.patch_page)
        patch_layout.setContentsMargins(14, 12, 14, 12)
        patch_layout.addWidget(label(tr("Patch"), "heading"))
        form = QFormLayout()
        self.patch_name = QLineEdit()
        self.patch_name.editingFinished.connect(self._rename_patch)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2**31 - 1)
        self.seed.setKeyboardTracking(False)
        self.seed.setToolTip(tr("Every node that draws random numbers starts from it"))
        self.seed.valueChanged.connect(self._set_seed)
        guarded(self.seed)
        form.addRow(tr("Name"), self.patch_name)
        form.addRow(tr("Seed"), self.seed)
        patch_layout.addLayout(form)
        self.patch_summary = label("", "caption", wrap=True)
        patch_layout.addWidget(self.patch_summary)
        patch_layout.addWidget(
            label(
                tr(
                    "Select a node to see its parameters. Tab adds a node where the "
                    "pointer is, N a note; drag from a pin to another to link them."
                ),
                "muted",
                wrap=True,
            )
        )
        patch_layout.addStretch(1)
        self.pages.addWidget(self.patch_page)

        # several nodes
        self.many_page = QWidget()
        many = QVBoxLayout(self.many_page)
        many.setContentsMargins(14, 12, 14, 12)
        self.many_title = label("", "heading")
        many.addWidget(self.many_title)
        many.addWidget(
            label(
                tr("Move them together, copy them (Ctrl+C), or delete them (Delete)."),
                "muted",
                wrap=True,
            )
        )
        many.addStretch(1)
        self.pages.addWidget(self.many_page)

        # a frame
        self.frame_page = QWidget()
        frame_layout = QVBoxLayout(self.frame_page)
        frame_layout.setContentsMargins(14, 12, 14, 12)
        frame_layout.addWidget(label(tr("Comment frame"), "heading"))
        self.frame_title = QLineEdit()
        self.frame_title.setPlaceholderText(tr("What this part of the patch does"))
        self.frame_title.editingFinished.connect(self._retitle_frame)
        frame_layout.addWidget(self.frame_title)
        frame_layout.addWidget(
            label(
                tr("Moving the frame moves the nodes inside it."), "caption", wrap=True
            )
        )
        frame_layout.addStretch(1)
        self.pages.addWidget(self.frame_page)

        # a note
        self.note: str | None = None
        self.note_page = QWidget()
        note_layout = QVBoxLayout(self.note_page)
        note_layout.setContentsMargins(14, 12, 14, 12)
        note_layout.addWidget(label(tr("Note"), "heading"))
        self.note_text = NoteText()
        self.note_text.setPlaceholderText(tr("What a reader of this patch should know"))
        self.note_text.finished.connect(self._write_note)
        note_layout.addWidget(self.note_text, 1)
        note_layout.addWidget(
            label(
                tr(
                    "Light Markdown: **bold**, *italic*, lists with - or 1., "
                    "[links](https://…). Double-click the note to write in it on "
                    "the canvas; Ctrl+Return or a click elsewhere keeps the text, "
                    "Esc gives up."
                ),
                "caption",
                wrap=True,
            )
        )
        self.pages.addWidget(self.note_page)

        # one node
        self.node_page = QWidget()
        node_layout = QVBoxLayout(self.node_page)
        node_layout.setContentsMargins(14, 12, 14, 0)
        self.node_title = label("", "heading", wrap=True)
        self.node_id = label("", "caption", selectable=True)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        heading.addWidget(self.node_title, 1)
        self.help_button = QToolButton()
        self.help_button.setText("?")
        self.help_button.setObjectName("help")
        self.help_button.setToolTip(tr("This node in the manual"))
        self.help_button.setAccessibleName(tr("This node in the manual"))
        self.help_button.clicked.connect(self._ask_help)
        heading.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignTop)
        node_layout.addLayout(heading)
        node_layout.addWidget(self.node_id)
        self.banner = Banner()
        node_layout.addWidget(self.banner)
        self.tabs = QTabWidget()
        node_layout.addWidget(self.tabs, 1)

        params_scroll = QScrollArea()
        params_scroll.setWidgetResizable(True)
        params_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        params_holder = QWidget()
        self.params_layout = QVBoxLayout(params_holder)
        self.params_layout.setContentsMargins(2, 10, 2, 10)
        key_form = QFormLayout()
        self.comment = QLineEdit()
        self.comment.setMaxLength(COMMENT_LIMIT)
        self.comment.setPlaceholderText(tr("A short line shown above the node"))
        self.comment.setToolTip(
            tr("Also with a double-click on the line above the node, or Ctrl+Shift+M")
        )
        self.comment.editingFinished.connect(self._set_comment)
        key_form.addRow(tr("Comment"), self.comment)
        self.key_field = QLineEdit()
        self.key_field.setToolTip(
            tr("The node's name in this patch; it also sets the node's random seed")
        )
        self.key_field.editingFinished.connect(self._rename_node)
        key_form.addRow(tr("Key"), self.key_field)
        self.environment = QLineEdit()
        self.environment.setPlaceholderText(tr("the project's or the default"))
        self.environment.setToolTip(tr("A Python interpreter for this node only"))
        self.environment.editingFinished.connect(self._set_environment)
        key_form.addRow(tr("Python"), self.environment)
        self.params_layout.addLayout(key_form)
        self.form = QFormLayout()
        # the name of each parameter above its field, the field and what it
        # decides across the whole width of the panel
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        key_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.params_layout.addLayout(self.form)
        self.params_layout.addStretch(1)
        params_scroll.setWidget(params_holder)
        self.tabs.addTab(params_scroll, tr("Parameters"))

        self.docs = RichView(self.theme)
        self.tabs.addTab(self.docs, tr("Documentation"))
        self.receipt = RichView(self.theme)
        self.receipt.special.connect(self._receipt_link)
        self.tabs.addTab(self.receipt, tr("Receipt"))
        self.pages.addWidget(self.node_page)
        document.changed.connect(lambda _patch: self.refresh())
        self.refresh()

    # ------------------------------------------------------------ show --

    def show_selection(
        self, keys: list[str], frames: list[str], notes: list[str] | None = None
    ) -> None:
        """Follow the canvas's selection."""
        self.keys = keys
        self.frame = frames[0] if frames and not keys else None
        notes = notes or []
        self.note = notes[0] if notes and not keys and not frames else None
        self.refresh()

    def _ask_help(self) -> None:
        entry = self.node()
        if entry is not None:
            self.help_requested.emit(entry.node)

    def node(self) -> PatchNode | None:
        """The one node shown, if exactly one is selected."""
        if len(self.keys) != 1:
            return None
        return self.document.patch.node(self.keys[0])

    def refresh(self) -> None:
        """Show what is selected, as it is in the patch now."""
        patch = self.document.patch
        self.keys = [k for k in self.keys if patch.node(k) is not None]
        if self.frame is not None:
            frame = next((f for f in editing.frames(patch) if f.id == self.frame), None)
            if frame is not None:
                if not self.frame_title.hasFocus():
                    self.frame_title.setText(frame.title)
                self.pages.setCurrentWidget(self.frame_page)
                return
            self.frame = None
        if self.note is not None:
            note = next((n for n in editing.notes(patch) if n.id == self.note), None)
            if note is not None:
                if not self.note_text.hasFocus():
                    self.note_text.setPlainText(note.text)
                self.pages.setCurrentWidget(self.note_page)
                return
            self.note = None
        if not self.keys:
            self._show_patch(patch)
            return
        if len(self.keys) > 1:
            self.many_title.setText(tr("{n} nodes selected").format(n=len(self.keys)))
            self.pages.setCurrentWidget(self.many_page)
            return
        entry = patch.node(self.keys[0])
        assert entry is not None
        self._show_node(entry, self.node_index.lookup(entry))

    def _show_patch(self, patch: Patch) -> None:
        if not self.patch_name.hasFocus():
            self.patch_name.setText(patch.name)
        self.seed.blockSignals(True)
        self.seed.setValue(patch.seed)
        self.seed.blockSignals(False)
        self.patch_summary.setText(
            tr("{n} nodes, {k} links.").format(n=len(patch.nodes), k=len(patch.links))
        )
        self.pages.setCurrentWidget(self.patch_page)

    def _show_node(self, entry: PatchNode, declaration: Declaration | None) -> None:
        self.pages.setCurrentWidget(self.node_page)
        self.banner.hide()
        if not self.key_field.hasFocus():
            self.key_field.setText(entry.key)
        if not self.environment.hasFocus():
            self.environment.setText(entry.environment or "")
        if not self.comment.hasFocus():
            self.comment.setText(entry.comment)
        focused = self._focused_param()
        self._clear_form()
        self.help_button.setVisible(declaration is not None)
        if declaration is None:
            self.node_title.setText(tr("Not installed"))
            self.node_id.setText(f"{entry.node} {entry.version}")
            self.banner.show_message(self.node_index.note(entry), "problem")
            self.docs.show_page(
                pages.problem_page(
                    self.theme, tr("Not installed"), self.node_index.note(entry)
                )
            )
            return
        self.node_title.setText(declaration.name)
        self.node_id.setText(f"{declaration.id} · {declaration.version}")
        note = self.node_index.note(entry)
        if note:
            self.banner.show_message(note, "info")
        self.environment.setEnabled(not passive.is_passive(entry))
        if passive.is_passive(entry):
            self.banner.show_message(self._passive_words(entry), "info")
        for name, param in declaration.params.items():
            value = entry.params.get(name, param.default)
            field = ParamField(param, value, name not in entry.params, self._sessions())
            field.edited.connect(self._set_param)
            field.reset.connect(self._reset_param)
            text = param.label or name
            row_label = label(text)
            row_label.setToolTip(name)
            self.form.addRow(row_label, field)
        self._guardrails(entry, declaration)
        if focused:
            # the edited field was rebuilt: give the cursor back to its new copy
            QTimer.singleShot(0, self, lambda: self._focus_param(focused))
        unknown = sorted(set(entry.params) - set(declaration.params))
        if unknown:
            self.banner.show_message(
                tr(
                    "The patch sets parameters this node does not have: {names}."
                ).format(names=", ".join(unknown)),
                "problem",
            )
        self.docs.show_page(pages.node_page(self.theme, declaration))
        self.show_receipt(self.receipt_source)

    def _fields(self) -> list[ParamField]:
        found = []
        for i in range(self.form.count()):
            item = self.form.itemAt(i)
            widget = item.widget() if item is not None else None
            if isinstance(widget, ParamField):
                found.append(widget)
        return found

    def _focused_param(self) -> str:
        """The parameter whose field has the keyboard, if any."""
        focus = QApplication.focusWidget()
        for field in self._fields():
            if focus is not None and (focus is field or field.isAncestorOf(focus)):
                return field.param.name
        return ""

    def _focus_param(self, name: str) -> None:
        for field in self._fields():
            if field.param.name == name:
                target = field.control
                inner = target.findChild(QLineEdit)
                (inner or target).setFocus(Qt.FocusReason.OtherFocusReason)
                if isinstance(inner, QLineEdit):
                    inner.deselect()
                    inner.end(False)
                return

    def _clear_form(self) -> None:
        """Empty the parameter form without destroying a widget mid-signal.

        An edit in the form changes the patch, and the patch's change rebuilds
        the form while the edited widget is still emitting its signal (a spin
        box sends ``valueChanged`` from inside its own key handler). Deleting
        that widget there, as ``removeRow`` does, frees it under Qt's feet and
        the program dies. So the rows are taken out, their widgets silenced,
        hidden and handed to ``deleteLater``: Qt destroys them once control is
        back in the event loop, when nothing is using them any more.
        """
        while self.form.rowCount():
            row = self.form.takeRow(0)
            for item in (row.labelItem, row.fieldItem):
                widget = item.widget() if item is not None else None
                if widget is not None:
                    widget.blockSignals(True)
                    for child in widget.findChildren(QWidget):
                        child.blockSignals(True)
                    widget.hide()
                    widget.deleteLater()

    def _sessions(self) -> list[str]:
        folder = self.node_index.project
        if folder is None:
            return []
        try:
            from trifola.core.project import Project

            return [str(e["name"]) for e in Project.open(folder).sessions()]
        except Exception:  # a damaged project must not break the inspector
            return []

    def _guardrails(self, entry: PatchNode, declaration: Declaration) -> None:
        """The guardrails the node applies; a block can be overridden with a reason."""
        if not declaration.guardrails:
            return
        heading = label(tr("Guardrails"), "subheading")
        self.form.addRow(heading)
        overridden = self.document.patch.overrides_of(entry.key)
        for rule_id in declaration.guardrails:
            found = RULES.get(rule_id)
            if found is None:
                continue
            title = label(f"{found.title} · {tr(found.grade)}", "caption", wrap=True)
            title.setToolTip(found.why)
            if found.grade != "block":
                self.form.addRow(title)
                continue
            reason = QLineEdit(overridden.get(rule_id, ""))
            reason.setPlaceholderText(tr("Respected. To override, write why"))
            reason.setToolTip(found.why)
            reason.setAccessibleName(
                tr("Reason to override {rule}").format(rule=found.title)
            )
            reason.editingFinished.connect(
                lambda r=rule_id, field=reason: self._set_override(r, field.text())
            )
            self.form.addRow(title)
            self.form.addRow(reason)

    def _set_override(self, rule_id: str, reason: str) -> None:
        entry = self.node()
        if entry is None:
            return
        key = entry.key
        if reason.strip() == entry_reason(self.document.patch, key, rule_id):
            return
        if reason.strip():
            self._apply(
                lambda p: editing.set_override(p, key, rule_id, reason),
                tr("Override {rule} on {key}").format(rule=rule_id, key=key),
            )
        else:
            self._apply(
                lambda p: editing.clear_override(p, key, rule_id),
                tr("Respect {rule} on {key}").format(rule=rule_id, key=key),
            )

    def _receipt_link(self, what: str) -> None:
        if what == "details":
            self.show_details()

    def show_details(self) -> QDialog | None:
        """The technical details of the selected node's failure, to copy."""
        entry = self.node()
        source = self.receipt_source
        if entry is None or source is None or not callable(source):
            return None
        outcome = source(entry.key)[0]
        if outcome is None or not outcome.traceback:
            return None
        text = "\n".join(
            [
                f"node: {outcome.node_id} {outcome.version} ({outcome.key})",
                f"what: {outcome.error}",
                *([f"why: {outcome.why}"] if outcome.why else []),
                *([f"python: {outcome.python}"] if outcome.python else []),
                "",
                outcome.traceback.rstrip(),
            ]
        )
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Technical details: {key}").format(key=outcome.key))
        layout = QVBoxLayout(dialog)
        layout.addWidget(
            label(
                tr(
                    "For whoever maintains the node: copy all of it into the "
                    "message where you report the problem."
                ),
                "caption",
                wrap=True,
            )
        )
        view = QPlainTextEdit(text)
        view.setReadOnly(True)
        view.setMinimumSize(640, 360)
        layout.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy = buttons.addButton(tr("Copy"), QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.setModal(False)
        dialog.show()
        return dialog

    def show_receipt(self, source: Any) -> None:
        """Show where the selected node's latest result comes from."""
        self.receipt_source = source
        entry = self.node()
        if entry is None or source is None or not callable(source):
            self.receipt.show_page(pages.receipt_page(self.theme, None, None, None))
            return
        outcome, planned, folder = source(entry.key)
        self.receipt.show_page(pages.receipt_page(self.theme, outcome, planned, folder))

    def set_theme(self, theme: Theme) -> None:
        """Redraw the documentation and the receipt in another theme."""
        self.theme = theme
        self.docs.set_theme(theme)
        self.receipt.set_theme(theme)
        self.refresh()

    # ---------------------------------------------------------- change --

    def _apply(self, change: Any, text: str, merge: str = "") -> None:
        try:
            patch = change(self.document.patch)
        except (EditError, ValueError) as problem:
            self.banner.show_message(str(problem).capitalize() + ".", "caution")
            return
        self.document.apply(patch, text, merge)

    def _set_param(self, name: str, value: Any) -> None:
        entry = self.node()
        if entry is None:
            return
        declaration = self.node_index.lookup(entry)
        if declaration is not None and name in declaration.params:
            try:
                value = coerce(declaration.params[name], value, entry.key)
            except ValueError as problem:
                self.banner.show_message(str(problem).capitalize() + ".", "caution")
                return
        key = entry.key
        param = declaration.params.get(name) if declaration is not None else None
        filled = dict(param.fills.get(value, {})) if param is not None else {}
        if filled:
            # a preset: the parameters it names are set with it, in one step
            changes = {name: value, **filled}
            self._apply(
                lambda p: editing.set_params(p, key, changes),
                tr("Preset {value} on {key}").format(value=value, key=key),
            )
            return
        self._apply(
            lambda p: editing.set_param(p, key, name, value),
            tr("Set {key}.{name}").format(key=key, name=name),
            merge=f"param:{key}.{name}",
        )

    def _reset_param(self, name: str) -> None:
        entry = self.node()
        if entry is not None:
            key = entry.key
            self._apply(
                lambda p: editing.reset_param(p, key, name),
                tr("Reset {key}.{name}").format(key=key, name=name),
            )

    def _rename_node(self) -> None:
        entry = self.node()
        new = self.key_field.text().strip()
        if entry is None or new == entry.key:
            return
        old = entry.key
        self._apply(
            lambda p: editing.rename_node(p, old, new),
            tr("Rename {old} to {new}").format(old=old, new=new),
        )
        if self.document.patch.node(old) is None:
            self.keys = [new]
            self.renamed.emit(old, new)
        else:
            self.key_field.setText(old)

    def _passive_words(self, entry: PatchNode) -> str:
        """What a router or a viewer is doing in the patch, in words."""
        patch = self.document.patch
        link = passive.feeding(patch, entry.key)
        start = passive.origin(patch, link.source, link.source_pin) if link else None
        kind = passive.carried(patch, entry.key, "out_1", self.node_index.lookup)
        if link is not None and passive.is_viewer(entry):
            kind = passive.carried(
                patch, link.source, link.source_pin, self.node_index.lookup
            )
        if passive.is_router(entry):
            if start is None:
                return tr(
                    "Computes nothing. Link an output to its input: each of its "
                    "outputs then carries it."
                )
            ends = passive.ends(patch, entry.key)
            return tr(
                "Computes nothing: carries the {kind} of {node}.{pin} to {n} "
                "input(s). Deleting it keeps those links, joined."
            ).format(kind=kind, node=start[0], pin=start[1], n=len(ends))
        if start is None:
            return tr("Computes nothing. Link a result to its input to see it here.")
        return tr(
            "Computes nothing: shows the {kind} of {node}.{pin} after each run. "
            "Double-click it to open the full Preview."
        ).format(kind=kind, node=start[0], pin=start[1])

    def _set_comment(self) -> None:
        entry = self.node()
        if entry is None:
            return
        key, text = entry.key, self.comment.text()
        if " ".join(text.split()) != entry.comment:
            self._apply(
                lambda p: editing.set_comment(p, key, text),
                tr("Comment {key}").format(key=key),
            )

    def _write_note(self) -> None:
        note_id = self.note
        if note_id is None:
            return
        text = self.note_text.toPlainText()
        current = next(
            (n for n in editing.notes(self.document.patch) if n.id == note_id), None
        )
        if current is not None and current.text != text:
            self._apply(
                lambda p: editing.change_note(p, note_id, text=text),
                tr("Write in a note"),
            )

    def _set_environment(self) -> None:
        entry = self.node()
        if entry is not None:
            key, python = entry.key, self.environment.text().strip() or None
            self._apply(
                lambda p: editing.set_environment(p, key, python),
                tr("Interpreter of {key}").format(key=key),
            )

    def _rename_patch(self) -> None:
        name = self.patch_name.text().strip()
        if name and name != self.document.patch.name:
            from dataclasses import replace

            self._apply(lambda p: replace(p, name=name), tr("Rename patch"))

    def _set_seed(self, seed: int) -> None:
        from dataclasses import replace

        self._apply(lambda p: replace(p, seed=seed), tr("Set seed"), merge="seed")

    def _retitle_frame(self) -> None:
        if self.frame is not None:
            frame_id, title = self.frame, self.frame_title.text()
            self._apply(
                lambda p: editing.change_frame(p, frame_id, title=title),
                tr("Rename frame"),
            )


class NoteText(QPlainTextEdit):
    """The text of a note in the Inspector; kept when the focus leaves it."""

    finished = Signal()

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt's name
        """Leaving the field keeps what was written."""
        super().focusOutEvent(event)
        self.finished.emit()


def entry_reason(patch: Patch, key: str, rule_id: str) -> str:
    """The reason a guardrail is overridden on a node ("" if respected)."""
    return patch.overrides_of(key).get(rule_id, "")
