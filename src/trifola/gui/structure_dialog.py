# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The guided import of CSV files, and the editor of input structures.

One window, everything in view (Enrico's choice): on the left what the
structure says, field by field; on the right the first rows of a file with
the role of each column, why TRIFOLA proposed what it proposed, and a
preview of what the import would give, redrawn shortly after every change.
A wrong unit or a wrong column shows there, before anything is imported.

The same window edits a saved structure from the Library: then there is no
import, and a folder is needed only for the preview.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import available_timezones

import pyqtgraph as pg
from PySide6.QtCore import QCoreApplication, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from trifola.core import guess, structure, tables
from trifola.core.structure import ENVIRONMENT_UNITS, ROLES, Found, Place, Structure
from trifola.gui import icons
from trifola.gui.tasks import Tasks
from trifola.gui.theme import Theme
from trifola.gui.widgets import (
    Banner,
    button,
    duration,
    guarded,
    label,
    number,
    rule,
)

PLACES = {
    Place.PROJECT: QCoreApplication.translate("StructureDialog", "this project"),
    Place.USER: QCoreApplication.translate("StructureDialog", "your structures"),
    Place.BUNDLED: QCoreApplication.translate("StructureDialog", "with TRIFOLA"),
    Place.FILE: QCoreApplication.translate("StructureDialog", "a file"),
}
"""Where a structure lives, in words."""

NONE = ""
"""The data of the 'none' entry of a column chooser."""


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("StructureDialog", text)


@dataclass(frozen=True)
class Outcome:
    """What the window decided: the structure, where it was saved, the name."""

    found: Found
    session_name: str


def _combo(choices: list[tuple[str, str]], editable: bool = False) -> QComboBox:
    """A combo box of (text, data) pairs."""
    box = QComboBox()
    box.setEditable(editable)
    for text, data in choices:
        box.addItem(text, data)
    return box


def _set(box: QComboBox, data: Any) -> None:
    """Choose the entry with this data, adding it if it is not there."""
    index = box.findData(data)
    if index < 0 and data not in (None, ""):
        box.addItem(str(data), data)
        index = box.count() - 1
    box.setCurrentIndex(max(index, 0))


def _value(box: QComboBox) -> Any:
    """The data of the chosen entry, or the text typed in an editable box."""
    if box.isEditable():
        text = box.currentText().strip()
        index = box.findText(text)
        return box.itemData(index) if index >= 0 else text
    return box.currentData()


def _number(text: str) -> float | None:
    try:
        value = float(text.replace(",", "."))
    except ValueError:
        return None
    return value


def grouped_notices(
    notices: Iterable[tuple[str, str, str]],
) -> list[tuple[str, str, str, int]]:
    """What a reading said, each message once, with how many recordings said it.

    A notice comes back once per recording (or file) it concerns; shown once,
    with its count, it says the same in one line. The topic is the first part
    of its code (``time.no-wall-clock`` is about time).
    """
    counts: dict[tuple[str, str], int] = {}
    for _node, code, text in notices:
        counts[(code, text)] = counts.get((code, text), 0) + 1
    return [(code.split(".")[0], code, text, n) for (code, text), n in counts.items()]


TIME_KINDS = [
    ("seconds since 1970 (unix)", "unix"),
    ("counted by the instrument (elapsed)", "elapsed"),
    ("date and time written as text", "datetime"),
    ("no time column: a fixed rate", "rate"),
]
TIME_UNITS = [
    ("seconds", "s"),
    ("milliseconds", "ms"),
    ("microseconds", "us"),
    ("nanoseconds", "ns"),
]
SIGNAL_UNITS = [("V", "V"), ("mV", "mV"), ("µV", "uV"), ("nV", "nV")]
COMBINE = [
    ("each column a recording", "separate"),
    ("their mean", "mean"),
    ("first minus second", "difference"),
]
SPLIT = [
    ("the whole folder is one recording", "folder"),
    ("each subfolder is a recording", "subfolder"),
    ("each file is a recording", "file"),
]
DELIMITERS = [
    ("comma  ,", ","),
    ("semicolon  ;", ";"),
    ("tab", "\t"),
    ("vertical bar  |", "|"),
]
DECIMALS = [("point  3.14", "."), ("comma  3,14", ",")]
ENCODINGS = [
    ("UTF-8", "utf-8"),
    ("Latin-1", "latin-1"),
    ("Windows-1252", "cp1252"),
    ("UTF-16", "utf-16"),
]
QUANTITIES = {
    "temperature_c": "Temperature",
    "humidity_pct": "Humidity",
    "pressure_hpa": "Pressure",
    "light_lux": "Light",
}


class StructureDialog(QDialog):
    """Read a folder of CSV files with a structure: propose, correct, preview."""

    def __init__(
        self,
        tasks: Tasks,
        theme: Theme,
        project: Path | None,
        folder: Path | None,
        start: Found | None = None,
        importing: bool = True,
        fixed_name: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.fixed_name = fixed_name
        """The session being read again in its place, when correcting one."""
        self.tasks = tasks
        self.theme = theme
        self.project = project
        self.folder = folder
        self.start = start
        self.importing = importing
        self.outcome: Outcome | None = None
        self.based_on: Found | None = start
        self.proposal: guess.Proposal | None = None
        self.preview: guess.Preview | None = None
        self.columns: tuple[str, ...] = ()
        self.rows: tuple[tuple[str, ...], ...] = ()
        self.extra_instrument: dict[str, Any] = {}
        self.names: dict[str, str] = {}
        self.roles: dict[str, str] = {}
        self.parts: list[tables.Part] = []
        self.generation = 0
        self.previewing = False
        self.preview_notices: list[tuple[str, str, str, int]] = []
        self._quiet = True
        if fixed_name is not None:
            title = tr("Correct how {name} was read").format(name=fixed_name)
        else:
            title = tr("Import CSV files") if importing else tr("Input structure")
        self.setWindowTitle(title)
        self.resize(1360, 860)

        outer = QVBoxLayout(self)
        top = QHBoxLayout()
        self.folder_label = label("", "subheading")
        top.addWidget(self.folder_label, 1)
        top.addWidget(button(tr("Choose folder…"), clicked=self.choose_folder))
        top.addWidget(label(tr("Start from"), "muted"))
        self.start_from = QComboBox()
        self.start_from.setMinimumWidth(260)
        self.start_from.activated.connect(self._start_chosen)
        top.addWidget(self.start_from)
        outer.addLayout(top)
        self.banner = Banner()
        outer.addWidget(self.banner)

        split = QSplitter(Qt.Orientation.Horizontal)
        # room between the form and the views, instead of a hairline: the
        # form's scroll bar never sits against them
        split.setObjectName("roomy")
        split.setHandleWidth(14)
        outer.addWidget(split, 1)
        split.addWidget(self._form())
        split.addWidget(self._views())
        split.setSizes([520, 840])

        outer.addWidget(rule())
        outer.addLayout(self._bottom())
        self._quiet = False

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(450)
        self.timer.timeout.connect(self.refresh_preview)

        if start is not None:
            self.load(start.structure)
        if folder is not None:
            self.set_folder(folder, keep=start is not None)
        else:
            self._show_folder()
        if fixed_name is not None:
            self.session_name.setText(fixed_name)
            self.session_name.setReadOnly(True)
            _set(self.save_where, "")  # the session keeps its copy, as before
            self.session_name.setToolTip(
                tr("The session keeps its name: it is read again in its place.")
            )
            self.banner.show_message(
                tr(
                    "This is how {name} was read. Correct what is wrong, look at "
                    "the preview, then import it again: it takes the place of "
                    "the session as it is now."
                ).format(name=fixed_name),
                "info",
            )

    # ------------------------------------------------------------- form --

    def _form(self) -> QScrollArea:
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(4, 4, 12, 4)

        def section(title: str) -> QFormLayout:
            column.addWidget(label(title, "subheading"))
            form = QFormLayout()
            form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
            column.addLayout(form)
            return form

        files = section(tr("Files"))
        self.pattern = QLineEdit()
        self.recursive = QCheckBox(tr("also in subfolders"))
        self.delimiter = _combo(DELIMITERS)
        self.decimal = _combo(DECIMALS)
        self.header = QCheckBox(tr("the first line names the columns"))
        self.skip_rows = QSpinBox()
        self.skip_rows.setRange(0, 1000)
        self.encoding = _combo(ENCODINGS, editable=True)
        files.addRow(tr("Which files"), self.pattern)
        files.addRow("", self.recursive)
        files.addRow(tr("Separator"), self.delimiter)
        files.addRow(tr("Decimal sign"), self.decimal)
        files.addRow("", self.header)
        files.addRow(tr("Lines to skip"), self.skip_rows)
        files.addRow(tr("Encoding"), self.encoding)

        time = section(tr("Time"))
        self.time_kind = _combo([(tr(t), d) for t, d in TIME_KINDS])
        self.time_column = QComboBox()
        self.time_unit = _combo([(tr(t), d) for t, d in TIME_UNITS])
        self.time_format = QLineEdit()
        self.time_format.setPlaceholderText(
            tr("ISO 8601 if empty, e.g. %d/%m/%Y %H:%M:%S")
        )
        zones = sorted(available_timezones())
        self.zone = _combo(
            [(tr("UTC, or the offset written"), "")] + [(z, z) for z in zones],
            editable=True,
        )
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0.000001, 1_000_000)
        self.rate.setDecimals(6)
        self.rate.setSuffix(" sps")
        self.start_time = QLineEdit()
        self.start_time.setPlaceholderText("2026-11-01T10:00:00")
        self.wall_column = QComboBox()
        self.wall_kind = _combo(
            [
                (tr("seconds since 1970"), "unix"),
                (tr("date and time as text"), "datetime"),
            ]
        )
        self.wall_unit = _combo([(tr(t), d) for t, d in TIME_UNITS])
        time.addRow(tr("Kind"), self.time_kind)
        time.addRow(tr("Column"), self.time_column)
        time.addRow(tr("Unit"), self.time_unit)
        time.addRow(tr("Format"), self.time_format)
        time.addRow(tr("Time zone"), self.zone)
        time.addRow(tr("Rate"), self.rate)
        time.addRow(tr("First sample at"), self.start_time)
        time.addRow(tr("Wall clock column"), self.wall_column)
        time.addRow(tr("Wall clock is"), self.wall_kind)
        time.addRow(tr("Wall clock unit"), self.wall_unit)

        signal = section(tr("Signal"))
        self.signal_list = QListWidget()
        self.signal_list.setMaximumHeight(110)
        self.signal_pattern = QLineEdit()
        self.signal_pattern.setPlaceholderText(tr("or a pattern, e.g. channel*"))
        self.signal_unit = _combo(SIGNAL_UNITS)
        self.scale = QLineEdit("1")
        self.scale.setToolTip(tr("Multiplies the values before the unit is applied"))
        self.combine = _combo([(tr(t), d) for t, d in COMBINE])
        signal.addRow(tr("Columns"), self.signal_list)
        signal.addRow(tr("Pattern"), self.signal_pattern)
        signal.addRow(tr("Unit"), self.signal_unit)
        signal.addRow(tr("Scale"), self.scale)
        signal.addRow(tr("Several columns"), self.combine)

        recordings = section(tr("Recordings"))
        self.split_box = _combo([(tr(t), d) for t, d in SPLIT])
        self.organism = QLineEdit()
        self.organism.setPlaceholderText(tr("optional, for the campaigns"))
        self.parts_table = QTableWidget(0, 3)
        self.parts_table.setHorizontalHeaderLabels([tr("From"), tr("Name"), tr("Role")])
        self.parts_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.parts_table.verticalHeader().hide()
        self.parts_table.setMinimumHeight(110)
        recordings.addRow(tr("How"), self.split_box)
        recordings.addRow(tr("Organism"), self.organism)
        recordings.addRow(self.parts_table)

        environment = section(tr("Environment"))
        self.environment: dict[str, tuple[QComboBox, QComboBox]] = {}
        for name, title in QUANTITIES.items():
            chooser = QComboBox()
            unit = _combo([(u, u) for u in ENVIRONMENT_UNITS[name]])
            row = QHBoxLayout()
            row.addWidget(chooser, 1)
            row.addWidget(unit)
            environment.addRow(tr(title), row)
            self.environment[name] = (chooser, unit)

        instrument = section(tr("Instrument (optional)"))
        self.instrument_name = QLineEdit()
        self.instrument_gain = QLineEdit()
        self.instrument_rate = QLineEdit()
        self.pause = QDoubleSpinBox()
        self.pause.setRange(1.01, 1000)
        self.pause.setDecimals(2)
        self.pause.setValue(5.0)
        self.pause.setToolTip(
            tr("A pause longer than this many typical steps starts a new stretch")
        )
        instrument.addRow(tr("Name"), self.instrument_name)
        instrument.addRow(tr("Gain"), self.instrument_gain)
        instrument.addRow(tr("Declared rate (sps)"), self.instrument_rate)
        instrument.addRow(tr("Gap after a pause of"), self.pause)
        column.addStretch(1)

        for widget in (
            self.pattern,
            self.time_format,
            self.start_time,
            self.signal_pattern,
            self.scale,
            self.organism,
            self.instrument_name,
            self.instrument_gain,
            self.instrument_rate,
        ):
            widget.editingFinished.connect(self._changed)
        for box in (
            self.delimiter,
            self.decimal,
            self.encoding,
            self.time_kind,
            self.time_column,
            self.time_unit,
            self.zone,
            self.wall_column,
            self.wall_kind,
            self.wall_unit,
            self.signal_unit,
            self.combine,
            self.split_box,
            *[w for pair in self.environment.values() for w in pair],
        ):
            box.currentIndexChanged.connect(self._changed)
        for check in (self.recursive, self.header):
            check.toggled.connect(self._changed)
        for spin in (self.skip_rows, self.rate, self.pause):
            spin.valueChanged.connect(self._changed)
            guarded(spin)
        self.signal_list.itemChanged.connect(self._changed)
        self.parts_table.itemChanged.connect(self._part_edited)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        return scroll

    def _views(self) -> QSplitter:
        views = QSplitter(Qt.Orientation.Vertical)
        raw = QWidget()
        raw_layout = QVBoxLayout(raw)
        raw_layout.setContentsMargins(0, 0, 0, 0)
        self.raw_title = label(tr("The first rows"), "subheading")
        raw_layout.addWidget(self.raw_title)
        raw_layout.addWidget(
            label(
                tr("Right-click a column's name to say what it is."),
                "caption",
                wrap=True,
            )
        )
        self.raw = QTableWidget(0, 0)
        self.raw.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.raw.horizontalHeader().setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.raw.horizontalHeader().customContextMenuRequested.connect(
            self._column_menu
        )
        raw_layout.addWidget(self.raw, 1)
        views.addWidget(raw)

        reasons = QWidget()
        reasons_layout = QVBoxLayout(reasons)
        reasons_layout.setContentsMargins(0, 0, 0, 0)
        reasons_layout.addWidget(label(tr("What TRIFOLA saw"), "subheading"))
        self.reasons = QTreeWidget()
        self.reasons.setHeaderLabels([tr("About"), tr("Evidence")])
        self.reasons.setRootIsDecorated(False)
        self.reasons.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        reasons_layout.addWidget(self.reasons, 1)
        views.addWidget(reasons)

        result = QWidget()
        result_layout = QVBoxLayout(result)
        result_layout.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        self.preview_title = label(tr("What the import would give"), "subheading")
        head.addWidget(self.preview_title, 1)
        self.whole = QCheckBox(tr("read every file (slower)"))
        self.whole.toggled.connect(self._changed)
        head.addWidget(self.whole)
        result_layout.addLayout(head)
        self.summary = QTreeWidget()
        self.summary.setHeaderLabels(
            [
                tr("Recording"),
                tr("Role"),
                tr("Samples"),
                tr("Duration"),
                tr("Rate"),
                tr("Stretches"),
                tr("Values (µV)"),
            ]
        )
        self.summary.setRootIsDecorated(False)
        self.summary.currentItemChanged.connect(lambda *_: self._draw())
        result_layout.addWidget(self.summary, 1)
        self.plot = pg.PlotWidget()
        self.plot.setBackground(self.theme.plot_background)
        self.plot.setMinimumHeight(140)
        self.plot.setLabel("bottom", tr("hours from the first sample"))
        self.plot.setLabel("left", "µV")
        result_layout.addWidget(self.plot, 1)
        views.addWidget(result)
        views.setSizes([260, 170, 360])
        return views

    def _bottom(self) -> QHBoxLayout:
        row = QHBoxLayout()
        form = QFormLayout()
        self.session_name = QLineEdit()
        self.session_name.setPlaceholderText(tr("the folder's name"))
        self.save_where = _combo(
            [
                (tr("in this project"), Place.PROJECT.value),
                (tr("in my structures, for every project"), Place.USER.value),
                (tr("do not save it (the session keeps its copy)"), ""),
            ]
        )
        if self.project is None:
            self.save_where.removeItem(0)
        self.structure_name = QLineEdit()
        self.structure_name.setMinimumWidth(220)
        self.structure_title = QLineEdit()
        self.description = QLineEdit()
        if self.importing:
            form.addRow(tr("Session name"), self.session_name)
        form.addRow(tr("Save the structure"), self.save_where)
        names = QHBoxLayout()
        names.addWidget(self.structure_name)
        names.addWidget(label(tr("title"), "muted"))
        names.addWidget(self.structure_title, 1)
        form.addRow(tr("Structure name"), names)
        form.addRow(tr("Description"), self.description)
        row.addLayout(form, 1)
        buttons = QVBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton(tr("Cancel"))
        self.cancel_button.clicked.connect(self.reject)
        self.done_button = button(
            tr("Import again")
            if self.fixed_name is not None
            else (tr("Import") if self.importing else tr("Save")),
            primary=True,
            clicked=self.finish,
        )
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.done_button)
        row.addLayout(buttons)
        return row

    # ------------------------------------------------------------ folder --

    def choose_folder(self) -> None:
        """Ask for the folder to read (for the preview, when editing)."""
        chosen = QFileDialog.getExistingDirectory(
            self, tr("Choose a folder of CSV files")
        )
        if chosen:
            self.set_folder(Path(chosen), keep=True)

    def _show_folder(self) -> None:
        if self.folder is None:
            self.folder_label.setText(tr("No folder: choose one to see a preview"))
            self.preview_title.setText(tr("Choose a folder to see a preview"))
            if self.start is not None and not self.start_from.count():
                self.start_from.addItem(tr("The structure being edited"), "start")
        else:
            self.folder_label.setText(str(self.folder))

    def set_folder(self, folder: Path, keep: bool = False) -> None:
        """Look at a folder: propose a structure, list the saved ones that fit.

        With ``keep``, the structure on screen stays and only the preview is
        made on the new folder.
        """
        self.folder = folder
        self._show_folder()
        if not self.session_name.text():
            self.session_name.setPlaceholderText(folder.name)
        try:
            self.proposal = guess.propose(folder)
        except guess.ProposalError as problem:
            self.proposal = None
            self.banner.show_message(str(problem), "problem")
        fitting = guess.fitting(folder, self.project)
        self.start_from.blockSignals(True)
        self.start_from.clear()
        if self.start is not None:
            self.start_from.addItem(
                tr("How the session was read")
                if self.fixed_name is not None
                else tr("The structure being edited"),
                "start",
            )
        if self.proposal is not None:
            self.start_from.addItem(tr("Proposed from the files"), "proposal")
        for item in fitting:
            self.start_from.addItem(
                tr("{title} ({place})").format(
                    title=item.structure.label, place=PLACES[item.place]
                ),
                item,
            )
        self.start_from.blockSignals(False)
        if keep and self.start is not None:
            self._read_columns()
        elif fitting and self.importing:
            self._select_start(fitting[0])
            self._use(fitting[0])
            self.banner.show_message(
                tr(
                    "The saved structure “{title}” can read this folder: check the "
                    "preview, then import."
                ).format(title=fitting[0].structure.label),
                "good",
            )
        elif self.proposal is not None:
            self._select_start("proposal")
            self._use(None)
            pending = len(self.proposal.pending)
            self.banner.show_message(
                tr(
                    "A structure is proposed from the files. {n} point(s) marked "
                    "with a triangle are guesses: look at them, and at the preview."
                ).format(n=pending),
                "caution" if pending else "good",
            )
        self._show_reasons()
        self.schedule()

    def _select_start(self, data: object) -> None:
        for index in range(self.start_from.count()):
            if self.start_from.itemData(index) == data:
                self.start_from.setCurrentIndex(index)
                return

    def _use(self, found: Found | None) -> None:
        """Show a saved structure, or the proposal when ``found`` is ``None``."""
        self.based_on = found
        if found is None:
            assert self.proposal is not None
            self.load(self.proposal.structure)
            _set(
                self.save_where,
                Place.PROJECT.value if self.project else Place.USER.value,
            )
        else:
            self.load(found.structure, reasons=False)
            if self.importing:
                _set(self.save_where, "")  # already saved: nothing to save again

    def _start_chosen(self, index: int) -> None:
        data = self.start_from.itemData(index)
        if data == "proposal" and self.proposal is not None:
            self._use(None)
        elif data == "start" and self.start is not None:
            self.based_on = self.start
            self.load(self.start.structure)
        elif isinstance(data, Found):
            self._use(data)
        self._show_reasons()
        self.schedule()

    # ------------------------------------------------------- the widgets --

    def load(self, chosen: Structure, reasons: bool = True) -> None:
        """Show a structure in the form."""
        self._quiet = True
        d = chosen
        self.pattern.setText(d.files.pattern)
        self.recursive.setChecked(d.files.recursive)
        _set(self.delimiter, d.files.delimiter)
        _set(self.decimal, d.files.decimal)
        self.header.setChecked(d.files.header)
        self.skip_rows.setValue(d.files.skip_rows)
        _set(self.encoding, d.files.encoding)
        self._read_columns(d)
        t = d.time
        _set(self.time_kind, t.kind)
        _set(self.time_column, t.column or NONE)
        _set(self.time_unit, t.unit)
        self.time_format.setText(t.format or "")
        _set(self.zone, t.zone or "")
        self.rate.setValue(t.rate_sps or 1.0)
        self.start_time.setText(t.start or "")
        wall = t.wall_clock
        _set(self.wall_column, wall.column if wall else NONE)
        _set(self.wall_kind, wall.kind if wall else "unix")
        _set(self.wall_unit, wall.unit if wall else "s")
        self.signal_pattern.setText(d.signal.pattern or "")
        if not self.columns:  # no folder to read: keep the columns it names
            for column in d.signal.columns:
                if not self.signal_list.findItems(column, Qt.MatchFlag.MatchExactly):
                    item = QListWidgetItem(column)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    self.signal_list.addItem(item)
        self._tick_signal(d.signal.columns)
        _set(self.signal_unit, d.signal.unit)
        self.scale.setText(f"{d.signal.scale:g}")
        _set(self.combine, d.signal.combine)
        _set(self.split_box, d.recordings.split)
        self.organism.setText(d.recordings.organism or "")
        self.names = dict(d.recordings.names)
        self.roles = dict(d.recordings.roles)
        readings = d.environment.readings()
        for name, (chooser, unit) in self.environment.items():
            reading = readings.get(name)
            _set(chooser, reading.column if reading else NONE)
            _set(unit, reading.unit if reading else ENVIRONMENT_UNITS[name][0])
        instrument = dict(d.instrument)
        self.instrument_name.setText(str(instrument.pop("name", "") or ""))
        gain = instrument.pop("gain", None)
        self.instrument_gain.setText("" if gain is None else f"{gain}")
        rate = instrument.pop("rate_sps", None)
        self.instrument_rate.setText("" if rate is None else f"{rate}")
        self.extra_instrument = instrument
        self.pause.setValue(d.segments.pause_factor)
        self.structure_name.setText(d.name)
        self.structure_title.setText(d.title)
        self.description.setText(d.description)
        self.description.setCursorPosition(0)  # its beginning, not its end
        self._quiet = False
        self._enable()
        self._paint_raw()
        if not reasons:
            self.reasons.clear()

    def _read_columns(self, chosen: Structure | None = None) -> None:
        """The columns and first rows of the first file, as the form reads it."""
        if self.folder is None:
            return
        document = chosen.document() if chosen is not None else self.document()
        spec = document.get("files", {})
        try:
            names = tables.files_like(
                self.folder, spec.get("pattern") or "*.csv", bool(spec.get("recursive"))
            )
        except (OSError, ValueError, NotImplementedError):  # an unusable pattern
            names = []
        if not names:
            self.columns, self.rows = (), ()
            self.raw_title.setText(
                tr("No file matches “{p}”").format(
                    p=document.get("files", {}).get("pattern", "")
                )
            )
        else:
            try:
                frame, columns = guess.read_sample(self.folder, names[0], document)
                self.columns = columns
                self.rows = tuple(
                    tuple(str(v) for v in row)
                    for row in frame.head(20).itertuples(index=False)
                )
                self.raw_title.setText(
                    tr("The first rows of {file} ({n} matching files)").format(
                        file=names[0], n=len(names)
                    )
                )
            except Exception as problem:  # shown, never raised
                self.columns, self.rows = (), ()
                self.raw_title.setText(
                    tr("{file} cannot be read this way: {why}").format(
                        file=names[0], why=str(problem).splitlines()[0]
                    )
                )
        self._fill_choosers()

    def _fill_choosers(self) -> None:
        quiet, self._quiet = self._quiet, True
        for box in (
            self.time_column,
            self.wall_column,
            *[c for c, _ in self.environment.values()],
        ):
            keep = box.currentData()
            box.clear()
            box.addItem(tr("— none —"), NONE)
            for column in self.columns:
                box.addItem(column, column)
            _set(box, keep)
        ticked = {
            self.signal_list.item(i).text()
            for i in range(self.signal_list.count())
            if self.signal_list.item(i).checkState() == Qt.CheckState.Checked
        }
        self.signal_list.clear()
        for column in self.columns:
            item = QListWidgetItem(column)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if column in ticked else Qt.CheckState.Unchecked
            )
            self.signal_list.addItem(item)
        self._quiet = quiet
        self._paint_raw()

    def _tick_signal(self, columns: tuple[str, ...]) -> None:
        for i in range(self.signal_list.count()):
            item = self.signal_list.item(i)
            item.setCheckState(
                Qt.CheckState.Checked
                if item.text() in columns
                else Qt.CheckState.Unchecked
            )

    def _enable(self) -> None:
        kind = self.time_kind.currentData()
        self.time_column.setEnabled(kind != "rate")
        self.time_unit.setEnabled(kind in ("unix", "elapsed"))
        self.time_format.setEnabled(kind == "datetime")
        self.zone.setEnabled(kind in ("datetime", "rate", "elapsed"))
        self.rate.setEnabled(kind == "rate")
        self.start_time.setEnabled(kind in ("rate", "elapsed"))
        wall = kind == "elapsed"
        self.wall_column.setEnabled(wall)
        has_wall = wall and bool(self.wall_column.currentData())
        self.wall_kind.setEnabled(has_wall)
        self.wall_unit.setEnabled(has_wall and self.wall_kind.currentData() == "unix")
        self.signal_list.setEnabled(not self.signal_pattern.text().strip())

    def document(self) -> dict[str, Any]:
        """The structure the form describes, as a JSON document."""
        kind = self.time_kind.currentData()
        time: dict[str, Any] = {"kind": kind}
        if kind != "rate":
            time["column"] = self.time_column.currentData() or None
        if kind in ("unix", "elapsed"):
            time["unit"] = self.time_unit.currentData()
        if kind == "datetime" and self.time_format.text().strip():
            time["format"] = self.time_format.text().strip()
        zone = _value(self.zone)
        if zone and kind in ("datetime", "rate", "elapsed"):
            time["zone"] = zone
        if kind == "rate":
            time["rate_sps"] = self.rate.value()
        if kind in ("rate", "elapsed") and self.start_time.text().strip():
            time["start"] = self.start_time.text().strip()
        if kind == "elapsed" and self.wall_column.currentData():
            time["wall_clock"] = {
                "column": self.wall_column.currentData(),
                "kind": self.wall_kind.currentData(),
                "unit": self.wall_unit.currentData(),
            }
            if zone and self.wall_kind.currentData() == "datetime":
                time["wall_clock"]["zone"] = zone
        signal: dict[str, Any] = {
            "unit": self.signal_unit.currentData(),
            "combine": self.combine.currentData(),
            "scale": _number(self.scale.text()) or 1.0,
        }
        pattern = self.signal_pattern.text().strip()
        if pattern:
            signal["pattern"] = pattern
        else:
            signal["columns"] = [
                self.signal_list.item(i).text()
                for i in range(self.signal_list.count())
                if self.signal_list.item(i).checkState() == Qt.CheckState.Checked
            ]
        environment = {
            name: {"column": chooser.currentData(), "unit": unit.currentData()}
            for name, (chooser, unit) in self.environment.items()
            if chooser.currentData()
        }
        instrument = dict(self.extra_instrument)
        if self.instrument_name.text().strip():
            instrument["name"] = self.instrument_name.text().strip()
        for key, field in (
            ("gain", self.instrument_gain),
            ("rate_sps", self.instrument_rate),
        ):
            value = _number(field.text()) if field.text().strip() else None
            if value is not None:
                instrument[key] = (
                    int(value) if value.is_integer() and key == "gain" else value
                )
        recordings: dict[str, Any] = {"split": self.split_box.currentData()}
        if self.names:
            recordings["names"] = dict(self.names)
        if self.roles:
            recordings["roles"] = dict(self.roles)
        if self.organism.text().strip():
            recordings["organism"] = self.organism.text().strip()
        return {
            "format": structure.FORMAT_NAME,
            "revision": "1.0",
            "name": self.structure_name.text().strip() or "structure",
            "title": self.structure_title.text().strip(),
            "description": self.description.text().strip(),
            "files": {
                "pattern": self.pattern.text().strip() or "*.csv",
                "recursive": self.recursive.isChecked(),
                "delimiter": self.delimiter.currentData(),
                "decimal": self.decimal.currentData(),
                "encoding": _value(self.encoding) or "utf-8",
                "skip_rows": self.skip_rows.value(),
                "header": self.header.isChecked(),
            },
            "recordings": recordings,
            "time": time,
            "signal": signal,
            "segments": {"pause_factor": self.pause.value()},
            "environment": environment,
            "instrument": instrument,
        }

    def structure(self) -> tuple[Structure | None, str]:
        """The structure the form describes, or why it is not one yet."""
        try:
            parsed, _, _ = structure.parse(self.document(), tr("the structure"))
        except structure.StructureError as problem:
            return None, str(problem)
        return parsed, ""

    # ----------------------------------------------------------- changes --

    def _changed(self, *_: object) -> None:
        if self._quiet:
            return
        self._enable()
        sender = self.sender()
        if sender in (
            self.pattern,
            self.recursive,
            self.delimiter,
            self.decimal,
            self.header,
            self.skip_rows,
            self.encoding,
        ):
            self._read_columns()
        self._paint_raw()
        self.schedule()

    def _part_edited(self, item: QTableWidgetItem) -> None:
        if self._quiet or item.column() != 1:
            return
        key = self.parts_table.item(item.row(), 0)
        if key is None:
            return
        text = item.text().strip()
        if text:
            self.names[key.data(Qt.ItemDataRole.UserRole)] = text
        else:
            self.names.pop(key.data(Qt.ItemDataRole.UserRole), None)
        self.schedule()

    def _role_chosen(self, key: str, role: str) -> None:
        if role:
            self.roles[key] = role
        else:
            self.roles.pop(key, None)
        self.schedule()

    def schedule(self) -> None:
        """Make the preview again shortly (edits in a row make one preview)."""
        self.timer.start()

    # ---------------------------------------------------------- the views --

    def _roles_of_columns(self) -> dict[str, str]:
        roles: dict[str, str] = {}
        document = self.document()
        time = document["time"]
        if time.get("column"):
            roles[time["column"]] = "time"
        if "wall_clock" in time:
            roles[time["wall_clock"]["column"]] = "wall clock"
        for name, reading in document["environment"].items():
            roles[reading["column"]] = QUANTITIES[name].lower()
        try:
            chosen = structure.Signal.model_validate(document["signal"])
        except ValueError:  # an unfinished signal section: no column marked
            chosen = None
        if chosen is not None:
            for column in tables.columns_of(list(self.columns), chosen):
                roles.setdefault(column, "signal")
        return roles

    def _paint_raw(self) -> None:
        roles = self._roles_of_columns()
        colours = {
            "time": self.theme.accent,
            "wall clock": self.theme.text_muted,
            "signal": self.theme.series[0],
        }
        self.raw.clear()
        self.raw.setColumnCount(len(self.columns))
        self.raw.setRowCount(len(self.rows))
        for c, column in enumerate(self.columns):
            role = roles.get(column, "")
            head = QTableWidgetItem(f"{column}\n{tr(role) if role else tr('ignored')}")
            colour = colours.get(
                role, self.theme.caution if role else self.theme.text_faint
            )
            head.setForeground(QColor(colour))
            font = head.font()
            font.setBold(bool(role))
            head.setFont(font)
            self.raw.setHorizontalHeaderItem(c, head)
        for r, row in enumerate(self.rows):
            for c, value in enumerate(row[: len(self.columns)]):
                self.raw.setItem(r, c, QTableWidgetItem(value))
        self.raw.resizeColumnsToContents()

    def _column_menu(self, position: QPoint) -> None:
        index = self.raw.horizontalHeader().logicalIndexAt(position)
        if not 0 <= index < len(self.columns):
            return
        column = self.columns[index]
        menu = QMenu(self)
        for text, role in (
            (tr("It is the time"), "time"),
            (tr("It is the wall clock"), "wall clock"),
            (tr("It is a signal"), "signal"),
            *[
                (tr("It is the {q}").format(q=tr(t).lower()), n)
                for n, t in QUANTITIES.items()
            ],
            (tr("Ignore it"), "ignore"),
        ):
            action = QAction(text, menu)
            action.triggered.connect(lambda _c=False, r=role: self.assign(column, r))
            menu.addAction(action)
        menu.exec(self.raw.horizontalHeader().mapToGlobal(position))

    def assign(self, column: str, role: str) -> None:
        """Say what a column is (from the menu of its name)."""
        self._quiet = True
        if role == "time":
            _set(self.time_column, column)
            if self.time_kind.currentData() == "rate":
                _set(self.time_kind, "unix")
        elif role == "wall clock":
            _set(self.time_kind, "elapsed")
            _set(self.wall_column, column)
        elif role == "signal":
            self.signal_pattern.clear()
            for i in range(self.signal_list.count()):
                item = self.signal_list.item(i)
                if item.text() == column:
                    item.setCheckState(Qt.CheckState.Checked)
        elif role in QUANTITIES:
            _set(self.environment[role][0], column)
        if role != "signal":
            for i in range(self.signal_list.count()):
                item = self.signal_list.item(i)
                if item.text() == column:
                    item.setCheckState(Qt.CheckState.Unchecked)
        if role != "time" and self.time_column.currentData() == column:
            _set(self.time_column, NONE)
        if role != "wall clock" and self.wall_column.currentData() == column:
            _set(self.wall_column, NONE)
        for name, (chooser, _) in self.environment.items():
            if name != role and chooser.currentData() == column:
                _set(chooser, NONE)
        self._quiet = False
        self._enable()
        self._paint_raw()
        self.schedule()

    def _show_reasons(self) -> None:
        self.reasons.clear()
        data = self.start_from.currentData()
        if isinstance(data, Found):
            item = QTreeWidgetItem(
                [
                    tr("structure"),
                    tr(
                        "The saved structure “{title}” ({place}) matches the files and "
                        "the columns of this folder."
                    ).format(title=data.structure.label, place=PLACES[data.place]),
                ]
            )
            item.setIcon(0, icons.icon("good", self.theme))
            self.reasons.addTopLevelItem(item)
        elif self.proposal is not None and data == "proposal":
            for reason in self.proposal.reasons:
                item = QTreeWidgetItem([tr(reason.topic), reason.evidence])
                shape = "caution" if reason.uncertain else "good"
                item.setIcon(0, icons.icon(shape, self.theme))
                hint = tr("To look at") if reason.uncertain else tr("Clear")
                item.setToolTip(0, hint)
                item.setToolTip(1, reason.evidence)
                self.reasons.addTopLevelItem(item)
        # what the preview's reading said, once per message, after the reasons
        for topic, code, text, count in self.preview_notices:
            evidence = (
                text
                if count == 1
                else tr("{text} (in {n} recordings)").format(text=text, n=count)
            )
            item = QTreeWidgetItem([tr(topic), evidence])
            item.setIcon(0, icons.icon("caution", self.theme))
            item.setToolTip(0, code)
            item.setToolTip(1, f"{code}: {evidence}")
            self.reasons.addTopLevelItem(item)

    def refresh_preview(self) -> None:
        """Read the folder with the structure on screen, in the background."""
        if self.folder is None:
            self.preview_title.setText(tr("Choose a folder to see a preview"))
            return
        chosen, why = self.structure()
        if chosen is None:
            self.preview_title.setText(tr("Not a structure yet: {why}").format(why=why))
            self.done_button.setEnabled(False)
            return
        self.done_button.setEnabled(True)
        self.generation += 1
        generation = self.generation
        folder = self.folder
        limit = None if self.whole.isChecked() else 3
        self.previewing = True
        self.preview_title.setText(tr("Reading…"))

        def work() -> tuple[guess.Preview, list[tables.Part]]:
            return guess.preview(folder, chosen, max_files=limit), tables.plan(
                folder, chosen
            )

        self.tasks.run(
            tr("Previewing an import"),
            work,
            lambda found: self._previewed(generation, *found),
            lambda message, _trace: self._preview_failed(generation, message),
        )

    def _previewed(
        self, generation: int, found: guess.Preview, parts: list[tables.Part]
    ) -> None:
        if generation != self.generation:
            return
        self.previewing = False
        self.preview = found
        self.parts = parts
        self.preview_title.setText(
            tr("What the import would give (first files of each recording)")
            if found.partial
            else tr("What the import would give")
        )
        self.summary.clear()
        for r in found.recordings:
            values = (
                f"{number(r.low_uv)} … {number(r.high_uv)} "
                f"(median {number(r.median_uv)})"
            )
            item = QTreeWidgetItem(
                [
                    r.label,
                    tr(r.role),
                    f"{r.rows}",
                    duration(r.duration_s),
                    guess.describe_rate(r.rate_sps),
                    f"{r.segments}"
                    + (
                        tr(" ({n} gap)").format(n=r.deduced_gaps)
                        if r.deduced_gaps == 1
                        else tr(" ({n} gaps)").format(n=r.deduced_gaps)
                        if r.deduced_gaps
                        else ""
                    ),
                    values,
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, r.node)
            item.setToolTip(
                0,
                tr("{n} file(s); starts {when}").format(
                    n=r.files,
                    when=datetime.fromtimestamp(r.start_t, UTC).strftime(
                        "%Y-%m-%d %H:%M UTC"
                    ),
                ),
            )
            self.summary.addTopLevelItem(item)
        for c in range(self.summary.columnCount()):
            self.summary.resizeColumnToContents(c)
        first = self.summary.topLevelItem(0)
        if first is not None:
            self.summary.setCurrentItem(first)
        self.preview_notices = grouped_notices(found.notices)
        self._show_reasons()
        self._fill_parts()
        self._draw()

    def _preview_failed(self, generation: int, message: str) -> None:
        if generation != self.generation:
            return
        self.previewing = False
        self.preview = None
        self.preview_notices = []
        self._show_reasons()
        self.summary.clear()
        self.plot.clear()
        self.preview_title.setText(
            tr("Nothing could be read: {why}").format(why=message)
        )

    def _fill_parts(self) -> None:
        self._quiet = True
        self.parts_table.setRowCount(len(self.parts))
        proposed = {
            r.node: r for r in (self.preview.recordings if self.preview else ())
        }
        for row, part in enumerate(self.parts):
            source = QTableWidgetItem(part.key or tr("(the folder)"))
            source.setData(Qt.ItemDataRole.UserRole, part.key)
            source.setFlags(source.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.parts_table.setItem(row, 0, source)
            name = self.names.get(part.key, "")
            shown = proposed.get(row + 1)
            cell = QTableWidgetItem(name)
            if shown is not None and not name:
                cell.setToolTip(tr("Now: {label}").format(label=shown.label))
            self.parts_table.setItem(row, 1, cell)
            role = _combo(
                [(tr("living specimen (default)"), "")] + [(tr(r), r) for r in ROLES]
            )
            _set(role, self.roles.get(part.key, ""))
            role.currentIndexChanged.connect(
                lambda _i, k=part.key, box=role: self._role_chosen(k, box.currentData())
            )
            self.parts_table.setCellWidget(row, 2, role)
        self.parts_table.resizeColumnToContents(0)
        self._quiet = False

    def _draw(self) -> None:
        self.plot.clear()
        item = self.summary.currentItem()
        if self.preview is None or item is None:
            return
        node = item.data(0, Qt.ItemDataRole.UserRole)
        shown = next((r for r in self.preview.recordings if r.node == node), None)
        if shown is None or not len(shown.t):
            return
        hours = (shown.t - shown.t[0]) / 3600.0
        self.plot.plot(
            hours, shown.value_uv, pen=pg.mkPen(self.theme.series[0], width=1)
        )

    # ------------------------------------------------------------ finish --

    def finish(self) -> None:
        """Save the structure where chosen and close, ready to import."""
        chosen, why = self.structure()
        if chosen is None:
            self.banner.show_message(why, "problem")
            return
        if self.importing and self.folder is None:
            self.banner.show_message(tr("Choose the folder to import."), "problem")
            return
        where = self.save_where.currentData()
        found: Found
        base = self.based_on
        try:
            if (
                self.importing
                and base is not None
                and base.structure.document() == chosen.document()
            ):
                found = base  # a saved structure, used as it is
            elif not where:
                found = Found(chosen, Place.FILE, None)
            else:
                place = Place(where)
                same = (
                    not self.importing
                    and self.start is not None
                    and self.start.place is place
                    and self.start.structure.name == chosen.name
                )
                found = structure.store(
                    chosen, place, self.project, replace_existing=same
                )
                if (
                    self.start is not None
                    and self.start.place is place
                    and self.start.path is not None
                    and self.start.structure.name != chosen.name
                    and not self.importing
                ):
                    self.start.path.unlink(missing_ok=True)  # renamed while editing
        except structure.StructureError as problem:
            self.banner.show_message(str(problem), "problem")
            return
        name = self.session_name.text().strip() or (
            self.folder.name if self.folder is not None else chosen.name
        )
        self.outcome = Outcome(found, name)
        self.accept()

    def set_theme(self, theme: Theme) -> None:
        """Redraw in another theme."""
        self.theme = theme
        self.plot.setBackground(theme.plot_background)
        self._paint_raw()
        self._show_reasons()
        self._draw()
