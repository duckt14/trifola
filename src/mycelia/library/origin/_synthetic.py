# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Recordings of known origin, for the power checks of the origin nodes.

The October synthetics of ``impulsi_origine``, generated in the same order
from the same seed. Two ten-hour recordings at 4.99 Hz with the same number
of pulses, made by two different mechanisms; their counts cannot tell them
apart, polarity and drift must:

- *A, unstable contact*: sixty pulses, all negative, where the drift runs;
- *B, independent*: sixty pulses of mixed sign at any instant.

For the drift test alone, thirty instants inside the restless quarter of A's
time (the most rapid drift) are added as known positions.

The drift has episodes, not a plain random walk: the gradient of a random
walk is white noise, with no restless and calm periods at the five-minute
scale the drift test measures, and a test on it rightly found nothing. A
degrading contact has those episodes, so they are built in.

Then two pairs of populations of similar amplitude, 120 pulses each, for the
direct comparison of polarities: opposite directions (80% positive against
15%) must be told apart, the same direction (80% and 80%) must not.
"""

from functools import cache
from typing import Any

import numpy as np

FS = 4.99
N = int(10 * 3600 * FS)
TIME = np.arange(N) / FS


def _smooth(x: np.ndarray, seconds: float) -> np.ndarray:
    import pandas as pd

    width = max(3, int(seconds * FS))
    return np.asarray(pd.Series(x).rolling(width, center=True, min_periods=1).mean())


@cache
def cases() -> dict[str, Any]:
    """The two mechanisms (signal and true pulse positions) and the polarity pairs."""
    rng = np.random.default_rng(101)
    restless = np.abs(_smooth(rng.normal(0, 1, N), 1800.0))
    restless = restless / restless.mean()
    steps = rng.normal(0, 0.5, N) * restless
    drift = np.cumsum(steps)
    drift = drift / np.std(drift) * 400.0
    speed = _smooth(np.abs(steps), 300.0)

    unstable = 100.0 + drift + rng.normal(0, 0.6, N)
    weight = speed[: N - 100]
    weight = weight / weight.sum()
    where_unstable = rng.choice(N - 100, size=60, replace=False, p=weight)
    for i in where_unstable:
        unstable[i] -= abs(rng.normal(40, 15))

    independent = 100.0 + drift + rng.normal(0, 0.6, N)
    where_independent = rng.choice(np.arange(50, N - 50), 60, replace=False)
    for i in where_independent:
        independent[i] += rng.normal(0, 40)

    base = 100.0 + rng.normal(0, 0.6, N)

    def directed(share_positive: float, seed: int, count: int = 120) -> np.ndarray:
        r = np.random.default_rng(seed)
        s = base.copy()
        for i in r.choice(np.arange(50, N - 50), count, replace=False):
            sign = 1 if r.random() < share_positive else -1
            s[i] += sign * abs(r.normal(30, 8))
        return s

    # pulses confined to the restless quarter of the time, on the same signal:
    # an association the drift test must find (with October's weighting by
    # speed the link is weaker, and sixty true positions gave only p = 0.05)
    pool = np.flatnonzero(speed[: N - 100] > np.quantile(speed, 0.75))
    pool = pool[(pool > 2000) & (pool < N - 2000)]
    where_restless = np.random.default_rng(102).choice(pool, 30, replace=False)

    return {
        "unstable": (unstable, np.sort(where_unstable)),
        "restless": (unstable, np.sort(where_restless)),
        "independent": (independent, np.sort(where_independent)),
        "opposite": (directed(0.80, 5), directed(0.15, 6)),
        "same": (directed(0.80, 5), directed(0.80, 6)),
    }


def short_pulses(values: np.ndarray) -> list[dict[str, Any]]:
    """Pulses of two seconds or less, local threshold, as October."""
    from mycelia_sdk.events import PULSE_MAX_S, find_pulses

    found, _, _ = find_pulses(TIME, values, local=True)
    return [p for p in found if p["duration_s"] <= PULSE_MAX_S]
