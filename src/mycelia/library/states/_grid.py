"""Shared helpers for activities on a regular grid: coarser grids, surrogates.

* :func:`coarser` averages an activity into blocks of whole windows, so that
  the grid stays regular (thinning would break the continuity that
  trajectories and filters need);
* :func:`ranked_surrogate` is a copy with the series' spectrum *and* its
  distribution of values (iterated amplitude adjustment), its phases drawn
  once across the gaps;
* :func:`without_rhythm` removes a rhythm of a given period.
"""

from __future__ import annotations

import numpy as np

from mycelia_sdk.activity import Activity
from mycelia_sdk.nulls import bridged_surrogate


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


def ranked_surrogate(
    values: np.ndarray, rng: np.random.Generator, rounds: int = 8
) -> np.ndarray:
    """Same spectrum, same values, random phases; holes kept as holes.

    The bridged surrogate keeps the spectrum but makes the values Gaussian;
    measures that depend on the shape of the distribution (how often two
    moments are close, how long a series stays near one value) then differ
    between a skewed series and its copies for that reason alone. The
    amplitudes are adjusted back to the series' own values, and the spectrum
    restored, a few times in turn (Schreiber and Schmitz 1996).
    """
    values = np.asarray(values, dtype=float)
    known = np.isfinite(values)
    if known.sum() < 8:
        return np.array(values, dtype=float)
    index = np.arange(len(values))
    filled = np.interp(index, index[known], values[known])
    target = np.abs(np.fft.rfft(filled))
    order = np.sort(filled)
    copy = bridged_surrogate(filled, rng)
    for _ in range(rounds):
        ranks = np.argsort(np.argsort(copy))
        copy = order[ranks]
        spectrum = np.fft.rfft(copy)
        copy = np.fft.irfft(target * np.exp(1j * np.angle(spectrum)), n=len(copy))
    ranks = np.argsort(np.argsort(copy))
    copy = order[ranks]
    copy[~known] = np.nan
    return np.asarray(copy, dtype=float)


def without_rhythm(series: Activity, period_h: float) -> np.ndarray:
    """The series minus a rhythm of ``period_h`` and its first harmonic.

    One fit over the whole recording, with a level for each segment, so that
    a step between installations is not mistaken for part of the rhythm.
    """
    y = series.values
    good = np.isfinite(y) & (series.segment >= 0)
    if period_h <= 0 or good.sum() < 10:
        return np.array(y, dtype=float)
    omega = 2 * np.pi / (period_h * 3600)
    t = series.t - series.t[0]
    columns = [
        np.cos(omega * t),
        np.sin(omega * t),
        np.cos(2 * omega * t),
        np.sin(2 * omega * t),
    ]
    for s in np.unique(series.segment[good]):
        columns.append((series.segment == s).astype(float))
    design = np.column_stack(columns)
    coefficients, *_ = np.linalg.lstsq(design[good], y[good], rcond=None)
    out = np.array(y, dtype=float)
    out[good] = y[good] - design[good][:, :4] @ coefficients[:4]
    return out
