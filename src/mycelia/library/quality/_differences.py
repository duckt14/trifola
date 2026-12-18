# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the quality nodes share: differences, steps, blocks, days.

Every measure here is taken inside a segment and never across a gap: the
difference between the last sample before a gap and the first after it is
not a step of the signal. (The monitoring station's scripts counted it as
one, because they took differences on a gap-filled series.)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np

from mycelia_sdk import Problem, Recording

ROBUST = 1.4826
"""MAD to standard deviation, for a normal distribution."""


def within_segments(recording: Recording) -> tuple[np.ndarray, np.ndarray]:
    """Successive differences inside segments, and the time of each (its end)."""
    t, values = recording.arrays()
    index = recording.column("segment")
    same = index[1:] == index[:-1]
    return np.diff(values)[same], t[1:][same]


def robust_sigma(values: np.ndarray) -> float:
    """Standard deviation estimated from the median absolute deviation."""
    finite = values[np.isfinite(values)]
    if len(finite) == 0:
        return float("nan")
    return float(ROBUST * np.median(np.abs(finite - np.median(finite))))


def step_threshold(differences: np.ndarray, k: float) -> float:
    """A jump larger than ``k`` robust sigmas of the differences is a step."""
    sigma = robust_sigma(differences)
    return k * sigma if np.isfinite(sigma) and sigma > 0 else float("inf")


@dataclass(frozen=True)
class Blocks:
    """Fixed blocks of the wall clock and the samples that fall in each."""

    starts: np.ndarray
    seconds: float
    which: np.ndarray
    """For every sample, its block's number."""

    def __len__(self) -> int:
        return len(self.starts)


def blocks_of(t: np.ndarray, seconds: float) -> Blocks:
    """Blocks of ``seconds`` aligned on multiples of the block length."""
    first = np.floor(t[0] / seconds) * seconds
    which = np.floor((t - first) / seconds).astype(np.int64)
    count = int(which[-1]) + 1 if len(which) else 0
    return Blocks(first + np.arange(count) * seconds, seconds, which)


def expected_samples(t: np.ndarray, seconds: float) -> float:
    """How many samples a full block holds, from the median step."""
    steps = np.diff(t)
    steps = steps[steps > 0]
    return seconds / float(np.median(steps)) if len(steps) else 0.0


def zone_of(name: str) -> Any:
    """A time zone by name; the computer's own when the name is empty.

    Raises:
        ValueError: If no zone has that name.
    """
    if not name:
        from dateutil import tz  # type: ignore[import-untyped]

        return tz.tzlocal()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise Problem(
            f"The time zone '{name}' is not known.",
            why="Time zones are written as in the tz database: a region and a city.",
            fix="Write it like Europe/Rome or America/New_York, or leave the "
            "field empty to use the computer's own.",
        ) from None
