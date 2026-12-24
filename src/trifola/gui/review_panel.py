# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The review sheet of one recording, beside its picture (design, section 4).

Each field says who decided it: *auto*, with the evidence, or *manual*, with
the date and the reason. Uncertain fields are marked and must be looked at,
one by one, before the sheet can be confirmed. A correction after
confirmation opens a new version; *Revert* goes back to an earlier version
without deleting the history.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import QCoreApplication, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from trifola.core.checks import Role
from trifola.core.review import Field, Origin, ReviewError, ReviewSheet
from trifola.gui.widgets import Banner, Card, badge, button, guarded, label, restyle


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("ReviewPanel", text)


ROLE_LABELS: dict[Role, str] = {
    Role.LIVING_SPECIMEN: "Living specimen",
    Role.SHORTED_INPUT: "Shorted input",
    Role.INERT_SUBSTRATE: "Inert substrate",
    Role.KILLED_SPECIMEN: "Killed specimen",
    Role.ENVIRONMENT: "Environment",
    Role.OTHER: "Other",
}


def when(text: str | None) -> str:
    """An ISO time as local date and time."""
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text).astimezone().strftime("%d %b %Y, %H:%M")
    except ValueError:
        return text


def clock(t_unix: float) -> str:
    """A time of day for an excluded window."""
    return datetime.fromtimestamp(t_unix).strftime("%H:%M:%S")


