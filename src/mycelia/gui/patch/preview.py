"""The preview under the canvas: what the selected node produced.

A table is shown as a table and, when it has numeric columns, as an
interactive plot; a figure as an image; a number or a verdict in words; a
report section or a report as the document it is. Large tables show their
first rows only, and say so.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import (
    QAbstractTableModel,
    QCoreApplication,
    QModelIndex,
    QPersistentModelIndex,
    Qt,
    QUrl,
)
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QStackedWidget,
    QTableView,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mycelia.gui.theme import Theme
from mycelia.gui.widgets import EmptyState, label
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
        return 0 if parent.isValid() else len(self.frame)

    def columnCount(  # noqa: N802 - Qt's name
        self, parent: QModelIndex | QPersistentModelIndex = NO_PARENT
    ) -> int:
        return 0 if parent.isValid() else len(self.frame.columns)

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = 0) -> Any:
        if role != Qt.ItemDataRole.DisplayRole or not index.isValid():
            return None
        value = self.frame.iat[index.row(), index.column()]
        if isinstance(value, float):
            return f"{value:.6g}"
        return str(value)

    def headerData(  # noqa: N802 - Qt's name
        self, section: int, orientation: Qt.Orientation, role: int = 0
    ) -> Any:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            name = str(self.frame.columns[section])
            unit = self.units.get(name)
            return f"{name} ({unit})" if unit else name
        return str(section + 1)


def section_markdown(section: ReportSection) -> str:
    """A report section as Markdown, figures included."""
    parts = [f"## {section.title}", ""]
    if section.text:
        # the text is written with line breaks that matter: keep them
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


class Preview(QWidget):
    """The output of the selected node."""

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.folder: Path | None = None
        self.descriptors: dict[str, Any] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        head = QHBoxLayout()
        self.title = label(tr("Preview"), "subheading")
        head.addWidget(self.title)
        head.addStretch(1)
        self.pins = QComboBox()
        self.pins.setAccessibleName(tr("Output to preview"))
        self.pins.activated.connect(lambda _i: self._show_pin())
        head.addWidget(self.pins)
        layout.addLayout(head)
        self.pages = QStackedWidget()
        self.empty = EmptyState(
            tr("Nothing to preview"), tr("Select a node that has run.")
        )
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image_scroll = QScrollArea()
        image_scroll.setWidgetResizable(True)
        image_scroll.setWidget(self.image)
        self.image_scroll = image_scroll
        self.table_tabs = QTabWidget()
        self.table = QTableView()
        self.table.setAlternatingRowColors(False)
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
        self.plot = pg.PlotWidget()
        self.plot.setMenuEnabled(False)
        plot_layout.addWidget(self.plot, 1)
        self.table_tabs.addTab(plot_page, tr("Plot"))
        for page in (self.empty, self.text, image_scroll, self.table_tabs):
            self.pages.addWidget(page)
        layout.addWidget(self.pages, 1)
        self.frame: Any = None
        self.set_theme(theme)
        self.show_folder(None, "")

    def set_theme(self, theme: Theme) -> None:
        """Redraw in another theme."""
        self.theme = theme
        self.plot.setBackground(theme.plot_background)
        for name in ("left", "bottom"):
            axis = self.plot.getAxis(name)
            axis.setPen(pg.mkPen(theme.line_strong))
            axis.setTextPen(pg.mkPen(theme.text_muted))
        self._plot()

    def show_folder(self, folder: Path | None, key: str) -> None:
        """Show the outputs stored in a result folder (or nothing)."""
        self.folder = folder
        self.descriptors = {}
        self.pins.clear()
        self.title.setText(tr("Preview") + (f" · {key}" if key else ""))
        if folder is not None:
            try:
                self.descriptors = json.loads(
                    (folder / "outputs.json").read_text("utf-8")
                )
            except (OSError, json.JSONDecodeError):
                self.descriptors = {}
        for pin, descriptor in self.descriptors.items():
            self.pins.addItem(f"{pin} · {descriptor.get('type', '')}", pin)
        self.pins.setVisible(self.pins.count() > 1)
        if not self.descriptors:
            self.empty.text.setText(
                tr("Select a node that has run.") if key else tr("Select a node.")
            )
            self.pages.setCurrentWidget(self.empty)
            return
        self._show_pin()

    def _show_pin(self) -> None:
        pin = self.pins.currentData()
        if pin is None or self.folder is None:
            return
        try:
            value = decode(self.descriptors[pin], self.folder)
        except Exception as problem:  # a damaged result must not break the window
            self.text.setPlainText(
                tr("This output cannot be read: {why}").format(why=problem)
            )
            self.pages.setCurrentWidget(self.text)
            return
        self.show_value(value)

    def show_value(self, value: Any) -> None:
        """Show one value, by its kind."""
        if isinstance(value, Table):
            self._show_table(value)
        elif isinstance(value, Figure):
            pixmap = QPixmap(str(value.path))
            if pixmap.isNull():
                self.text.setPlainText(str(value.path))
                self.pages.setCurrentWidget(self.text)
                return
            width = max(300, self.image_scroll.viewport().width() - 20)
            self.image.setPixmap(
                pixmap.scaledToWidth(
                    min(width, pixmap.width()),
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            self.image.setToolTip(value.title or str(value.path))
            self.pages.setCurrentWidget(self.image_scroll)
        elif isinstance(value, ReportSection):
            self.text.document().setBaseUrl(QUrl.fromLocalFile(str(self.folder) + "/"))
            self.text.setMarkdown(section_markdown(value))
            self.pages.setCurrentWidget(self.text)
        elif isinstance(value, Report):
            main = value.folder / value.main
            self.text.setSearchPaths([str(value.folder)])
            self.text.document().setBaseUrl(QUrl.fromLocalFile(str(value.folder) + "/"))
            self.text.setMarkdown(main.read_text(encoding="utf-8", errors="replace"))
            self.pages.setCurrentWidget(self.text)
        elif isinstance(value, Scalar):
            words = f"**{value.value}** {value.unit}"
            if value.uncertainty is not None:
                words += f" ± {value.uncertainty}"
            if value.note:
                words += f"\n\n{value.note}"
            self.text.setMarkdown(words)
            self.pages.setCurrentWidget(self.text)
        elif isinstance(value, Verdict):
            lines = [f"**{value.test}: {value.outcome}**", ""]
            if value.statistic is not None:
                lines.append(f"- statistic {value.statistic:.6g}")
            if value.p is not None:
                lines.append(
                    f"- p = {value.p:.4g}"
                    + (f" ({value.correction})" if value.correction else "")
                )
            lines.append(
                "- "
                + (
                    tr("power checked")
                    if value.power_checked
                    else tr("power not checked")
                )
            )
            lines += [f"- {c}" for c in value.caveats]
            self.text.setMarkdown("\n".join(lines))
            self.pages.setCurrentWidget(self.text)
        elif isinstance(value, Data):
            text = json.dumps(value.content, indent=2, ensure_ascii=False)
            self.text.setPlainText(f"{value.type}\n\n{text[:200_000]}")
            self.pages.setCurrentWidget(self.text)
        else:
            self.text.setPlainText(repr(value))
            self.pages.setCurrentWidget(self.text)

    def _show_table(self, value: Table) -> None:
        rows = value.data.num_rows
        frame = value.data.slice(0, ROW_LIMIT).to_pandas()
        self.frame = frame
        self.table.setModel(FrameModel(frame, value.units))
        note = tr("{n} rows, {c} columns").format(n=rows, c=value.data.num_columns)
        if rows > ROW_LIMIT:
            note += " · " + tr("showing the first {k}").format(k=ROW_LIMIT)
        self.table_note.setText(note)
        numeric = [
            str(c) for c in frame.columns if np.issubdtype(frame[c].dtype, np.number)
        ]
        self.column.clear()
        for name in numeric[1:] or numeric:
            self.column.addItem(name)
        self.table_tabs.setTabEnabled(1, bool(numeric))
        self.pages.setCurrentWidget(self.table_tabs)
        self._plot()

    def _plot(self) -> None:
        if not hasattr(self, "plot"):
            return
        self.plot.clear()
        frame = self.frame
        name = self.column.currentText()
        if frame is None or not name:
            return
        numeric = [
            str(c) for c in frame.columns if np.issubdtype(frame[c].dtype, np.number)
        ]
        y = frame[name].to_numpy(dtype=float)
        x = (
            frame[numeric[0]].to_numpy(dtype=float)
            if numeric and numeric[0] != name
            else np.arange(len(y), dtype=float)
        )
        curve = self.plot.plot(x, y, pen=pg.mkPen(self.theme.series[0], width=1.2))
        curve.setDownsampling(auto=True, method="peak")
        curve.setClipToView(True)
        self.plot.setLabel(
            "bottom", numeric[0] if numeric and numeric[0] != name else tr("row")
        )
        self.plot.setLabel("left", name)
