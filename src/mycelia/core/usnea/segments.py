# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Cutting a recording into continuous segments.

A segment is a stretch with no reboot and no missing sample inside: the only
kind of stretch across which a filter, a spectrum or a derivative may run
without lying (format, section 13, point 4). Segments are computed from the
sample numbers, never from time, so a clock that drifts or jumps cannot hide
a gap or invent one.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from mycelia.core.model import Gap, Interruption, Segment

MIN_ROWS_FOR_RATE = 16
"""Fewest samples over which a rate is measured: one block of the node."""


def missing_runs(samples: pd.DataFrame) -> list[tuple[int, int, int]]:
    """Every run of missing sample numbers between two present samples.

    Args:
        samples: Sorted by ``boot`` then ``sample``, without duplicates.

    Returns:
        ``(boot, first, last)`` for each run, in order. Missing samples at the
        start of a boot are not included: nothing before them is present.
    """
    boot = samples["boot"].to_numpy(dtype=np.int64)
    number = samples["sample"].to_numpy(dtype=np.int64)
    if len(number) < 2:
        return []
    same_boot = boot[1:] == boot[:-1]
    jump = number[1:] - number[:-1]
    where = np.flatnonzero(same_boot & (jump > 1))
    return [
        (int(boot[i + 1]), int(number[i]) + 1, int(number[i + 1]) - 1) for i in where
    ]


def covered(boot: int, first: int, last: int, gaps: Iterable[Gap]) -> bool:
    """Whether the samples ``first..last`` of ``boot`` are all in some gap row."""
    spans = sorted((g.first, g.last) for g in gaps if g.boot == boot)
    reach = first - 1
    for start, end in spans:
        if start > reach + 1:
            break
        reach = max(reach, end)
        if reach >= last:
            return True
    return reach >= last


def _rate(t_node_us: np.ndarray, first: int, last: int, numbers: int) -> float | None:
    if numbers < MIN_ROWS_FOR_RATE:
        return None
    elapsed = float(t_node_us[last] - t_node_us[first]) / 1e6
    if elapsed <= 0:
        return None
    return (numbers - 1) / elapsed


def build_segments(samples: pd.DataFrame, gaps: Iterable[Gap]) -> tuple[Segment, ...]:
    """Cut the samples of one node into continuous segments.

    Args:
        samples: The node's samples, sorted by ``boot`` then ``sample``,
            without duplicates.
        gaps: The node's rows of ``buchi.csv``, used only to say whether a
            missing run is declared.

    Returns:
        The segments in order. The first is marked
        :attr:`~mycelia.core.model.Interruption.START`; each later one says
        whether it follows a reboot, a declared gap or an undeclared one.
    """
    if samples.empty:
        return ()
    gap_list = list(gaps)
    boot = samples["boot"].to_numpy(dtype=np.int64)
    number = samples["sample"].to_numpy(dtype=np.int64)
    t_unix = samples["t_unix"].to_numpy(dtype=np.float64)
    t_node = samples["t_node_us"].to_numpy(dtype=np.int64)
    breaks = np.flatnonzero((boot[1:] != boot[:-1]) | (number[1:] - number[:-1] != 1))
    starts = np.concatenate(([0], breaks + 1))
    ends = np.concatenate((breaks, [len(number) - 1]))
    segments: list[Segment] = []
    for index, (start, end) in enumerate(zip(starts, ends, strict=True)):
        if index == 0:
            after = Interruption.START
        elif boot[start] != boot[start - 1]:
            after = Interruption.REBOOT
        elif covered(
            int(boot[start]),
            int(number[start - 1]) + 1,
            int(number[start]) - 1,
            gap_list,
        ):
            after = Interruption.GAP
        else:
            after = Interruption.UNDECLARED_GAP
        rows = int(end - start + 1)
        segments.append(
            Segment(
                boot=int(boot[start]),
                first_sample=int(number[start]),
                last_sample=int(number[end]),
                start_t=float(t_unix[start]),
                end_t=float(t_unix[end]),
                rows=rows,
                after=after,
                measured_rate_sps=_rate(t_node, int(start), int(end), rows),
            )
        )
    return tuple(segments)
