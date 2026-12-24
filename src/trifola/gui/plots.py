# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The whole recording, as one picture (design, sections 4 and 10).

The signal on top, with what lies over it: gaps and reboots where the
recording breaks, saturation zones, the initial hours to discard and the
excluded windows. Below it, on the same time axis, the environmental channels
and the marks of the diary.

The initial hours and the excluded windows are edited directly on the
picture: drag the line that ends the initial hours, drag or stretch a window.
Each change is a correction of the review sheet, made when the drag ends.

Ten hours at 20 samples per second are 720 000 points: the signal is drawn
with peak decimation (the minimum and maximum of each screen column), and
only what is in view, so moving and zooming stay fluid.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QCoreApplication, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from trifola.core.model import Interruption, Session
from trifola.core.usnea.words import Quality
from trifola.gui.theme import Theme
from trifola.gui.widgets import FlowLayout

LEFT_AXIS_WIDTH = 76
ENVIRONMENT_CHANNELS = (
    ("temperature_c", "Temp.", "°C"),
    ("humidity_pct", "RH", "%"),
    ("pressure_hpa", "Press.", "hPa"),
    ("light_lux", "Light", "lx"),
)


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("RecordingPlots", text)


def signal_arrays(
    session: Session, node: int, scale: float
) -> tuple[np.ndarray, np.ndarray]:
    """Time and value of a recording, with a break (NaN) at every interruption."""
    samples = session.recordings[node].samples
    t = samples["t_unix"].to_numpy(dtype=np.float64)
    v = samples["value_uv"].to_numpy(dtype=np.float64) / scale
    if len(t) < 2:
        return t, v
    boot = samples["boot"].to_numpy(dtype=np.int64)
    number = samples["sample"].to_numpy(dtype=np.int64)
    breaks = (
        np.flatnonzero((boot[1:] != boot[:-1]) | (number[1:] - number[:-1] != 1)) + 1
    )
    if len(breaks) == 0:
        return t, v
    return np.insert(t, breaks, np.nan), np.insert(v, breaks, np.nan)


def saturation_zones(session: Session, node: int) -> list[tuple[float, float]]:
    """Start and end times of each run of saturated samples."""
    samples = session.recordings[node].samples
    flagged = (
        samples["quality"].to_numpy(dtype=np.int64) & int(Quality.SATURATION)
    ) != 0
    if not flagged.any():
        return []
    t = samples["t_unix"].to_numpy(dtype=np.float64)
    edges = np.flatnonzero(np.diff(np.concatenate(([0], flagged.astype(np.int8), [0]))))
    return [
        (float(t[a]), float(t[b - 1]))
        for a, b in zip(edges[::2], edges[1::2], strict=True)
    ]


def _tint(colour: str, alpha: int = 255) -> QColor:
    tinted = QColor(colour)
    tinted.setAlpha(alpha)
    return tinted


