# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A drawn matplotlib figure, read back as a chart (Stage 5).

Every figure node draws with matplotlib and saves through ``_style.save``;
there, before the files are written, :func:`describe` reads the figure as
it stands, axes by axes, and keeps what an interactive chart needs to draw
it again: lines, filled areas, points, colour meshes, reference lines and
bands, labels, titles and notes, axes, scales, limits, word ticks, shared
axes and the grid of panels. Because it reads the finished figure, the
interactive chart shows what the image shows, for every figure node, now
and later.

What it does not know it leaves out; the image is always there.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np

from mycelia_sdk.charts import Chart, Heatmap, Label, Mark, Panel, Series

# The palette of _style, by role, so that a theme can draw it in its tones.
ROLES = {
    "#2a78d6": "series0",
    "#eb6834": "series1",
    "#1baf7a": "series2",
    "#d03b3b": "critical",
    "#fcfcfb": "paper",
    "#0b0b0b": "ink",
    "#52514e": "ink2",
    "#8a8983": "ink3",
    "#e6e5e1": "grid",
}
_MATH = re.compile(r"\$([^$]*)\$")
_POWER = re.compile(r"^10\^(-?\d+)$")
GREEK = {
    "sigma": "\u03c3",
    "mu": "\u00b5",
    "tau": "\u03c4",
    "Delta": "\u0394",
    "alpha": "\u03b1",
    "beta": "\u03b2",
    "lambda": "\u03bb",
    "pi": "\u03c0",
}


def colour(value: Any) -> tuple[str, float]:
    """A colour as a role (or ``#rrggbb``) and its opacity."""
    from matplotlib.colors import to_hex, to_rgba

    rgba = to_rgba(value)
    code = to_hex(rgba, keep_alpha=False).lower()
    return ROLES.get(code, code), float(rgba[3])


def words(text: str) -> str:
    """Text without matplotlib's mathematics markup."""

    def plain(match: re.Match[str]) -> str:
        inner = match.group(1)
        inner = re.sub(r"\\(mathdefault|mathrm|mathit|text|it|bf|rm)\b", "", inner)
        for name, letter in GREEK.items():
            inner = inner.replace("\\" + name, letter)
        inner = inner.replace("\\times", "\u00d7").replace("\\,", " ")
        inner = inner.replace("\\", "")
        return inner.replace("{", "").replace("}", "")

    return _MATH.sub(plain, text).strip()


def _floats(values: Any) -> np.ndarray:
    array = np.ma.filled(np.ma.asarray(values, dtype=float), np.nan)
    return np.asarray(array, dtype=float).ravel()


def _dashed(style: Any) -> bool:
    return style not in ("-", "solid", "None", "none", "", " ", None)


# ------------------------------------------------------------------ grid --


def _layout(
    axes: list[Any],
) -> tuple[list[tuple[int, int, int, int]], int, int, list[float]]:
    """Where each axes sits on one grid, and how tall each row is.

    Axes nested in a cell of the main grid (strips stacked in one place)
    become rows of their own inside it; rows with nothing in them go.
    """
    places: list[tuple[int, int, int, int, int]] = []  # row, col, rows, cols, depth
    nested: dict[tuple[int, int, int, int], list[Any]] = {}
    tops: list[tuple[int, int, int, int]] = []
    for ax in axes:
        spec = ax.get_subplotspec()
        if spec is None:
            tops.append((len(tops) + 1000, 0, 1, 1))
            continue
        top = spec.get_topmost_subplotspec()
        rows, cols = top.rowspan, top.colspan
        cell = (rows.start, cols.start, len(rows), len(cols))
        tops.append(cell)
        nested.setdefault(cell, []).append(ax)
    for ax, cell in zip(axes, tops, strict=True):
        group = nested.get(cell, [ax])
        ordered = sorted(group, key=lambda a: -a.get_position().y1)
        places.append((*cell, ordered.index(ax) if len(group) > 1 else -1))
    # each main row grows to hold its deepest stack
    depth: dict[int, int] = {}
    for row, _col, _rows, _cols, index in places:
        if index >= 0:
            depth[row] = max(depth.get(row, 1), index + 1)
    used = sorted({r for p in places for r in range(p[0], p[0] + p[2])})
    first: dict[int, int] = {}
    line = 0
    for row in used:
        first[row] = line
        line += depth.get(row, 1)
    total_rows = line
    grid: list[tuple[int, int, int, int]] = []
    for row, col, rows, cols, index in places:
        start = first[row]
        if index >= 0:
            grid.append((start + index, col, 1, cols))
        else:
            span = sum(depth.get(r, 1) for r in range(row, row + rows) if r in first)
            grid.append((start, col, max(1, span), cols))
    columns = max((c + n for _r, c, _n2, n in grid), default=1)
    heights = [0.0] * max(1, total_rows)
    for ax, (row, _c, rows, _n) in zip(axes, grid, strict=True):
        position = ax.get_position()
        share = (position.y1 - position.y0) / rows
        for r in range(row, row + rows):
            heights[r] = max(heights[r], share)
    return grid, max(1, total_rows), columns, heights


