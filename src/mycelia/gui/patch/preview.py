# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The preview under the canvas: what the selected node produced.

The title says which node, by the name people know it by (*Load session*,
not ``load_session``). Each kind of value has its own page, in the
program's style (:mod:`mycelia.gui.pages`): a table of numbers opens on an
overview (what it is, its meta, its columns) beside the table itself and a
plot drawn for its kind (a recording against time, events as points, Allan
curves and spectra on logarithmic axes); several recordings can be looked at
one by one; a figure fits the width of the panel; a verdict, a number, a
report section or a report read as they will in the report. Large tables
show their first rows only, and say so.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from pandas.api.types import is_bool_dtype, is_numeric_dtype
from PySide6.QtCore import (
    QAbstractTableModel,
    QCoreApplication,
    QModelIndex,
    QPersistentModelIndex,
    Qt,
    Signal,
)
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QStackedWidget,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mycelia.gui import pages
from mycelia.gui.charts import ChartView
from mycelia.gui.rich import RichView
from mycelia.gui.theme import Theme
from mycelia.gui.widgets import EmptyState, label
from mycelia_sdk import charts
from mycelia_sdk.series import (
    AllanCurve,
    Events,
    Recording,
    RecordingSet,
    Spectrum,
    Tabular,
)
from mycelia_sdk.values import (
    Data,
    Figure,
    Report,
    ReportSection,
    Scalar,
    Table,
    Verdict,
    decode,
)

ROW_LIMIT = 5000
NO_PARENT = QModelIndex()


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("Preview", text)


class FrameModel(QAbstractTableModel):
    """A read-only table over a pandas data frame."""

    def __init__(self, frame: Any, units: dict[str, str]) -> None:
        super().__init__()
        self.frame = frame
        self.units = units

    def rowCount(  # noqa: N802 - Qt's name
        self, parent: QModelIndex | QPersistentModelIndex = NO_PARENT
    ) -> int:
        """The rows shown."""
        return 0 if parent.isValid() else len(self.frame)

    def columnCount(  # noqa: N802 - Qt's name
        self, parent: QModelIndex | QPersistentModelIndex = NO_PARENT
    ) -> int:
        """The columns."""
        return 0 if parent.isValid() else len(self.frame.columns)

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = 0) -> Any:
        """A cell, numbers to six significant digits and aligned right."""
        if not index.isValid():
            return None
        value = self.frame.iat[index.row(), index.column()]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if isinstance(value, int | float | np.number):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return None
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if isinstance(value, float | np.floating):
            return "—" if value != value else f"{value:.6g}"
        return str(value)

    def headerData(  # noqa: N802 - Qt's name
        self, section: int, orientation: Qt.Orientation, role: int = 0
    ) -> Any:
        """Column names with their units; row numbers from one."""
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            name = str(self.frame.columns[section])
            unit = self.units.get(name)
            return f"{name} ({'µV' if unit == 'uV' else unit})" if unit else name
        return str(section + 1)


def section_markdown(section: ReportSection) -> str:
    """A report section as Markdown, figures included (for files and tests)."""
    parts = [f"## {section.title}", ""]
    if section.text:
        parts += ["  \n".join(section.text.splitlines()), ""]
    if section.key_numbers:
        parts += ["| | |", "| --- | --- |"]
        parts += [f"| {k} | {v} |" for k, v in section.key_numbers]
        parts.append("")
    for figure in section.figures:
        parts += [f"![{figure.title}]({figure.path.as_posix()})", ""]
    skip = section.meta.get("skip_reason") if section.meta else None
    if skip:
        parts += [f"*{skip}*", ""]
    return "\n".join(parts)


# what each kind of table is plotted as: x column, y column, log axes, points
PLOTS: dict[type, tuple[str, str, bool, bool]] = {
    Recording: ("t", "value_uv", False, False),
    Events: ("t_start", "amplitude_uv", False, True),
    AllanCurve: ("tau_s", "adev", True, False),
}