class FieldCard(Card):
    """One field: its control, who decided it, and its *Accept* button."""

    accepted = Signal(str)

    def __init__(self, name: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.name = name
        top = QHBoxLayout()
        top.addWidget(label(title, "subheading"))
        top.addStretch(1)
        self.origin = badge("auto")
        top.addWidget(self.origin)
        self.body.addLayout(top)
        self.control_area = QVBoxLayout()
        self.body.addLayout(self.control_area)
        self.evidence = label("", "caption", wrap=True, selectable=True)
        self.body.addWidget(self.evidence)
        bottom = QHBoxLayout()
        self.pending = badge(tr("To look at"), "caution")
        self.accept = button(
            tr("Accept"), clicked=lambda: self.accepted.emit(self.name)
        )
        self.accept.setToolTip(tr("Keep this value: you have looked at it"))
        bottom.addWidget(self.pending)
        bottom.addStretch(1)
        bottom.addWidget(self.accept)
        self.body.addLayout(bottom)

    def show_field(self, field: Field, evidence: str = "") -> None:
        """Show who decided the field, and whether it still needs a look."""
        manual = field.origin is Origin.MANUAL
        self.origin.setText(tr("manual") if manual else tr("auto"))
        restyle(self.origin, kind="manual" if manual else "auto")
        if manual:
            words = tr("Set by you on {date}").format(date=when(field.decided_at))
            if field.reason:
                words += " — " + field.reason
            self.evidence.setText(words)
        else:
            self.evidence.setText(evidence or field.evidence)
        self.evidence.setVisible(bool(self.evidence.text()))
        waiting = field.uncertain and not field.seen
        self.pending.setVisible(waiting)
        self.accept.setVisible(waiting)
        restyle(
            self,
            uncertain="true" if waiting else "false",
            manual="true" if manual else "false",
        )


class ReviewPanel(QWidget):
    """The review sheet of the recording on screen."""

    sheet_edited = Signal(object)  # the new ReviewSheet
    add_window_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.sheet: ReviewSheet | None = None
        self._loading = False
        outer = QVBoxLayout(self)
        # a little room on the right: the sheet's scroll bar is never on the
        # very edge of the window, where a window manager may take the drag
        outer.setContentsMargins(0, 0, 4, 0)
        outer.setSpacing(0)
        # the title row stays put and usable: the sheet below scrolls, and is
        # what is switched off when there is nothing to review
        head = QHBoxLayout()
        head.setContentsMargins(14, 12, 14, 6)
        self.head = head  # where the panel's buttons go
        head.addWidget(label(tr("Review sheet"), "heading"))
        head.addStretch(1)
        self.version = badge("")
        head.addWidget(self.version)
        outer.addLayout(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.sheet_area = scroll
        outer.addWidget(scroll)
        inner = QWidget()
        scroll.setWidget(inner)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(14, 4, 14, 12)
        layout.setSpacing(10)

        self.status = label("", "caption", wrap=True)
        layout.addWidget(self.status)
        self.banner = Banner()
        layout.addWidget(self.banner)

        self.reason = QLineEdit()
        self.reason.setPlaceholderText(tr("Reason for your changes (optional)"))
        self.reason.setToolTip(tr("Recorded with every change you make to this sheet"))
        layout.addWidget(self.reason)

        self.role_card = FieldCard("role", tr("Role"))
        self.role = QComboBox()
        for role, text in ROLE_LABELS.items():
            self.role.addItem(tr(text), role.value)
        self.role.activated.connect(self._role_chosen)
        self.role_card.control_area.addWidget(self.role)

        self.transient_card = FieldCard("transient_s", tr("Initial hours to discard"))
        self.transient = QDoubleSpinBox()
        self.transient.setRange(0.0, 10000.0)
        self.transient.setDecimals(2)
        self.transient.setSingleStep(0.25)
        self.transient.setSuffix(" h")
        self.transient.setKeyboardTracking(False)
        self.transient.valueChanged.connect(self._transient_chosen)
        guarded(self.transient)
        guarded(self.role)
        self.transient_card.control_area.addWidget(self.transient)

        self.windows_card = FieldCard("excluded", tr("Excluded windows"))
        self.windows = QListWidget()
        self.windows.setMaximumHeight(120)
        self.windows_card.control_area.addWidget(self.windows)
        window_buttons = QHBoxLayout()
        window_buttons.addWidget(
            button(tr("Add window"), clicked=self.add_window_requested.emit)
        )
        self.remove_window = button(tr("Remove"), clicked=self._remove_window)
        window_buttons.addWidget(self.remove_window)
        window_buttons.addStretch(1)
        self.windows_card.control_area.addLayout(window_buttons)

        self.note_card = FieldCard("note", tr("Note"))
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText(
            tr("Required for the roles Other and Killed specimen")
        )
        self.note.setMaximumHeight(80)
        self.note_card.control_area.addWidget(self.note)
        self.note_card.control_area.addWidget(
            button(tr("Save note"), clicked=self._note_chosen)
        )

        for card in (
            self.role_card,
            self.transient_card,
            self.windows_card,
            self.note_card,
        ):
            card.accepted.connect(self._accept)
            layout.addWidget(card)

        actions = QHBoxLayout()
        self.revert = QPushButton(tr("Revert…"))
        self.revert.setObjectName("menu")  # room for its arrow
        self.revert.setToolTip(tr("Go back to an earlier version; the history stays"))
        self.revert_menu = QMenu(self.revert)
        self.revert.setMenu(self.revert_menu)
        actions.addWidget(self.revert)
        actions.addStretch(1)
        self.confirm = button(tr("Confirm sheet"), primary=True, clicked=self._confirm)
        self.confirm.setToolTip(
            tr("Fix this version: results built on it are reviewed")
        )
        actions.addWidget(self.confirm)
        layout.addLayout(actions)

        layout.addWidget(label(tr("History"), "subheading"))
        self.history = QListWidget()
        self.history.setMaximumHeight(130)
        self.history.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.history)
        layout.addStretch(1)
        self.sheet_area.setEnabled(False)

    # ------------------------------------------------------------- show --

    def active(self) -> bool:
        """Whether a sheet is shown and can be edited."""
        return self.sheet_area.isEnabled()

    def show_sheet(self, sheet: ReviewSheet | None) -> None:
        """Show a sheet (or nothing)."""
        self.sheet = sheet
        self.banner.hide()
        self.sheet_area.setEnabled(sheet is not None)
        if sheet is None:
            self.version.setText("")
            self.status.setText(tr("Select a recording to review it."))
            return
        self._loading = True
        try:
            self._fill(sheet)
        finally:
            self._loading = False

    def _fill(self, sheet: ReviewSheet) -> None:
        fields = sheet.current.fields
        self.version.setText(tr("version {n}").format(n=sheet.version))
        if sheet.reviewed:
            restyle(self.version, kind="good")
            self.status.setText(
                tr("Reviewed: confirmed on {date}.").format(
                    date=when(sheet.current.confirmed_at)
                )
            )
        else:
            restyle(self.version, kind="caution")
            pending = len(sheet.pending)
            words = tr(
                "Unreviewed: results built on this recording are marked "
                "unreviewed until you confirm."
            )
            if pending:
                words += " " + tr("{n} field(s) to look at first.").format(n=pending)
            self.status.setText(words)
        role = fields["role"]
        self.role.setCurrentIndex(max(0, self.role.findData(role.value)))
        self.role_card.show_field(role)
        transient = fields["transient_s"]
        self.transient.setValue(float(transient.value) / 3600.0)
        self.transient_card.show_field(transient)
        windows = fields["excluded"]
        self.windows.clear()
        for start, end, reason in windows.value:
            item = QListWidgetItem(f"{clock(start)} \u2013 {clock(end)}   {reason}")
            item.setData(Qt.ItemDataRole.UserRole, [start, end, reason])
            self.windows.addItem(item)
        self.windows_card.show_field(windows)
        note = fields["note"]
        if self.note.toPlainText() != note.value:
            self.note.setPlainText(str(note.value))
        self.note_card.show_field(note)
        self.revert_menu.clear()
        for version in sheet.versions[:-1] if not sheet.reviewed else sheet.versions:
            action = self.revert_menu.addAction(
                tr("Version {n} ({date})").format(
                    n=version.number, date=when(version.created_at)
                )
            )
            action.triggered.connect(lambda _c=False, n=version.number: self._revert(n))
        self.revert.setEnabled(not self.revert_menu.isEmpty())
        self.history.clear()
        for version in reversed(sheet.versions):
            state = (
                tr("confirmed {date}").format(date=when(version.confirmed_at))
                if version.confirmed
                else tr("draft")
            )
            origin = (
                tr(", from version {n}").format(n=version.reverted_from)
                if version.reverted_from
                else ""
            )
            self.history.addItem(
                tr("Version {n}: {state}{origin}").format(
                    n=version.number, state=state, origin=origin
                )
            )

    # ------------------------------------------------------------ change --

    def _apply(self, change: Any) -> None:
        if self.sheet is None or self._loading:
            return
        try:
            sheet = change(self.sheet)
        except (ReviewError, ValueError) as problem:
            self.banner.show_message(str(problem).capitalize() + ".", "caution")
            return
        self.show_sheet(sheet)
        self.sheet_edited.emit(sheet)

    def _accept(self, name: str) -> None:
        self._apply(lambda s: s.accept(name))

    def correct(self, name: str, value: Any) -> None:
        """Correct a field by hand, with the reason typed above, if any."""
        reason = self.reason.text().strip()
        self._apply(lambda s: s.correct(name, value, reason))

    def _role_chosen(self, index: int) -> None:
        value = self.role.itemData(index)
        if self.sheet is not None and value != self.sheet.current.fields["role"].value:
            self.correct("role", value)

    def _transient_chosen(self, hours: float) -> None:
        if self.sheet is None:
            return
        seconds = round(hours * 3600.0, 3)
        if abs(seconds - float(self.sheet.current.fields["transient_s"].value)) > 0.5:
            self.correct("transient_s", seconds)

    def _note_chosen(self) -> None:
        if self.sheet is not None and self.note.toPlainText() != (
            self.sheet.current.fields["note"].value
        ):
            self.correct("note", self.note.toPlainText())

    def _remove_window(self) -> None:
        if self.sheet is None:
            return
        row = self.windows.currentRow()
        if row < 0:
            self.banner.show_message(tr("Select a window in the list first."), "info")
            return
        windows = list(self.sheet.current.fields["excluded"].value)
        del windows[row]
        self.correct("excluded", windows)

    def _confirm(self) -> None:
        self._apply(lambda s: s.confirm())

    def _revert(self, number: int) -> None:
        self._apply(lambda s: s.revert(number))
