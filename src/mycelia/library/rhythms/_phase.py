# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the phase nodes share: phases cycle by cycle, drifts, jumps, tables.

A rhythm's phase is an angle, and angles are not numbers: their average
is a direction, their spread a length (the resultant R, 1 when all agree,
near 0 when they scatter). Everything here works on the circle:

* :func:`cycle_phases`, one amplitude and one phase per cycle of the
  reference period, with the time of its maximum;
* :func:`best_drift`, the steady drift of the phase that makes the phases
  most coherent, sought on a grid (no unwrapping: with missing cycles,
  unwrapping draws an arbitrary line);
* :func:`change_point`, the instant where splitting the phases in two
  gains the most coherence: a jump rather than a drift;
* :func:`cycles_of`, the cycles table that *Phase over time* hands on and
  *Phase anchors* and *Period by condition* read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Problem, Table
from mycelia_sdk.activity import Activity

CYCLE_COLUMNS = (
    "channel",
    "cycle",
    "t_start",
    "t_end",
    "t_max",
    "phase",
    "phase_h",
    "amplitude",
    "coverage",
    "period_h",
)
"""The columns of a cycles table."""


def resultant(angles: np.ndarray, weights: np.ndarray | None = None) -> float:
    """The length of the mean direction, weighted (0: scattered, 1: all alike)."""
    angles = np.asarray(angles, dtype=float)
    if not len(angles):
        return 0.0
    w = np.ones(len(angles)) if weights is None else np.asarray(weights, dtype=float)
    total = float(w.sum())
    return float(np.abs(np.sum(w * np.exp(1j * angles))) / total) if total > 0 else 0.0


def mean_direction(angles: np.ndarray, weights: np.ndarray | None = None) -> float:
    """The mean direction of angles, in radians from 0 to 2π."""
    w = np.ones(len(angles)) if weights is None else np.asarray(weights, dtype=float)
    return float(
        np.mod(np.angle(np.sum(w * np.exp(1j * np.asarray(angles)))), 2 * np.pi)
    )


def rayleigh_p(r: float, n: int) -> float:
    """Rayleigh's test that n angles of resultant r are not uniform (Zar 1999)."""
    if n < 2:
        return 1.0
    big_r = n * r
    p = np.exp(np.sqrt(1 + 4 * n + 4 * (n * n - big_r * big_r)) - (1 + 2 * n))
    return float(np.clip(p, 0.0, 1.0))


def origin_of(period_s: float, offset_s: float) -> float:
    """Cycle starts fall at multiples of the period less the zone's offset.

    With a period of 24 hours the cycles start at local midnight.
    """
    return float(-offset_s)


def cycle_phases(
    series: Activity,
    period_s: float,
    offset_s: float,
    min_coverage: float,
) -> pd.DataFrame:
    """One amplitude and phase per cycle of the reference period.

    A cycle counts only when ``min_coverage`` of it is present and its
    samples reach three of its four quarters (a phase needs both sides of
    the cycle). The phase is the angle of the maximum from the cycle's
    start; ``t_max`` is the maximum's time on the clock.
    """
    known = np.isfinite(series.values)
    t, y = series.t[known], series.values[known]
    if len(t) < 4:
        return pd.DataFrame(columns=list(CYCLE_COLUMNS))
    origin = origin_of(period_s, offset_s)
    first = int(np.floor((t[0] - origin) / period_s))
    last = int(np.floor((t[-1] - origin) / period_s))
    omega = 2 * np.pi / period_s
    expected = period_s / series.step
    rows = []
    for k in range(first, last + 1):
        start = origin + k * period_s
        inside = (t >= start) & (t < start + period_s)
        if inside.sum() < max(min_coverage * expected, 6):
            continue
        quarters = np.unique(((t[inside] - start) / period_s * 4).astype(int))
        if len(quarters) < 3:
            continue
        tc, yc = t[inside] - start, y[inside]
        design = np.column_stack(
            [np.ones(len(tc)), np.cos(omega * tc), np.sin(omega * tc)]
        )
        coefficients, *_ = np.linalg.lstsq(design, yc, rcond=None)
        phase = float(np.mod(np.arctan2(coefficients[2], coefficients[1]), 2 * np.pi))
        rows.append(
            {
                "channel": series.channel,
                "cycle": k,
                "t_start": start,
                "t_end": start + period_s,
                "t_max": start + phase / omega,
                "phase": phase,
                "phase_h": phase / omega / 3600,
                "amplitude": float(np.hypot(coefficients[1], coefficients[2])),
                "coverage": float(min(inside.sum() / expected, 1.0)),
                "period_h": period_s / 3600,
            }
        )
    return pd.DataFrame(rows, columns=list(CYCLE_COLUMNS))