# ------------------------------------------------------------------ axes --


def _ticks(ax: Any, which: str) -> tuple[tuple[float, str], ...]:
    """Ticks written as words (names of rows, fractions): kept as they are.

    Ticks in plain numbers are left to the chart, which places them again as
    the view zooms.
    """
    labels = ax.get_xticklabels() if which == "x" else ax.get_yticklabels()
    positions = ax.get_xticks() if which == "x" else ax.get_yticks()
    found = []
    numeric = True
    for value, label in zip(positions, labels, strict=False):
        text = words(label.get_text())
        if not text:
            continue
        found.append((float(value), text))
        power = _POWER.match(text.replace("\u2212", "-"))
        try:
            written = (
                10.0 ** int(power.group(1))
                if power
                else float(text.replace("\u2212", "-"))
            )
            numeric = numeric and bool(np.isclose(written, value))
        except ValueError:
            numeric = False
    return () if numeric else tuple(found)


def _panel(ax: Any, place: tuple[int, int, int, int], others: list[Any]) -> Panel:
    from matplotlib.collections import (
        LineCollection,
        PathCollection,
        PolyCollection,
        QuadMesh,
    )
    from matplotlib.patches import Rectangle
    from matplotlib.text import Annotation

    data = ax.transData
    vertical = ax.get_xaxis_transform()
    horizontal = ax.get_yaxis_transform()
    series: list[Series] = []
    marks: list[Mark] = []
    labels: list[Label] = []
    heat: Heatmap | None = None
    notes: list[str] = []

    for line in ax.get_lines():
        if not line.get_visible():
            continue
        x, y = _floats(line.get_xdata()), _floats(line.get_ydata())
        tone, alpha = colour(line.get_color())
        alpha *= line.get_alpha() if line.get_alpha() is not None else 1.0
        transform = line.get_transform()
        if transform is vertical and len(x):
            marks.append(
                Mark(
                    "vline",
                    float(x[0]),
                    colour=tone,
                    alpha=alpha,
                    dashed=_dashed(line.get_linestyle()),
                    width=float(line.get_linewidth()),
                )
            )
            continue
        if transform is horizontal and len(y):
            marks.append(
                Mark(
                    "hline",
                    float(y[0]),
                    colour=tone,
                    alpha=alpha,
                    dashed=_dashed(line.get_linestyle()),
                    width=float(line.get_linewidth()),
                )
            )
            continue
        if transform is not data or not len(x):
            continue
        label = line.get_label()
        marker = line.get_marker()
        only_marks = line.get_linestyle() in ("None", "none", "", " ")
        series.append(
            Series(
                "points" if only_marks else "line",
                x,
                y,
                label="" if label.startswith("_") else words(label),
                colour=tone,
                width=float(line.get_linewidth()),
                dashed=_dashed(line.get_linestyle()),
                alpha=alpha,
                size=float(line.get_markersize()),
                marker=str(marker) if marker not in (None, "None", "none", "") else "",
                order=float(line.get_zorder()),
            )
        )

    for collection in ax.collections:
        if not collection.get_visible():
            continue
        if isinstance(collection, QuadMesh):
            coordinates = np.asarray(collection.get_coordinates(), dtype=float)
            values = _floats(collection.get_array()).reshape(
                coordinates.shape[0] - 1, coordinates.shape[1] - 1
            )
            norm = collection.norm
            cmap = collection.get_cmap()
            heat = Heatmap(
                coordinates[..., 0],
                coordinates[..., 1],
                values,
                tuple(_hex(cmap(i / 255.0)) for i in range(256)),
                float(np.nanmin(values) if norm.vmin is None else norm.vmin),  # type: ignore[arg-type]
                float(np.nanmax(values) if norm.vmax is None else norm.vmax),  # type: ignore[arg-type]
                log=type(norm).__name__ == "LogNorm",
            )
            continue
        if collection.get_transform() is not data and not isinstance(
            collection, PathCollection
        ):
            continue
        faces = collection.get_facecolor()
        edges = collection.get_edgecolor()
        first = faces[0] if len(faces) else (edges[0] if len(edges) else "#000000")
        tone, alpha = colour(first)
        label = collection.get_label()
        name = "" if label.startswith("_") else words(label)
        if isinstance(collection, PathCollection):
            offsets = np.asarray(collection.get_offsets(), dtype=float)
            if offsets.ndim != 2 or not len(offsets):
                continue
            sizes = collection.get_sizes()
            size = float(np.sqrt(np.mean(sizes))) if len(sizes) else 4.0
            series.append(
                Series(
                    "points",
                    offsets[:, 0].copy(),
                    offsets[:, 1].copy(),
                    label=name,
                    colour=tone,
                    alpha=alpha,
                    size=size,
                    marker="o",
                    order=float(collection.get_zorder()),
                )
            )
        elif isinstance(collection, LineCollection):
            segments = collection.get_segments()
            xs = [p for s in segments for p in (s[0][0], s[-1][0])]
            ys = [p for s in segments for p in (s[0][1], s[-1][1])]
            tone, alpha = colour(edges[0] if len(edges) else first)
            series.append(
                Series(
                    "segments",
                    np.asarray(xs, float),
                    np.asarray(ys, float),
                    label=name,
                    colour=tone,
                    alpha=alpha,
                    width=float(np.atleast_1d(collection.get_linewidth())[0]),
                    order=float(collection.get_zorder()),
                )
            )
        elif isinstance(collection, PolyCollection):
            for path in collection.get_paths():
                vertices = np.asarray(path.vertices, dtype=float)
                if len(vertices) < 3:
                    continue
                series.append(
                    Series(
                        "area",
                        vertices[:, 0].copy(),
                        vertices[:, 1].copy(),
                        label=name,
                        colour=tone,
                        alpha=alpha,
                        order=float(collection.get_zorder()),
                    )
                )
                name = ""  # one name for the whole collection

    for patch in ax.patches:
        if not patch.get_visible():
            continue
        tone, alpha = colour(patch.get_facecolor())
        transform = patch.get_data_transform()
        if isinstance(patch, Rectangle) and transform is vertical:
            x0 = float(patch.get_x())
            marks.append(Mark("vspan", x0, x0 + float(patch.get_width()), tone, alpha))
            continue
        if isinstance(patch, Rectangle) and transform is horizontal:
            y0 = float(patch.get_y())
            marks.append(Mark("hspan", y0, y0 + float(patch.get_height()), tone, alpha))
            continue
        try:
            vertices = patch.get_patch_transform().transform(patch.get_path().vertices)
        except Exception:
            continue
        if len(vertices) >= 3 and transform is data:
            series.append(
                Series(
                    "area",
                    vertices[:, 0].astype(float),
                    vertices[:, 1].astype(float),
                    colour=tone,
                    alpha=alpha,
                    order=float(patch.get_zorder()),
                )
            )

    for text in ax.texts:
        if not text.get_visible():
            continue
        content = words(text.get_text())
        if not content:
            continue
        tone, _alpha = colour(text.get_color())
        size = float(text.get_fontsize())
        ha, va = text.get_horizontalalignment(), text.get_verticalalignment()
        if isinstance(text, Annotation):
            where = text.xycoords if isinstance(text.xycoords, str) else ""
            tx, ty = (float(v) for v in text.xy)
            dx = dy = 0.0
            if text.anncoords == "offset points":
                dx, dy = (float(v) for v in text.xyann)
            if where == "axes fraction":
                if ty >= 1.0:
                    notes.append(content)
                else:
                    labels.append(
                        Label(content, tx, ty, dx, dy, ha, va, tone, size, True)
                    )
                continue
            if where != "data":
                continue
            labels.append(Label(content, tx, ty, dx, dy, ha, va, tone, size))
            continue
        tx, ty = (float(v) for v in text.get_position())
        transform = text.get_transform()
        if transform is ax.transAxes:
            labels.append(Label(content, tx, ty, 0, 0, ha, va, tone, size, True))
        elif transform is data:
            labels.append(Label(content, tx, ty, 0, 0, ha, va, tone, size))

    # what a legend names without drawing it in the panel (a key made of
    # stand-in markers) is kept as a name with no points, for the legend
    legend_box = ax.get_legend()
    if legend_box is not None:
        known = {s.label for s in series}
        handles = getattr(legend_box, "legend_handles", None) or getattr(
            legend_box, "legendHandles", []
        )
        for handle, text in zip(handles, legend_box.get_texts(), strict=False):
            name = words(text.get_text())
            if not name or name in known:
                continue
            get = getattr(handle, "get_color", None) or getattr(
                handle, "get_facecolor", None
            )
            try:
                first = get() if get is not None else "#000000"
                if isinstance(first, np.ndarray) and first.ndim > 1:
                    first = first[0]
                tone, alpha = colour(first)
            except (TypeError, ValueError):
                tone, alpha = "series0", 1.0
            marker = getattr(handle, "get_marker", lambda: "o")()
            line_style = getattr(handle, "get_linestyle", lambda: "None")()
            only_marks = line_style in ("None", "none", "", " ")
            series.append(
                Series(
                    "points" if only_marks else "line",
                    np.zeros(0),
                    np.zeros(0),
                    label=name,
                    colour=tone,
                    alpha=alpha,
                    marker=str(marker) if only_marks else "",
                    size=float(getattr(handle, "get_markersize", lambda: 6.0)()),
                )
            )
            known.add(name)

    # a data curve named by the words written at one of its ends gets that
    # name (reference lines, in grey, keep their words as words)
    named: list[Series] = []
    for item in series:
        data_curve = item.colour.startswith("series") or item.colour == "critical"
        if item.kind == "line" and not item.label and len(item.x) and data_curve:
            for label in labels:
                if label.axes:
                    continue
                ends = ((item.x[0], item.y[0]), (item.x[-1], item.y[-1]))
                starts_with_word = label.text[:1].isalpha()
                if starts_with_word and any(
                    np.isclose(label.x, ex) and np.isclose(label.y, ey)
                    for ex, ey in ends
                ):
                    item = Series(
                        **{**item.__dict__, "label": label.text.split("   ")[0]}
                    )
                    break
        named.append(item)

    shared = None  # the first earlier panel it shares its horizontal axis with
    for index, other in enumerate(others[: others.index(ax)]):
        if ax.get_shared_x_axes().joined(ax, other):
            shared = index
            break
    title = ax.get_title(loc="left") or ax.get_title() or ax.get_title(loc="right")
    row, column, rows, columns = place
    legend = ax.get_legend() is not None or sum(1 for s in named if s.label) > 1
    return Panel(
        row=row,
        column=column,
        rows=rows,
        columns=columns,
        title=words(title),
        note="\n".join(notes),
        x_label=words(ax.get_xlabel()),
        y_label=words(ax.get_ylabel()),
        x_log=ax.get_xscale() == "log",
        y_log=ax.get_yscale() == "log",
        x_range=tuple(float(v) for v in ax.get_xlim()),  # type: ignore[arg-type]
        y_range=tuple(float(v) for v in ax.get_ylim()),  # type: ignore[arg-type]
        x_ticks=_ticks(ax, "x"),
        y_ticks=_ticks(ax, "y"),
        series=tuple(sorted(named, key=lambda s: s.order)),
        marks=tuple(marks),
        labels=tuple(labels),
        heatmap=heat,
        shares_x_with=shared,
        legend=legend,
        frame=bool(ax.axison),
    )


