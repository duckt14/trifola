# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A figure as data: what an interactive chart needs to draw it again.

A node that makes a figure writes its picture as PNG and SVG, for paper and
for the web; beside them it can write the same figure as a *chart*: its
panels, and in each the curves, filled areas, points, colour maps,
reference lines, labels, axes and scales, with the numbers themselves. The
program draws the chart again, live, in the theme's colours: it zooms, says
the values under the pointer, hides a curve, saves the view in sight.

A chart is one ``.npz`` file (format ``mycelia-chart``): the arrays, and
the description as JSON under ``__chart__``. It travels as one of the
figure's alternates, like the SVG, so nothing else changes on its way
through the cache, the reports and the exports.

Colours are kept as *roles* where the figure used the program's palette
(``series0``…, ``critical``, ``ink``…) so that the theme can draw them in
its own tones; any other colour is kept as written.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

FORMAT = "mycelia-chart"
REVISION = "1.0"
SUFFIX = ".npz"
KEY = "__chart__"


@dataclass(frozen=True)
class Series:
    """Something drawn from numbers in a panel.

    ``kind`` is ``line`` (``x``, ``y``), ``points`` (``x``, ``y``, sizes in
    ``size``), ``area`` (a closed outline ``x``, ``y``, filled) or
    ``segments`` (pairs of points, in ``x`` and ``y`` two by two).
    """

    kind: str
    x: np.ndarray
    y: np.ndarray
    label: str = ""
    colour: str = "series0"
    width: float = 1.2
    dashed: bool = False
    alpha: float = 1.0
    size: float = 4.0
    marker: str = ""
    order: float = 2.0


@dataclass(frozen=True)
class Mark:
    """A reference across a panel.

    ``vline``/``hline`` at ``start``, or a ``vspan``/``hspan`` band from
    ``start`` to ``end``.
    """

    kind: str
    start: float
    end: float = 0.0
    colour: str = "ink3"
    alpha: float = 1.0
    dashed: bool = False
    width: float = 0.9


@dataclass(frozen=True)
class Label:
    """Words placed in a panel.

    At data ``x``, ``y`` (or axes fractions when ``axes`` is true), moved by
    ``dx``, ``dy`` points, aligned by ``ha`` and ``va``.
    """

    text: str
    x: float
    y: float
    dx: float = 0.0
    dy: float = 0.0
    ha: str = "left"
    va: str = "baseline"
    colour: str = "ink2"
    size: float = 9.0
    axes: bool = False


@dataclass(frozen=True)
class Heatmap:
    """A colour map on a mesh.

    Corner coordinates ``x``, ``y`` (rows + 1 by columns + 1) and ``values``
    (rows by columns), drawn with ``colours`` from ``low`` to ``high``,
    logarithmically if ``log``.
    """

    x: np.ndarray
    y: np.ndarray
    values: np.ndarray
    colours: tuple[str, ...]
    low: float
    high: float
    log: bool = False
    label: str = ""


@dataclass(frozen=True)
class Panel:
    """One set of axes: where it sits in the grid, what it shows."""

    row: int
    column: int
    rows: int = 1
    columns: int = 1
    title: str = ""
    note: str = ""
    x_label: str = ""
    y_label: str = ""
    x_log: bool = False
    y_log: bool = False
    x_range: tuple[float, float] | None = None
    y_range: tuple[float, float] | None = None
    x_ticks: tuple[tuple[float, str], ...] = ()
    y_ticks: tuple[tuple[float, str], ...] = ()
    series: tuple[Series, ...] = ()
    marks: tuple[Mark, ...] = ()
    labels: tuple[Label, ...] = ()
    heatmap: Heatmap | None = None
    shares_x_with: int | None = None  # the index of a panel it zooms with
    legend: bool = False
    frame: bool = True  # False: a panel of words, with no axes


@dataclass(frozen=True)
class Chart:
    """A whole figure: its words and its panels on a grid."""

    title: str = ""
    subtitle: str = ""
    footer: str = ""
    footer_right: str = ""
    rows: int = 1
    columns: int = 1
    panels: tuple[Panel, ...] = ()
    meta: dict[str, Any] = field(default_factory=dict)