@dataclass
class Drift:
    """The steady drift that best aligns the phases."""

    slope: float  # radians per second
    coherence: float  # R once the drift is taken away
    still: float  # R with no drift
    own_period_s: float


def slopes_for(period_s: float, search_s: float, span_s: float) -> np.ndarray:
    """Drift slopes for own periods from period - search to period + search.

    The grid is a hundred times finer than one turn of phase over the span:
    precise phases fix the drift far better than the span alone would.
    """
    omega = 2 * np.pi / period_s
    low = 2 * np.pi / (period_s + search_s)
    high = 2 * np.pi / max(period_s - search_s, period_s * 0.05)
    finest = 2 * np.pi / max(span_s, period_s) / 100
    n = int(np.clip(np.ceil((high - low) / finest), 41, 4001))
    return np.asarray(omega - np.linspace(low, high, n))


def best_drift(
    t: np.ndarray,
    angles: np.ndarray,
    weights: np.ndarray,
    slopes: np.ndarray,
    period_s: float,
) -> Drift:
    """The slope that maximises the coherence of the phases less the drift."""
    vectors = weights[None, :] * np.exp(
        1j * (angles[None, :] - slopes[:, None] * t[None, :])
    )
    scores = np.abs(vectors.sum(axis=1)) / weights.sum()
    best = int(np.argmax(scores))
    omega = 2 * np.pi / period_s
    return Drift(
        float(slopes[best]),
        float(scores[best]),
        resultant(angles, weights),
        float(2 * np.pi / (omega - slopes[best])),
    )


def change_point(
    angles: np.ndarray, weights: np.ndarray, least: int
) -> tuple[int, float]:
    """The split that gains the most coherence, and the gain (0: none).

    The gain is |S1| + |S2| - |S|, with S the weighted sum of unit vectors
    before, after and overall, over the total weight: how much more the
    two halves agree within themselves than the whole does.
    """
    n = len(angles)
    if n < 2 * least:
        return -1, 0.0
    vectors = weights * np.exp(1j * angles)
    before = np.cumsum(vectors)
    total = before[-1]
    splits = np.arange(least, n - least + 1)
    gains = (
        np.abs(before[splits - 1]) + np.abs(total - before[splits - 1]) - np.abs(total)
    )
    gains = gains / weights.sum()
    best = int(np.argmax(gains))
    return int(splits[best]), float(gains[best])


def cycles_of(table: Table) -> pd.DataFrame:
    """A cycles table (from *Phase over time*), checked.

    Raises:
        ValueError: If the table lacks the columns of a cycles table.
    """
    frame: pd.DataFrame = table.data.to_pandas()
    missing = [
        c
        for c in ("channel", "t_max", "phase", "amplitude", "period_h")
        if c not in frame
    ]
    if missing:
        raise Problem(
            f"This table is not a table of cycles: it lacks {', '.join(missing)}.",
            why="The node reads the phase of each cycle.",
            fix="Link the Cycles output of Phase over time.",
        )
    frame["channel"] = frame["channel"].astype(str)
    return frame


def hours_on_circle(angle: float, period_s: float) -> float:
    """An angle as hours of the cycle, from 0 to the period."""
    return float(np.mod(angle, 2 * np.pi) / (2 * np.pi) * period_s / 3600)


def weights_of(amplitude: np.ndarray, weighted: bool) -> np.ndarray:
    """Weights of the phases: their amplitudes, or all alike."""
    if not weighted:
        return np.ones(len(amplitude))
    w = np.asarray(amplitude, dtype=float)
    w = np.where(np.isfinite(w) & (w > 0), w, 0.0)
    return w if w.sum() > 0 else np.ones(len(amplitude))


def summary_of(values: dict[str, Any]) -> dict[str, Any]:
    """NaN to None, for a report's data."""
    return {
        k: (None if isinstance(v, float) and not np.isfinite(v) else v)
        for k, v in values.items()
    }
