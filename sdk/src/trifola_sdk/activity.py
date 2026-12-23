# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Activity series on a regular grid: one per channel, holes kept as holes.

An *activity table* (made by the library's *Activity index*) holds one row
per window and channel, with the columns ``t`` (the window's middle),
``activity``, ``segment`` (-1 for an empty window) and ``channel``. The
nodes that compare activities with the environment, or look for rhythms in
them, read it here as one :class:`Activity` per channel, laid on its
regular grid with NaN where a window is empty.

An evenly sampled recording can be read the same way
(:func:`activity_of_recording`): its samples become the series, its
segments the pieces. :func:`coarser` averages a series into blocks of
whole windows, keeping the grid regular.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from trifola_sdk.problems import Problem

from .filters import even_rate
from .series import Recording, RecordingSet
from .values import Table


@dataclass
class Activity:
    """One channel's series on its regular grid (empty windows are NaN)."""

    channel: str
    t: np.ndarray
    values: np.ndarray
    segment: np.ndarray
    step: float
    unit: str = ""

    def pieces(self) -> list[np.ndarray]:
        """Runs of filled windows of one segment: never across a gap."""
        good = np.isfinite(self.values) & (self.segment >= 0)
        if not good.any():
            return []
        cut = np.flatnonzero(
            (np.diff(good.astype(np.int8)) != 0) | (np.diff(self.segment) != 0)
        )
        pieces = np.split(np.arange(len(good)), cut + 1)
        return [p for p in pieces if good[p[0]]]

    @property
    def span_s(self) -> float:
        """From the first filled window to the last."""
        known = np.flatnonzero(np.isfinite(self.values))
        return float(self.t[known[-1]] - self.t[known[0]]) if len(known) > 1 else 0.0


def _on_grid(
    channel: str,
    t: np.ndarray,
    values: np.ndarray,
    segment: np.ndarray,
    step: float,
    unit: str,
) -> Activity:
    position = np.rint((t - t[0]) / step).astype(np.int64)
    n = int(position[-1]) + 1
    grid_values = np.full(n, np.nan)
    grid_segment = np.full(n, -1, dtype=np.int64)
    grid_values[position] = values
    grid_segment[position] = segment
    return Activity(
        channel, t[0] + step * np.arange(n), grid_values, grid_segment, step, unit
    )


def activity_of(table: Table) -> list[Activity]:
    """Each channel of an activity table, on its grid.

    Raises:
        ValueError: If the table is not an activity table.
    """
    frame = table.data.to_pandas()
    if not {"t", "activity"} <= set(frame.columns):
        raise Problem(
            "The table linked here is not an activity.",
            why="This input reads a value per window of time: a table with the "
            "columns 't' (the time) and 'activity'.",
            fix="Link the output of Activity index, State index or another node "
            "that makes an activity; or link a signal to the Signal input.",
        )
    if "channel" not in frame:
        frame["channel"] = table.label or "activity"
    if "segment" not in frame:
        frame["segment"] = np.where(np.isfinite(frame["activity"]), 0, -1)
    unit = str(table.units.get("activity", ""))
    out: list[Activity] = []
    for channel, part in frame.groupby("channel", sort=False):
        part = part.sort_values("t", kind="stable")
        t = part["t"].to_numpy(dtype=float)
        if len(t) < 2:
            continue
        step = float(table.meta.get("step_s") or np.median(np.diff(t)))
        out.append(
            _on_grid(
                str(channel),
                t,
                part["activity"].to_numpy(dtype=float),
                part["segment"].to_numpy(dtype=np.int64),
                step,
                unit,
            )
        )
    if not out:
        raise Problem(
            "The activity holds no channel with at least two windows.",
            why="A series of one window has no course in time to analyse.",
            fix="Use a longer recording, or shorter windows in Activity index.",
        )
    return out


def activity_of_recording(recording: Recording) -> Activity:
    """An evenly sampled recording as a series on its grid.

    Samples set aside by the review sheet become holes.

    Raises:
        ValueError: If the samples are not evenly spaced (resample first).
    """
    t, values = recording.arrays()
    step = 1.0 / even_rate(t)
    values = np.where(recording.usable_mask(), values, np.nan)
    return _on_grid(
        recording.label,
        t,
        values,
        recording.column("segment").astype(np.int64),
        step,
        "µV",
    )


def coarser(series: Activity, factor: int) -> Activity:
    """Block means of ``factor`` windows; a block needs half of them filled.

    A block that holds two segments takes the one most of its filled
    windows belong to; the others are left out of its mean.
    """
    if factor <= 1:
        return series
    n = len(series.values) // factor * factor
    if n == 0:
        return series
    values = series.values[:n].reshape(-1, factor)
    segment = series.segment[:n].reshape(-1, factor)
    out = np.full(len(values), np.nan)
    seg = np.full(len(values), -1, dtype=np.int64)
    for k in range(len(values)):
        good = np.isfinite(values[k]) & (segment[k] >= 0)
        if good.sum() * 2 < factor:
            continue
        kinds, counts = np.unique(segment[k][good], return_counts=True)
        main = kinds[np.argmax(counts)]
        mine = good & (segment[k] == main)
        out[k] = float(values[k][mine].mean())
        seg[k] = int(main)
    t = series.t[:n].reshape(-1, factor).mean(axis=1)
    return Activity(series.channel, t, out, seg, series.step * factor, series.unit)


def series_of(
    table: Table | None,
    recordings: RecordingSet | None = None,
    recording: Recording | None = None,
) -> list[Activity]:
    """Every series linked: an activity table's channels, then the recordings.

    Raises:
        ValueError: If nothing is linked, or two series share a name.
    """
    out: list[Activity] = []
    if table is not None:
        out.extend(activity_of(table))
    if recordings is not None:
        out.extend(activity_of_recording(r) for r in recordings.recordings)
    if recording is not None:
        out.append(activity_of_recording(recording))
    if not out:
        raise Problem(
            "Nothing to analyse: no series is linked.",
            why="This node works on a series in time.",
            fix="Link an activity (Activity index, State index) to its first "
            "input, or a signal to Signal or Signals.",
        )
    names = [a.channel for a in out]
    if len(set(names)) < len(names):
        twice = sorted({n for n in names if names.count(n) > 1})
        raise Problem(
            "Two of the series linked have the same name: " + ", ".join(twice) + ".",
            why="The results are given channel by channel, by name: two with one "
            "name could not be told apart.",
            fix="Link each series once (an activity and the signal it came from "
            "are the same channel twice), or rename one with Select recordings.",
        )
    return out


__all__ = ["Activity", "activity_of", "activity_of_recording", "coarser", "series_of"]
