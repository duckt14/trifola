# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Interactive charts, in the theme's colours (Stage 5).

A :class:`ChartView` draws a :class:`mycelia_sdk.charts.Chart` with
pyqtgraph, the library the Data section already uses:

* the wheel and a drag zoom and move (on an axis, along that axis only); a
  double-click, or *Reset view*, brings back the view of the figure;
* a cross follows the pointer and says, for each curve of the panel, its
  value there;
* a click on a name in the legend hides that curve, a second click shows it;
* *Save view…* writes the view in sight, as it is, as PNG or SVG;
* inside a page that scrolls (a report), the wheel scrolls the page and
  Ctrl (⌘ on the Mac) with the wheel zooms;
* *Image* shows the figure's own picture, the one exports and print use;
  the button then reads *Live chart*, the way back.

The figure's palette is drawn in the theme's tones: its three series
colours become the theme's, its inks the theme's text colours, its warning
red the theme's. Panels sharing a time axis zoom together.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainterPath,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QFileDialog,
    QGraphicsPathItem,
    QHBoxLayout,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mycelia.gui.theme import Theme
from mycelia.gui.widgets import label
from mycelia_sdk.charts import Chart, Heatmap, Label, Panel, Series

_ZOOM_KEY = "\u2318" if sys.platform == "darwin" else "Ctrl"


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("Charts", text)


def tone(theme: Theme, role: str) -> str:
    """The theme's colour for a role of the figure's palette."""
    if role.startswith("series"):
        try:
            return theme.series[int(role[6:]) % len(theme.series)]
        except ValueError:
            return theme.series[0]
    return {
        "critical": theme.problem,
        "ink": theme.text,
        "ink2": theme.text_muted,
        "ink3": theme.text_faint,
        "grid": theme.line,
        "paper": theme.surface,
    }.get(role, role)


def number(value: float) -> str:
    """A value under the pointer, with as many digits as it deserves."""
    if not np.isfinite(value):
        return "—"
    size = abs(value)
    if size != 0 and (size >= 10_000 or size < 0.01):
        return f"{value:.3g}"
    return f"{value:.4g}"


@dataclass
class PanelView:
    """One drawn panel and what the pointer needs to read it."""

    panel: Panel
    plot: pg.PlotItem
    curves: list[tuple[Series, pg.PlotDataItem]] = field(default_factory=list)
    cross: pg.InfiniteLine | None = None
    readout: pg.TextItem | None = None


