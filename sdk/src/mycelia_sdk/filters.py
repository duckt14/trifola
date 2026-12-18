# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Filters that respect a recording's segments, for any node (SciPy needed).

Every function here works segment by segment and never across a gap: a
filter run across a gap rings at its edges, and the samples on either side
of a gap are not neighbours.
"""

from __future__ import annotations

import numpy as np

from mycelia_sdk.problems import Problem
from mycelia_sdk.series import Recording

ROBUST = 1.4826
"""MAD to standard deviation, for a normal distribution."""


def segments_of(recording: Recording) -> list[np.ndarray]:
    """The sample indices of each segment of a recording, in order."""
    index = recording.column("segment")
    if not len(index):
        return []
    edges = np.flatnonzero(np.diff(index) != 0) + 1
    return np.split(np.arange(len(index)), edges)


def even_rate(t: np.ndarray, tolerance: float = 0.01) -> float:
    """The sampling rate of evenly spaced samples.

    Raises:
        ValueError: If more than 1% of the steps differ from the median by
            more than ``tolerance`` of it (resample the recording first).
    """
    steps = np.diff(t)
    steps = steps[steps > 0]
    if not len(steps):
        raise Problem(
            "Too few samples to measure the sampling rate.",
            why="At least two samples, at different times, are needed.",
            fix="Check that the recording (or the stretch chosen) is not empty.",
        )
    step = float(np.median(steps))
    uneven = float(np.mean(np.abs(steps - step) > tolerance * step))
    if uneven > 0.01:
        raise Problem(
            f"The samples are not evenly spaced: {uneven:.1%} of the steps between "
            "them differ from the usual step by more than 1%.",
            why="Filters and spectra assume one sample every equal step of time.",
            fix="Put the node Resample before this one: it brings the recording "
            "onto an even grid.",
        )
    return 1.0 / step


def bandpass(
    values: np.ndarray,
    rate: float,
    low: float,
    high: float,
    pieces: list[np.ndarray],
    order: int = 3,
) -> np.ndarray:
    """Zero-phase Butterworth band-pass, segment by segment.

    A segment shorter than one period of ``low`` (or than the filter's
    padding) cannot be filtered and is left NaN. Needs SciPy, which the kit
    does not require: it is imported here, when a filter is asked for.
    """
    try:
        from scipy import signal
    except ImportError:  # pragma: no cover - SciPy is in MYCELIA's environment
        raise ImportError("band filters need SciPy in the node's environment") from None
    nyquist = rate / 2
    lo, hi = max(low / nyquist, 1e-9), min(high / nyquist, 0.99)
    out = np.full(len(values), np.nan)
    if lo >= hi:
        return out
    sos = signal.butter(order, [lo, hi], btype="band", output="sos")
    pad = 3 * (2 * len(sos) + 1)
    for piece in pieces:
        if len(piece) > max(pad, int(rate / low)):
            out[piece] = signal.sosfiltfilt(sos, values[piece])
    return out


def robust_sigma(values: np.ndarray) -> float:
    """Standard deviation estimated from the median absolute deviation."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 10:
        return float("nan")
    return float(ROBUST * np.median(np.abs(v - np.median(v))))


__all__ = ["bandpass", "even_rate", "robust_sigma", "segments_of"]