def _hex(rgba: Any) -> str:
    from matplotlib.colors import to_hex

    return str(to_hex(rgba, keep_alpha=False)).lower()


def describe(figure: Any) -> Chart:
    """Read a drawn figure as a chart."""
    axes = [
        ax
        for ax in figure.axes
        if ax.get_visible() and getattr(ax, "_colorbar", None) is None
    ]
    grid, rows, columns, heights = _layout(axes)
    panels = [_panel(ax, place, axes) for ax, place in zip(axes, grid, strict=True)]
    # a colour bar lends its label to the colour mesh it explains
    for ax in figure.axes:
        bar = getattr(ax, "_colorbar", None)
        if bar is None:
            continue
        label = words(ax.get_ylabel() or ax.get_xlabel())
        for i, panel in enumerate(panels):
            if panel.heatmap is not None and not panel.heatmap.label:
                heat = panel.heatmap
                panels[i] = Panel(
                    **{
                        **panel.__dict__,
                        "heatmap": Heatmap(**{**heat.__dict__, "label": label}),
                    }
                )
                break
    texts = sorted(
        (t for t in figure.texts if t.get_visible() and t.get_text().strip()),
        key=lambda t: (-t.get_position()[1], t.get_position()[0]),
    )
    top = [t for t in texts if t.get_position()[1] > 0.5]
    bottom = [t for t in texts if t.get_position()[1] <= 0.5]
    left = [t for t in bottom if t.get_horizontalalignment() != "right"]
    right = [t for t in bottom if t.get_horizontalalignment() == "right"]
    return Chart(
        title=words(top[0].get_text()) if top else "",
        subtitle=words(top[1].get_text()) if len(top) > 1 else "",
        footer=words(left[0].get_text()) if left else "",
        footer_right=words(right[0].get_text()) if right else "",
        rows=rows,
        columns=columns,
        panels=tuple(panels),
        meta={"row_heights": [round(h, 4) for h in heights]},
    )


__all__ = ["ROLES", "colour", "describe", "words"]