class ChartView(QWidget):
    """A chart, live: zoom, values under the pointer, legend, saving."""

    saved = Signal(Path)

    def __init__(
        self,
        theme: Theme,
        parent: QWidget | None = None,
        wheel_zooms: bool = True,
    ) -> None:
        """Make the view.

        Args:
            theme: The colours to draw in.
            parent: The owning widget.
            wheel_zooms: False inside a page that scrolls: the wheel then
                scrolls the page, and zooms only with Ctrl (⌘ on the Mac).
        """
        super().__init__(parent)
        self.theme = theme
        self.wheel_zooms = wheel_zooms
        self.chart: Chart | None = None
        self.image: QWidget | None = None
        self.panels: list[PanelView] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        head = QHBoxLayout()
        words = QVBoxLayout()
        words.setSpacing(2)
        self.title = label("", "subheading", wrap=True)
        self.subtitle = label("", "caption", wrap=True)
        words.addWidget(self.title)
        words.addWidget(self.subtitle)
        head.addLayout(words, 1)
        self.reset_button = self._button(tr("Reset view"), self.reset_view)
        self.reset_button.setToolTip(
            tr("Back to the whole figure (or double-click it)")
        )
        self.save_button = self._button(tr("Save view…"), self.choose_save)
        self.save_button.setToolTip(tr("The view in sight, as PNG or SVG"))
        self.image_button = self._button(tr("Image"), self._image_toggled)
        self.image_button.setCheckable(True)
        self.hint = label(tr("{key} + wheel: zoom").format(key=_ZOOM_KEY), "caption")
        self.hint.setVisible(not wheel_zooms)
        head.addWidget(self.hint, 0, Qt.AlignmentFlag.AlignTop)
        for b in (self.reset_button, self.save_button, self.image_button):
            head.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)
        self.stack = QStackedWidget()
        self.canvas = pg.GraphicsLayoutWidget()
        self.canvas.setAntialiasing(True)
        self.canvas.scene().sigMouseMoved.connect(self._pointer)
        self.canvas.scene().sigMouseClicked.connect(self._clicked)
        self.stack.addWidget(self.canvas)
        if not wheel_zooms:
            self.canvas.viewport().installEventFilter(self)
        layout.addWidget(self.stack, 1)
        self.footer = label("", "caption", wrap=True)
        layout.addWidget(self.footer)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        """In a page, the wheel without Ctrl scrolls the page, not the chart."""
        if (
            event.type() == QEvent.Type.Wheel
            and not self.wheel_zooms
            and isinstance(event, QWheelEvent)
            and not event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            page = self.parentWidget()
            while page is not None and not isinstance(page, QAbstractScrollArea):
                page = page.parentWidget()
            if page is not None:
                QCoreApplication.sendEvent(page.viewport(), event)
            return True
        return super().eventFilter(watched, event)

    def _button(self, text: str, slot: Any) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setAutoRaise(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _c=False: slot())
        return b

    # ------------------------------------------------------------- showing --

    def show_chart(self, chart: Chart, image: QWidget | None = None) -> None:
        """Draw a chart; ``image`` is the figure's own picture, for *Image*."""
        self.chart = chart
        if self.image is not None:
            self.stack.removeWidget(self.image)
            self.image.deleteLater()
        self.image = image
        if image is not None:
            self.stack.addWidget(image)
        self.image_button.setVisible(image is not None)
        self.image_button.setChecked(False)
        self._image_toggled()
        self._draw()

    def clear(self) -> None:
        """Show nothing."""
        self.chart = None
        self.panels = []
        self.canvas.clear()
        for words in (self.title, self.subtitle, self.footer):
            words.setText("")
            words.hide()

    def set_theme(self, theme: Theme) -> None:
        """Draw again in another theme."""
        self.theme = theme
        if self.chart is not None:
            self._draw()

    def _image_toggled(self) -> None:
        showing = self.image_button.isChecked() and self.image is not None
        self.stack.setCurrentWidget(self.image if showing else self.canvas)  # type: ignore[arg-type]
        self.reset_button.setEnabled(not showing)
        self.save_button.setEnabled(not showing)
        self.hint.setVisible(not self.wheel_zooms and not showing)
        # the button says where it leads, not where one is
        if showing:
            self.image_button.setText(tr("Live chart"))
            self.image_button.setToolTip(tr("Back to the chart you can zoom and read"))
        else:
            self.image_button.setText(tr("Image"))
            self.image_button.setToolTip(
                tr("The figure's own image, the one exports and print use")
            )

    # ------------------------------------------------------------- drawing --

    def _draw(self) -> None:
        chart = self.chart
        assert chart is not None
        t = self.theme
        self.title.setText(chart.title)
        self.title.setVisible(bool(chart.title))
        self.subtitle.setText(chart.subtitle)
        self.subtitle.setVisible(bool(chart.subtitle))
        foot = "   ·   ".join(p for p in (chart.footer, chart.footer_right) if p)
        self.footer.setText(foot)
        self.footer.setVisible(bool(foot))
        self.canvas.clear()
        self.canvas.setBackground(QColor(t.surface))
        self.panels = []
        grid = self.canvas.ci
        for panel in chart.panels:
            plot = grid.addPlot(
                row=panel.row,
                col=panel.column,
                rowspan=panel.rows,
                colspan=panel.columns,
            )
            self.panels.append(self._panel(panel, plot))
        for view in self.panels:
            share = view.panel.shares_x_with
            if share is not None and 0 <= share < len(self.panels):
                view.plot.setXLink(self.panels[share].plot)
        heights = chart.meta.get("row_heights") or []
        layout = grid.layout
        for row, height in enumerate(heights):
            layout.setRowStretchFactor(row, max(1, round(float(height) * 1000)))
        for column in range(chart.columns):
            layout.setColumnStretchFactor(column, 1)
        self._flow_legends()
        self.reset_view()

    def _flow_legends(self) -> None:
        """As many names in a legend's row as its panel has room for.

        A legend's names in one row would make a narrow panel wider than the
        view (and push the panels on its right out of sight): they go on as
        many rows as needed instead.
        """
        chart = self.chart
        if chart is None:
            return
        width = self.canvas.width()
        for view in self.panels:
            legend = view.plot.legend
            if legend is None or not legend.items:
                continue
            room = width * view.panel.columns / max(chart.columns, 1) - 90
            widest = max(
                sample.boundingRect().width() + words.boundingRect().width() + 18
                for sample, words in legend.items
            )
            fits = max(1, min(len(legend.items), 4, int(room // max(widest, 1))))
            if fits != legend.columnCount:
                legend.setColumnCount(fits)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt's name
        """Let the legends take the room the new width gives them."""
        super().resizeEvent(event)
        self._flow_legends()

    def _panel(self, panel: Panel, plot: pg.PlotItem) -> PanelView:
        t = self.theme
        view = PanelView(panel, plot)
        plot.hideButtons()
        plot.setMenuEnabled(False)
        plot.setLogMode(x=panel.x_log, y=panel.y_log)
        if panel.frame:
            plot.showGrid(x=True, y=True, alpha=0.18)
        else:  # a panel of words: no axes, nothing to zoom
            plot.hideAxis("bottom")
            plot.hideAxis("left")
            plot.setMouseEnabled(x=False, y=False)
        title = panel.title
        if title or panel.note:
            text = (
                f"<span style='color:{t.text}; font-weight:600'>{_esc(title)}</span>"
                if title
                else ""
            )
            if panel.note:
                note = _esc(panel.note).replace("\n", "<br>")
                text += (
                    "<br>" if title else ""
                ) + f"<span style='color:{t.text_muted}; font-size:9pt'>{note}</span>"
            plot.titleLabel.opts["justify"] = "left"
            _wrap(plot)
            plot.setTitle(text)
        font = QFont(self.font())
        font.setPixelSize(11)
        for side, words in (("bottom", panel.x_label), ("left", panel.y_label)):
            axis = plot.getAxis(side)
            axis.setPen(pg.mkPen(t.line_strong))
            axis.setTextPen(pg.mkPen(t.text_muted))
            axis.setTickFont(font)
            axis.enableAutoSIPrefix(False)  # the values as the figure gives them
            axis.logTickStrings = _log_ticks
            if words:
                axis.setLabel(words, color=t.text_muted)
        for side, ticks, log in (
            ("bottom", panel.x_ticks, panel.x_log),
            ("left", panel.y_ticks, panel.y_log),
        ):
            if ticks:
                plot.getAxis(side).setTicks(
                    [[(_v(v, log), words) for v, words in ticks]]
                )
        if panel.legend:
            # between the title and the data, as in the figure: never over a curve
            legend = pg.LegendItem(offset=None, labelTextColor=t.text)
            legend.setZValue(30)
            names = sum(1 for s in panel.series if s.label)
            legend.setColumnCount(max(1, min(names, 4)))  # _flow_legends adjusts
            plot.layout.removeItem(plot.getAxis("top"))  # hidden: its row is free
            plot.layout.addItem(legend, 1, 1)
            plot.layout.setAlignment(legend, Qt.AlignmentFlag.AlignLeft)
            # as wide as its names, not as the panel: the names stay together
            legend.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            plot.legend = legend
        if panel.heatmap is not None:
            self._heatmap(panel, plot, panel.heatmap)
        for series in panel.series:
            self._series(view, series)
        for mark in panel.marks:
            colour = _alpha(tone(t, mark.colour), round(255 * mark.alpha))
            if mark.kind in ("vline", "hline"):
                pen = pg.mkPen(colour, width=mark.width)
                if mark.dashed:
                    pen.setStyle(Qt.PenStyle.DashLine)
                vertical = mark.kind == "vline"
                line = pg.InfiniteLine(
                    _v(mark.start, panel.x_log if vertical else panel.y_log),
                    angle=90 if vertical else 0,
                    pen=pen,
                    movable=False,
                )
                plot.addItem(line)
            else:
                vertical = mark.kind == "vspan"
                log = panel.x_log if vertical else panel.y_log
                region = pg.LinearRegionItem(
                    values=(_v(mark.start, log), _v(mark.end, log)),
                    orientation="vertical" if vertical else "horizontal",
                    brush=pg.mkBrush(colour),
                    pen=pg.mkPen(None),
                    movable=False,
                )
                region.setZValue(-10)
                plot.addItem(region)
        for placed in panel.labels:
            self._label(plot, panel, placed)
        if panel.legend and plot.legend is not None:
            for sample, text in plot.legend.items:
                text.mouseClickEvent = sample.mouseClickEvent  # the name toggles too
        cross = pg.InfiniteLine(
            angle=90,
            movable=False,
            pen=pg.mkPen(t.text_faint, style=Qt.PenStyle.DotLine),
        )
        cross.setZValue(40)
        cross.hide()
        plot.addItem(cross, ignoreBounds=True)
        readout = pg.TextItem(
            "",
            anchor=(0, 0),
            fill=pg.mkBrush(_alpha(t.raised, 235)),
            border=pg.mkPen(t.line),
        )
        readout.setZValue(41)
        readout.hide()
        plot.addItem(readout, ignoreBounds=True)
        view.cross, view.readout = cross, readout
        return view

    def _series(self, view: PanelView, series: Series) -> None:
        t = self.theme
        panel, plot = view.panel, view.plot
        colour = tone(t, series.colour)
        name = series.label or None
        if series.kind == "area":
            x = _vs(series.x, panel.x_log)
            y = _vs(series.y, panel.y_log)
            keep = np.isfinite(x) & np.isfinite(y)
            if keep.sum() < 3:
                return
            path = QPainterPath(QPointF(float(x[keep][0]), float(y[keep][0])))
            for xi, yi in zip(x[keep][1:], y[keep][1:], strict=True):
                path.lineTo(float(xi), float(yi))
            path.closeSubpath()
            item = QGraphicsPathItem(path)
            item.setBrush(pg.mkBrush(_alpha(colour, round(255 * series.alpha))))
            item.setPen(pg.mkPen(None))
            item.setZValue(series.order - 5)
            plot.addItem(item)
            return
        options: dict[str, Any] = {"name": name}
        if series.kind == "points":
            options |= {
                "pen": None,
                "symbol": _symbol(series.marker),
                "symbolSize": max(3.0, series.size * 1.3),
                "symbolBrush": pg.mkBrush(_alpha(colour, round(255 * series.alpha))),
                "symbolPen": None,
            }
        else:
            pen = pg.mkPen(
                _alpha(colour, round(255 * series.alpha)),
                width=max(1.0, series.width * 1.25),
            )
            if series.dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            options |= {
                "pen": pen,
                "connect": "pairs" if series.kind == "segments" else "finite",
            }
            if series.marker:
                options |= {
                    "symbol": _symbol(series.marker),
                    "symbolSize": max(3.0, series.size * 1.3),
                    "symbolBrush": pg.mkBrush(colour),
                    "symbolPen": None,
                }
        x, y = series.x, series.y
        if not len(x):  # a name in the legend only: one point that is not drawn
            x = y = np.array([np.nan])
        item = pg.PlotDataItem(x, y, **options)
        item.setZValue(series.order)
        plot.addItem(item)
        if series.kind == "line" and len(series.x) > 4000:  # once in its panel
            item.setDownsampling(auto=True, method="peak")
            item.setClipToView(True)
        if series.kind in ("line", "points") and len(series.x):
            view.curves.append((series, item))

    def _heatmap(self, panel: Panel, plot: pg.PlotItem, heat: Heatmap) -> None:
        x = _vs(heat.x, panel.x_log)
        y = _vs(heat.y, panel.y_log)
        values = np.asarray(heat.values, dtype=float)
        low, high = heat.low, heat.high
        if heat.log:
            with np.errstate(divide="ignore", invalid="ignore"):
                values = np.log10(np.where(values > 0, values, np.nan))
            low, high = float(np.log10(low)), float(np.log10(high))
        colours = pg.ColorMap(np.linspace(0, 1, len(heat.colours)), list(heat.colours))
        # where there is no value, the colour of "as usual", not of an extreme
        middle = (low + high) / 2
        mesh = pg.PColorMeshItem(
            x,
            y,
            np.nan_to_num(values, nan=middle),
            colorMap=colours,
            levels=(low, high),
            edgecolors=None,
            antialiasing=False,
        )
        mesh.setZValue(-20)
        plot.addItem(mesh)
        bar = pg.ColorBarItem(
            values=(low, high),
            colorMap=colours,
            interactive=False,
            label=heat.label,
            width=12,
        )
        if heat.label:
            _fit_label(bar, heat.label, self.theme.text_muted)
        if heat.log:
            stops = np.linspace(low, high, 7)
            bar.axis.setTicks([[(float(s), number(10.0**s)) for s in stops]])
        bar.axis.setTextPen(pg.mkPen(self.theme.text_muted))
        bar.axis.setPen(pg.mkPen(self.theme.line_strong))
        # a fixed width: a narrow window squeezes the panels, never the scale
        bar.setFixedWidth(74 if heat.label else 58)
        grid = self.canvas.ci
        grid.addItem(bar, row=panel.row, col=panel.column + panel.columns)
        grid.layout.setColumnStretchFactor(panel.column + panel.columns, 0)

    def _label(self, plot: pg.PlotItem, panel: Panel, words: Label) -> None:
        t = self.theme
        ax = {"left": 0.0, "center": 0.5, "right": 1.0}.get(words.ha, 0.0)
        ay = {"top": 0.0, "center": 0.5, "center_baseline": 0.5}.get(words.va, 1.0)
        if words.dx > 0 and words.ha == "left":
            ax = -0.05
        if words.dx < 0 and words.ha == "right":
            ax = 1.05
        if words.dy > 0 and words.va in ("baseline", "bottom"):
            ay = 1.15
        if words.dy < 0:
            ay = -0.15
        item = pg.TextItem(words.text, color=tone(t, words.colour), anchor=(ax, ay))
        font = QFont(self.font())
        font.setPixelSize(max(9, round(words.size * 1.2)))
        item.setFont(font)
        item.setZValue(20)
        if words.axes:
            x0, x1 = _range(panel.x_range, panel.x_log)
            y0, y1 = _range(panel.y_range, panel.y_log)
            item.setPos(x0 + words.x * (x1 - x0), y0 + words.y * (y1 - y0))
        else:
            item.setPos(_v(words.x, panel.x_log), _v(words.y, panel.y_log))
        plot.addItem(item, ignoreBounds=True)

    # ----------------------------------------------------------- gestures --

    def reset_view(self) -> None:
        """The whole figure again, as the image frames it.

        Panels that follow another one's time axis go first, so that the one
        they follow has the last word on it.
        """
        ordered = sorted(self.panels, key=lambda v: v.panel.shares_x_with is None)
        for view in ordered:
            panel = view.panel
            if panel.x_range is not None and panel.y_range is not None:
                view.plot.setRange(
                    xRange=_range(panel.x_range, panel.x_log),
                    yRange=_range(panel.y_range, panel.y_log),
                    padding=0,
                )
            else:
                view.plot.autoRange()

    def _clicked(self, event: Any) -> None:
        if event.double():
            self.reset_view()

    def _pointer(self, where: QPointF) -> None:
        for view in self.panels:
            box = view.plot.vb
            inside = box.sceneBoundingRect().contains(where)
            if view.cross is None or view.readout is None:
                continue
            if not inside:
                view.cross.hide()
                view.readout.hide()
                continue
            point = box.mapSceneToView(where)
            view.cross.setPos(point.x())
            view.cross.show()
            text = self.readout_text(view, point.x(), point.y())
            if not text:
                view.readout.hide()
                continue
            view.readout.setHtml(text)
            # beside the pointer, on the side with room, never over it
            (x0, x1), (y0, y1) = box.viewRange()
            right = point.x() < x0 + (x1 - x0) * 0.62
            low = point.y() > y0 + (y1 - y0) * 0.5
            view.readout.setAnchor((-0.04 if right else 1.04, -0.08 if low else 1.08))
            view.readout.setPos(point.x(), point.y())
            view.readout.show()

    def readout_text(self, view: PanelView, x_view: float, y_view: float) -> str:
        """What the pointer reads in a panel, at a point of the view."""
        panel = view.panel
        t = self.theme
        x = 10.0**x_view if panel.x_log else x_view
        rows = [
            f"<span style='color:{t.text_muted}'>{_esc(panel.x_label or 'x')}</span>"
            f" <b style='color:{t.text}'>{number(x)}</b>"
        ]
        named = [c for c in view.curves if c[0].label]
        anonymous = [
            c
            for c in view.curves
            if c[0].colour.startswith("series") or c[0].colour == "critical"
        ]
        # a crowd of nameless curves (single pulses) says nothing one by one
        shown = named or (anonymous if len(anonymous) <= 3 else [])
        for series, item in shown[:8]:
            if not item.isVisible():
                continue
            xs = np.asarray(series.x, dtype=float)
            if not len(xs):
                continue
            if np.all(np.diff(xs) >= 0):
                i = int(np.clip(np.searchsorted(xs, x), 0, len(xs) - 1))
                if i > 0 and abs(xs[i - 1] - x) < abs(xs[i] - x):
                    i -= 1
            else:
                i = int(np.nanargmin(np.abs(xs - x)))
            value = float(np.asarray(series.y, dtype=float)[i])
            name = series.label or tr("curve")
            colour = tone(t, series.colour)
            rows.append(
                f"<span style='color:{colour}'>■</span> "
                f"<span style='color:{t.text_muted}'>{_esc(name)}</span> "
                f"<b style='color:{t.text}'>{number(value)}</b>"
            )
        if len(rows) == 1:
            y = 10.0**y_view if panel.y_log else y_view
            name = _esc(panel.y_label or "y")
            rows.append(
                f"<span style='color:{t.text_muted}'>{name}</span>"
                f" <b style='color:{t.text}'>{number(y)}</b>"
            )
        return "<div style='font-size:9pt'>" + "<br>".join(rows) + "</div>"

    def choose_save(self) -> None:
        """Ask where, then save the view in sight."""
        name = (self.chart.title if self.chart else "") or "chart"
        path, chosen = QFileDialog.getSaveFileName(
            self,
            tr("Save the view"),
            f"{_file_name(name)}.png",
            tr("PNG image (*.png);;SVG drawing (*.svg)"),
        )
        if path:
            target = Path(path)
            if not target.suffix:
                target = target.with_suffix(
                    ".svg" if "svg" in chosen.lower() else ".png"
                )
            self.save_view(target)

    def save_view(self, path: Path) -> Path:
        """Write the view in sight as PNG or SVG (by the file's suffix)."""
        from pyqtgraph import exporters

        if path.suffix.lower() == ".svg":
            # drawn by Qt itself: every item of the view, as it is on screen
            from PySide6.QtCore import QRect, QSize
            from PySide6.QtGui import QPainter
            from PySide6.QtSvg import QSvgGenerator

            size = self.canvas.size()
            generator = QSvgGenerator()
            generator.setFileName(str(path))
            generator.setSize(QSize(size.width(), size.height()))
            generator.setViewBox(QRect(0, 0, size.width(), size.height()))
            generator.setTitle(self.chart.title if self.chart else "")
            painter = QPainter(generator)
            painter.fillRect(
                QRect(0, 0, size.width(), size.height()), QColor(self.theme.surface)
            )
            self.canvas.render(painter)
            painter.end()
        else:
            exporter = exporters.ImageExporter(self.canvas.ci)
            exporter.parameters()["width"] = max(1200, self.canvas.width() * 2)
            exporter.parameters()["background"] = QColor(self.theme.surface)
            exporter.export(str(path))
        self.saved.emit(path)
        return path


# ------------------------------------------------------------------ helpers --


def _v(value: float, log: bool) -> float:
    """A coordinate as the view holds it (base-10 logarithm on a log axis)."""
    if not log:
        return float(value)
    return float(np.log10(value)) if value > 0 else float("nan")


def _vs(values: np.ndarray, log: bool) -> np.ndarray:
    array = np.asarray(values, dtype=float)
    if not log:
        return array
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(array > 0, np.log10(np.where(array > 0, array, 1.0)), np.nan)


def _range(bounds: tuple[float, float] | None, log: bool) -> tuple[float, float]:
    if bounds is None:
        return (0.0, 1.0)
    low, high = (_v(b, log) for b in bounds)
    return (low, high)


def _alpha(colour: str, alpha: int) -> QColor:
    value = QColor(colour)
    value.setAlpha(max(0, min(255, alpha)))
    return value


def _log_ticks(values: list[float], scale: float, spacing: float) -> list[str]:
    """Ticks of a logarithmic axis in plain digits: 1, 2 and 5 of each decade."""
    del scale, spacing
    shown = []
    for value in values:
        real = 10.0**value
        exponent = np.floor(np.log10(real) + 1e-9)
        mantissa = real / 10.0**exponent
        if not any(abs(mantissa - m) < 1e-6 for m in (1.0, 2.0, 5.0)):
            shown.append("")
        elif real >= 1:
            shown.append(f"{real:g}")
        else:
            shown.append(f"{real:.{int(-exponent)}f}")
    return shown


def _symbol(marker: str) -> str:
    return {
        "o": "o",
        "s": "s",
        "^": "t1",
        "v": "t",
        "D": "d",
        "d": "d",
        "+": "+",
        "x": "x",
        "*": "star",
        ".": "o",
    }.get(marker, "o")


def _wrap(plot: pg.PlotItem) -> None:
    """A panel title that wraps when its panel is narrow, instead of widening it.

    Its row takes the height of the words, however many lines they need
    (pyqtgraph fixes it at one line).
    """
    narrowest = 60.0
    label = plot.titleLabel

    def update_min() -> None:
        width = label.size().width()
        label.item.setTextWidth(width if width > narrowest else -1)
        bounds = label.itemRect()
        hints = {
            Qt.SizeHint.MinimumSize: (narrowest, bounds.height()),
            Qt.SizeHint.PreferredSize: (bounds.width(), bounds.height()),
            Qt.SizeHint.MaximumSize: (-1, -1),
            Qt.SizeHint.MinimumDescent: (0, 0),
        }
        if hints != getattr(label, "_sizeHint", None):
            height = bounds.height() + 2
            label.setMinimumWidth(narrowest)
            label.setMinimumHeight(height)
            label.setMaximumHeight(height)
            plot.layout.setRowFixedHeight(0, height)
            label._sizeHint = hints
            label.updateGeometry()

    label.updateMin = update_min


def _fit_label(bar: pg.ColorBarItem, words: str, colour: str) -> None:
    """The scale's name shortened to the scale's height; whole in the tooltip."""
    bar.setToolTip(words)
    resized = bar.resizeEvent

    def resize(event: Any) -> None:
        resized(event)
        named = bar.getAxis("left")  # where pyqtgraph puts a vertical scale's name
        metrics = QFontMetrics(named.label.font())
        room = max(0, int(bar.height()) - 12)
        shown = metrics.elidedText(words, Qt.TextElideMode.ElideRight, room)
        if shown != getattr(bar, "_shown_label", None):
            bar._shown_label = shown
            named.setLabel(shown, color=colour)

    bar.resizeEvent = resize


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _file_name(text: str) -> str:
    keep = "".join(c if c.isalnum() or c in " -_" else " " for c in text)
    return "_".join(keep.split())[:60] or "chart"


__all__ = ["ChartView", "number", "tone"]