class Preview(QWidget):
    """The output of the selected node."""

    shown = Signal()
    """The panel came into view: what it shows is looked up again then."""

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.folder: Path | None = None
        self.descriptors: dict[str, Any] = {}
        self.labels: dict[str, str] = {}
        self.value: Any = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        head = QHBoxLayout()
        self.head = head  # where the panel's buttons go
        self.title = label(tr("Preview"), "subheading")
        head.addWidget(self.title)
        head.addStretch(1)
        self.member = QComboBox()
        self.member.setAccessibleName(tr("Recording to look at"))
        self.member.activated.connect(lambda _i: self._show_member())
        head.addWidget(self.member)
        self.pins = QComboBox()
        self.pins.setAccessibleName(tr("Output to preview"))
        self.pins.activated.connect(lambda _i: self._show_pin())
        head.addWidget(self.pins)
        layout.addLayout(head)
        self.pages = QStackedWidget()
        self.empty = EmptyState(
            tr("Nothing to preview"), tr("Select a node that has run.")
        )
        self.text = RichView(theme)
        self.table_tabs = QTabWidget()
        self.table_tabs.setDocumentMode(True)
        self.overview = RichView(theme)
        self.table_tabs.addTab(self.overview, tr("Overview"))
        self.table = QTableView()
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(22)
        table_page = QWidget()
        table_layout = QVBoxLayout(table_page)
        table_layout.setContentsMargins(0, 4, 0, 0)
        self.table_note = label("", "caption")
        table_layout.addWidget(self.table, 1)
        table_layout.addWidget(self.table_note)
        self.table_tabs.addTab(table_page, tr("Table"))
        plot_page = QWidget()
        plot_layout = QVBoxLayout(plot_page)
        plot_layout.setContentsMargins(0, 4, 0, 0)
        choose = QHBoxLayout()
        choose.addWidget(label(tr("Column"), "caption"))
        self.column = QComboBox()
        self.column.activated.connect(lambda _i: self._plot())
        choose.addWidget(self.column)
        choose.addStretch(1)
        plot_layout.addLayout(choose)
        self.plot = ChartView(theme)  # zoom, values under the pointer, saving
        plot_layout.addWidget(self.plot, 1)
        self.table_tabs.addTab(plot_page, tr("Plot"))
        # a figure that comes with its chart opens live, its image one click away
        self.figure_chart = ChartView(theme)
        for page in (self.empty, self.text, self.table_tabs, self.figure_chart):
            self.pages.addWidget(page)
        layout.addWidget(self.pages, 1)
        self.frame: Any = None
        self.tabular: Tabular | Table | None = None
        self.set_theme(theme)
        self.show_folder(None, "")

    def set_theme(self, theme: Theme) -> None:
        """Redraw in another theme."""
        self.theme = theme
        self.text.set_theme(theme)
        self.overview.set_theme(theme)
        self.plot.set_theme(theme)
        self.figure_chart.set_theme(theme)
        if self.value is not None:
            self.show_value(self.value)

    # ------------------------------------------------------------ show --

    def show_folder(
        self,
        folder: Path | None,
        key: str,
        name: str = "",
        labels: dict[str, str] | None = None,
    ) -> None:
        """Show the outputs stored in a result folder (or nothing).

        Args:
            folder: The node's result folder, if it has one.
            key: The node's key in the patch.
            name: The node's name, as people know it (its key if not given).
            labels: The output pins' labels, by pin.
        """
        self.folder = folder
        self.descriptors = {}
        self.labels = dict(labels or {})
        self.value = None
        self.pins.clear()
        self.member.hide()
        shown_name = name or key
        self.title.setText(tr("Preview") + (f" · {shown_name}" if shown_name else ""))
        self.title.setToolTip(key if name and name != key else "")
        if folder is not None:
            try:
                self.descriptors = json.loads(
                    (folder / "outputs.json").read_text("utf-8")
                )
            except (OSError, json.JSONDecodeError):
                self.descriptors = {}
        for pin, descriptor in self.descriptors.items():
            kind = descriptor.get("type", "")
            self.pins.addItem(f"{self.labels.get(pin) or pin} · {kind}", pin)
        self.pins.setVisible(self.pins.count() > 1)
        if not self.descriptors:
            self.empty.text.setText(
                tr("Select a node that has run.") if key else tr("Select a node.")
            )
            self.pages.setCurrentWidget(self.empty)
            return
        self._show_pin()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt's name
        """Coming into view (its panel opened), show the selection's result."""
        super().showEvent(event)
        self.shown.emit()

    def choose_pin(self, pin: str) -> None:
        """Show one output among those of the node."""
        index = self.pins.findData(pin)
        if index >= 0 and index != self.pins.currentIndex():
            self.pins.setCurrentIndex(index)
            self._show_pin()

    def _show_pin(self) -> None:
        pin = self.pins.currentData()
        if pin is None or self.folder is None:
            return
        try:
            value = decode(self.descriptors[pin], self.folder)
        except Exception as problem:  # a damaged result must not break the window
            self.text.show_page(
                pages.problem_page(
                    self.theme, tr("This output cannot be read"), str(problem)
                )
            )
            self.pages.setCurrentWidget(self.text)
            return
        self.show_value(value)

    def show_value(self, value: Any) -> None:
        """Show one value, by its kind."""
        self.value = value
        self.member.hide()
        base = self.folder
        if isinstance(value, RecordingSet):
            self.member.clear()
            for i, recording in enumerate(value.recordings):
                self.member.addItem(recording.label or f"#{i + 1}", i)
            self.member.setVisible(len(value.recordings) > 0)
            self.overview.show_page(pages.recording_set_page(self.theme, value))
            if value.recordings:
                self._show_tabular(value.recordings[0], overview=False)
            self.table_tabs.setCurrentIndex(0)
            self.pages.setCurrentWidget(self.table_tabs)
        elif isinstance(value, Tabular | Table):
            self._show_tabular(value)
            self.pages.setCurrentWidget(self.table_tabs)
        elif isinstance(value, Figure):
            if not self._show_figure_chart(value):
                self.text.show_page(pages.figure_page(self.theme, value))
                self.pages.setCurrentWidget(self.text)
        elif isinstance(value, ReportSection):
            self.text.show_page(pages.section_page(self.theme, value, base), base)
            self.pages.setCurrentWidget(self.text)
        elif isinstance(value, Report):
            text, folder = pages.report_page(self.theme, value)
            self.text.show_markdown(text, folder)
            self.pages.setCurrentWidget(self.text)
        elif isinstance(value, Scalar):
            self.text.show_page(pages.scalar_page(self.theme, value))
            self.pages.setCurrentWidget(self.text)
        elif isinstance(value, Verdict):
            self.text.show_page(pages.verdict_page(self.theme, value))
            self.pages.setCurrentWidget(self.text)
        elif isinstance(value, Data):
            self.text.show_page(pages.data_page(self.theme, value))
            self.pages.setCurrentWidget(self.text)
        else:
            self.text.show_page(
                pages.problem_page(
                    self.theme,
                    tr("No view for this kind of value"),
                    f"{type(value).__name__}: {str(value)[:2000]}",
                )
            )
            self.pages.setCurrentWidget(self.text)

    def _show_figure_chart(self, value: Figure) -> bool:
        """Open a figure live, if it comes with its chart."""
        path = charts.chart_of(value.alternates)
        if path is None:
            return False
        try:
            chart = charts.read(path)
        except (OSError, ValueError, KeyError, TypeError):
            return False
        image = RichView(self.theme)
        image.show_page(pages.figure_page(self.theme, value))
        self.figure_chart.show_chart(chart, image)
        self.pages.setCurrentWidget(self.figure_chart)
        return True

    def _show_member(self) -> None:
        if isinstance(self.value, RecordingSet):
            index = self.member.currentData()
            if index is not None and 0 <= index < len(self.value.recordings):
                self._show_tabular(self.value.recordings[index], overview=False)
                if self.table_tabs.currentIndex() == 0:
                    self.table_tabs.setCurrentIndex(2)

    def _show_tabular(self, value: Tabular | Table, overview: bool = True) -> None:
        self.tabular = value
        if overview:
            self.overview.show_page(pages.tabular_page(self.theme, value))
        rows = value.data.num_rows
        frame = value.data.slice(0, ROW_LIMIT).to_pandas()
        self.frame = frame
        units = value.units if isinstance(value, Table) else self._units(value)
        self.table.setModel(FrameModel(frame, units))
        note = tr("{n} row(s), {c} column(s)").format(n=rows, c=value.data.num_columns)
        if rows > ROW_LIMIT:
            note += " · " + tr("showing the first {k}").format(k=ROW_LIMIT)
        self.table_note.setText(note)
        numeric = [
            str(c)
            for c in frame.columns
            if is_numeric_dtype(frame[c].dtype) and not is_bool_dtype(frame[c].dtype)
        ]
        self.column.clear()
        preferred = self._preferred(value)
        for name in numeric[1:] or numeric:
            self.column.addItem(name)
        if preferred and self.column.findText(preferred[1]) >= 0:
            self.column.setCurrentIndex(self.column.findText(preferred[1]))
        self.table_tabs.setTabEnabled(2, bool(numeric))
        self._plot()

    @staticmethod
    def _units(value: Tabular) -> dict[str, str]:
        unit = str(value.meta.get("unit", "uV"))
        return {
            "t": "s",
            "t_start": "s",
            "t_end": "s",
            "duration_s": "s",
            "value_uv": "uV",
            "amplitude_uv": "uV",
            "tau_s": "s",
            "adev": unit,
            "frequency_hz": "Hz",
            "value": unit,
        }

    @staticmethod
    def _preferred(value: Any) -> tuple[str, str, bool, bool] | None:
        for kind, plan in PLOTS.items():
            if isinstance(value, kind):
                return plan
        if isinstance(value, Spectrum):
            column = "asd" if "asd" in value.data.column_names else "psd"
            return ("frequency_hz", column, True, False)
        return None

    def _plot(self) -> None:
        if not hasattr(self, "plot"):
            return
        frame = self.frame
        name = self.column.currentText()
        if frame is None or not name:
            self.plot.clear()
            return
        numeric = [
            str(c)
            for c in frame.columns
            if is_numeric_dtype(frame[c].dtype) and not is_bool_dtype(frame[c].dtype)
        ]
        plan = self._preferred(self.tabular)
        x_name = (
            plan[0]
            if plan and plan[0] in frame.columns and plan[0] != name
            else (numeric[0] if numeric and numeric[0] != name else "")
        )
        logarithmic = bool(plan and plan[2] and name == plan[1])
        points = bool(plan and plan[3] and name == plan[1])
        whole = self.tabular.data if self.tabular is not None else None

        def column(title: str) -> np.ndarray:
            # the plot draws every row (the table shows the first ones only)
            if whole is not None and title in whole.column_names:
                return np.asarray(
                    whole.column(title).to_numpy(zero_copy_only=False), dtype=float
                )
            return np.asarray(frame[title].to_numpy(dtype=float))

        y = column(name)
        x = column(x_name) if x_name else np.arange(len(y), dtype=float)
        x_label = x_name or tr("row")
        if x_name in ("t", "t_start") and len(x):
            x = (x - x[0]) / 3600.0
            x_label = tr("hours from the start")
        if logarithmic:
            keep = (x > 0) & (y > 0)
            x, y = x[keep], y[keep]
        series = charts.Series(
            "points" if points else "line",
            x,
            y,
            label=name,
            colour="series0",
            size=4.0,
            marker="o" if points else "",
        )
        panel = charts.Panel(
            0,
            0,
            x_label=x_label,
            y_label=name,
            x_log=logarithmic,
            y_log=logarithmic,
            series=(series,),
        )
        self.plot.show_chart(charts.Chart(panels=(panel,)))
