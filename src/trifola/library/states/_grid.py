# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared by the state nodes: grids, surrogates, a rhythm removed.

The kit's coarser grids and ranked surrogates, and :func:`without_rhythm`,
which removes a rhythm of a given period.
"""

from __future__ import annotations

import numpy as np

from trifola_sdk.activity import Activity, coarser
from trifola_sdk.nulls import ranked_surrogate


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


__all__ = ["coarser", "ranked_surrogate", "without_rhythm"]