class RecordingPlots(QWidget):
    """The picture of one recording, with editable initial hours and windows."""

    transient_edited = Signal(float)
    excluded_edited = Signal(list)

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=False, useOpenGL=False)
        self.theme = theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.canvas = pg.GraphicsLayoutWidget()
        self.canvas.setFocusPolicy(self.canvas.focusPolicy())
        layout.addWidget(self.canvas, 1)
        legend = QWidget()
        self.legend = FlowLayout(legend, spacing=16)
        self.legend.setContentsMargins(2, 2, 2, 8)
        layout.addWidget(legend)
        self.session: Session | None = None
        self.node: int | None = None
        self.start_t = 0.0
        self.end_t = 0.0
        self.signal_plot: pg.PlotItem | None = None
        self.transient_line: pg.InfiniteLine | None = None
        self.transient_band: pg.LinearRegionItem | None = None
        self.windows: list[tuple[pg.LinearRegionItem, str]] = []
        self.stacked: list[pg.PlotItem] = []
        self._quiet = False
        self.set_theme(theme)

    # ------------------------------------------------------------- theme --

    def set_theme(self, theme: Theme) -> None:
        """Redraw in another theme."""
        self.theme = theme
        self.canvas.setBackground(theme.plot_background)
        self._build_legend()
        if self.session is not None and self.node is not None:
            excluded = [[*w.getRegion(), reason] for w, reason in self.windows]
            seconds = self._transient_seconds()
            self.show_recording(self.session, self.node)
            self.set_overlays(seconds, excluded)

    def _build_legend(self) -> None:
        while self.legend.count():
            item = self.legend.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        t = self.theme
        entries = (
            (t.transient_tint, tr("Initial hours to discard (drag the line)")),
            (t.excluded_tint, tr("Excluded window")),
            (t.gap_tint, tr("Gap")),
            (t.problem, tr("Reboot")),
            (t.saturation_tint, tr("Saturation")),
        )
        for colour, text in entries:
            entry = QWidget()
            row = QHBoxLayout(entry)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            swatch = QLabel()
            swatch.setFixedSize(14, 10)
            swatch.setStyleSheet(
                f"background: {colour}; border: 1px solid {t.line_strong};"
                "border-radius: 2px;"
            )
            words = QLabel(text)
            words.setObjectName("caption")
            row.addWidget(swatch)
            row.addWidget(words)
            self.legend.addWidget(entry)

    # ------------------------------------------------------------- build --

    def clear(self) -> None:
        """Show nothing."""
        self.canvas.clear()
        self.session = None
        self.node = None
        self.signal_plot = None
        self.transient_line = None
        self.transient_band = None
        self.windows = []

    def _axis_style(self, plot: pg.PlotItem) -> None:
        t = self.theme
        for name in ("left", "bottom"):
            axis = plot.getAxis(name)
            axis.setPen(pg.mkPen(t.line_strong))
            axis.setTextPen(pg.mkPen(t.text_muted))
        plot.getAxis("left").setWidth(LEFT_AXIS_WIDTH)
        plot.showGrid(x=True, y=True, alpha=0.25)
        self.stacked.append(plot)

    def show_recording(self, session: Session, node: int) -> None:
        """Draw a recording of a session."""
        self.canvas.clear()
        self.windows = []
        self.stacked = []
        self.session, self.node = session, node
        recording = session.recordings[node]
        t = self.theme
        unit = recording.display_unit or "uV"
        scale = 1000.0 if unit == "mV" else 1.0
        x, y = signal_arrays(session, node, scale)
        finite = x[np.isfinite(x)]
        self.start_t = float(finite[0]) if len(finite) else session.start_t
        self.end_t = float(finite[-1]) if len(finite) else self.start_t

        plot = self.canvas.addPlot(
            row=0, col=0, axisItems={"bottom": pg.DateAxisItem()}
        )
        self._axis_style(plot)
        plot.setLabel("left", "mV" if unit == "mV" else "µV")
        plot.setMenuEnabled(False)
        # the time range is known now: set it before anything is drawn, so
        # that the first picture is already the final one
        plot.enableAutoRange(x=False)
        plot.setXRange(self.start_t, self.end_t, padding=0.01)
        curve = plot.plot(x, y, pen=pg.mkPen(t.series[0], width=1), connect="finite")
        curve.setDownsampling(auto=True, method="peak")
        curve.setClipToView(True)
        curve.setZValue(10)
        self.signal_plot = plot
        self._interruptions(session, node, plot)
        for start, end in saturation_zones(session, node):
            band = pg.LinearRegionItem(
                (start, end),
                movable=False,
                brush=_tint(t.saturation_tint),
                pen=pg.mkPen(None),
            )
            band.setZValue(-5)
            band.setToolTip(tr("Saturation"))
            plot.addItem(band)
        self._transient_items(plot)

        row = 1
        for column, name, channel_unit in ENVIRONMENT_CHANNELS:
            series = [
                (n, e.data)
                for n, e in sorted(session.environment.items())
                if column in e.data.columns and e.data[column].notna().any()
            ]
            if not series:
                continue
            small = self.canvas.addPlot(
                row=row, col=0, axisItems={"bottom": pg.DateAxisItem()}
            )
            self._axis_style(small)
            small.setMenuEnabled(False)
            small.setLabel("left", f"{tr(name)} ({channel_unit})")
            for index, (_number, data) in enumerate(series):
                small.plot(
                    data["t_unix"].to_numpy(dtype=np.float64),
                    data[column].to_numpy(dtype=np.float64),
                    pen=pg.mkPen(t.series[(index + 1) % 3], width=1.2),
                    connect="finite",
                )
            small.setXLink(plot)
            small.setMaximumHeight(110)
            row += 1
        if session.diary:
            diary = self.canvas.addPlot(
                row=row, col=0, axisItems={"bottom": pg.DateAxisItem()}
            )
            self._axis_style(diary)
            diary.setMenuEnabled(False)
            diary.getAxis("left").setStyle(showValues=False)
            diary.getAxis("left").setTicks([[]])
            diary.setLabel("left", tr("Diary"))
            diary.setMaximumHeight(60)
            diary.setMouseEnabled(y=False)
            marks = pg.ScatterPlotItem(
                x=[e.t_unix for e in session.diary],
                y=[0.0] * len(session.diary),
                data=[f"{e.time}  {e.category}: {e.text}" for e in session.diary],
                symbol="t1",
                size=11,
                pen=pg.mkPen(t.text_muted),
                brush=pg.mkBrush(t.text_faint),
                hoverable=True,
                tip=lambda x, y, data: str(data),
            )
            diary.addItem(marks)
            diary.setYRange(-1, 1)
            diary.setXLink(plot)
        for upper in self.stacked[:-1]:  # one time axis, under the last plot
            upper.getAxis("bottom").setStyle(showValues=False)
            upper.getAxis("bottom").setHeight(6)
        plot.setXRange(self.start_t, self.end_t, padding=0.01)

    def _interruptions(self, session: Session, node: int, plot: pg.PlotItem) -> None:
        t = self.theme
        segments = session.recordings[node].segments
        for before, after in pairwise(segments):
            if after.after is Interruption.REBOOT:
                line = pg.InfiniteLine(
                    after.start_t,
                    angle=90,
                    movable=False,
                    pen=pg.mkPen(
                        t.problem, width=1.2, style=pg.QtCore.Qt.PenStyle.DashLine
                    ),
                    label=tr("reboot"),
                    labelOpts={"position": 0.95, "color": t.problem},
                )
                plot.addItem(line)
                continue
            band = pg.LinearRegionItem(
                (before.end_t, after.start_t),
                movable=False,
                brush=_tint(t.gap_tint),
                pen=pg.mkPen(None),
            )
            band.setZValue(-6)
            declared = after.after is Interruption.GAP
            band.setToolTip(
                tr("Declared gap") if declared else tr("Gap not declared in buchi.csv")
            )
            if not declared:
                for edge in band.lines:
                    edge.setPen(pg.mkPen(t.problem, width=1))
            plot.addItem(band)

    def _transient_items(self, plot: pg.PlotItem) -> None:
        t = self.theme
        self.transient_band = pg.LinearRegionItem(
            (self.start_t, self.start_t),
            movable=False,
            brush=_tint(t.transient_tint),
            pen=pg.mkPen(None),
        )
        self.transient_band.setZValue(-4)
        self.transient_band.setToolTip(tr("Initial hours to discard"))
        plot.addItem(self.transient_band)
        self.transient_line = pg.InfiniteLine(
            self.start_t,
            angle=90,
            movable=True,
            pen=pg.mkPen(t.caution, width=2),
            hoverPen=pg.mkPen(t.caution, width=3),
            bounds=(self.start_t, self.end_t),
            label=tr("discard"),
            labelOpts={
                "position": 0.92,
                "color": t.caution,
                "anchors": [(0, 0.5), (0, 0.5)],
            },
        )
        self.transient_line.setZValue(20)
        self.transient_line.sigPositionChanged.connect(self._transient_moving)
        self.transient_line.sigPositionChangeFinished.connect(self._transient_done)
        plot.addItem(self.transient_line)

    # ----------------------------------------------------------- overlays --

    def _transient_seconds(self) -> float:
        if self.transient_line is None:
            return 0.0
        return max(0.0, float(self.transient_line.value()) - self.start_t)

    def set_overlays(self, transient_s: float, excluded: list[Any]) -> None:
        """Show the sheet's initial hours and windows, without echoing edits."""
        if self.signal_plot is None:
            return
        self._quiet = True
        try:
            if self.transient_line is not None:
                end = min(self.end_t, self.start_t + float(transient_s))
                self.transient_line.setValue(end)
                self._transient_moving()
            for window, _reason in self.windows:
                self.signal_plot.removeItem(window)
            self.windows = []
            for start, end, reason in excluded:
                self._add_window(float(start), float(end), str(reason))
        finally:
            self._quiet = False

    def _add_window(self, start: float, end: float, reason: str) -> pg.LinearRegionItem:
        assert self.signal_plot is not None
        t = self.theme
        window = pg.LinearRegionItem(
            (start, end),
            movable=True,
            brush=_tint(t.excluded_tint),
            hoverBrush=_tint(t.excluded_tint),
            pen=pg.mkPen(t.accent, width=1.2),
            bounds=(self.start_t, self.end_t),
        )
        window.setZValue(-3)
        window.setToolTip(tr("Excluded: {reason}").format(reason=reason))
        window.sigRegionChangeFinished.connect(self._windows_done)
        self.signal_plot.addItem(window)
        self.windows.append((window, reason))
        return window

    def add_window_in_view(self, reason: str) -> None:
        """Add an excluded window in the middle of what is in view."""
        if self.signal_plot is None:
            return
        (left, right), _ = self.signal_plot.viewRange()
        left, right = max(left, self.start_t), min(right, self.end_t)
        middle, half = (left + right) / 2, max((right - left) * 0.05, 1.0)
        self._add_window(middle - half, middle + half, reason)
        self._windows_done()

    def _transient_moving(self, *_: object) -> None:
        if self.transient_line is not None and self.transient_band is not None:
            self.transient_band.setRegion(
                (self.start_t, float(self.transient_line.value()))
            )

    def _transient_done(self, *_: object) -> None:
        if not self._quiet:
            self.transient_edited.emit(self._transient_seconds())

    def _windows_done(self, *_: object) -> None:
        if not self._quiet:
            self.excluded_edited.emit(
                [[*map(float, w.getRegion()), reason] for w, reason in self.windows]
            )