# ----------------------------------------------------------------- storing --


def _strip(value: Any, arrays: dict[str, np.ndarray], path: str) -> Any:
    """The description with every array put aside under a name."""
    if isinstance(value, np.ndarray):
        name = f"a{len(arrays)}"
        arrays[name] = np.ascontiguousarray(value)
        return {"__array__": name}
    if isinstance(value, dict):
        return {k: _strip(v, arrays, f"{path}.{k}") for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_strip(v, arrays, f"{path}[{i}]") for i, v in enumerate(value)]
    if isinstance(value, np.generic):
        return value.item()
    return value


def _restore(value: Any, arrays: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {"__array__"}:
            return np.asarray(arrays[value["__array__"]])
        return {k: _restore(v, arrays) for k, v in value.items()}
    if isinstance(value, list):
        return [_restore(v, arrays) for v in value]
    return value


def write(chart: Chart, path: Path) -> Path:
    """Write a chart; the same chart always gives the same bytes."""
    arrays: dict[str, np.ndarray] = {}
    document = {
        "format": FORMAT,
        "revision": REVISION,
        "chart": _strip(asdict(chart), arrays, "chart"),
    }
    text = json.dumps(document, sort_keys=True, ensure_ascii=False, allow_nan=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    # written by hand, entry by entry, so that no date enters the file
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        entries = {KEY: np.array(text)} | arrays
        for name in sorted(entries):
            buffer = io.BytesIO()
            np.lib.format.write_array(buffer, entries[name], allow_pickle=False)
            info = zipfile.ZipInfo(f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, buffer.getvalue())
    return path


def _series(raw: dict[str, Any]) -> Series:
    return Series(**raw)


def _panel(raw: dict[str, Any]) -> Panel:
    heat = raw.get("heatmap")
    return Panel(
        **{
            **raw,
            "x_range": tuple(raw["x_range"]) if raw.get("x_range") else None,
            "y_range": tuple(raw["y_range"]) if raw.get("y_range") else None,
            "x_ticks": tuple((float(v), str(t)) for v, t in raw.get("x_ticks", [])),
            "y_ticks": tuple((float(v), str(t)) for v, t in raw.get("y_ticks", [])),
            "series": tuple(_series(s) for s in raw.get("series", [])),
            "marks": tuple(Mark(**m) for m in raw.get("marks", [])),
            "labels": tuple(Label(**lab) for lab in raw.get("labels", [])),
            "heatmap": (
                Heatmap(**{**heat, "colours": tuple(heat["colours"])}) if heat else None
            ),
        }
    )


def read(path: Path) -> Chart:
    """Read a chart.

    Raises:
        ValueError: If the file is not a chart this program can read.
    """
    with np.load(path, allow_pickle=False) as archive:
        if KEY not in archive.files:
            raise ValueError(f"{path.name} is not a chart")
        document = json.loads(str(archive[KEY]))
        if document.get("format") != FORMAT:
            raise ValueError(f"{path.name} is not a chart")
        if str(document.get("revision", "")).split(".")[0] != REVISION.split(".")[0]:
            raise ValueError(
                f"{path.name} is a chart of revision {document.get('revision')}, "
                f"this program reads {REVISION}"
            )
        raw = _restore(document["chart"], archive)
    return Chart(
        **{
            **raw,
            "panels": tuple(_panel(p) for p in raw.get("panels", [])),
        }
    )


def chart_of(alternates: tuple[Path, ...] | list[Path]) -> Path | None:
    """The chart among a figure's alternates, if it has one."""
    return next((p for p in alternates if p.suffix == SUFFIX and p.is_file()), None)


__all__ = [
    "FORMAT",
    "REVISION",
    "SUFFIX",
    "Chart",
    "Heatmap",
    "Label",
    "Mark",
    "Panel",
    "Series",
    "chart_of",
    "read",
    "write",
]
