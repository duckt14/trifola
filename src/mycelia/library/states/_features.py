# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the state nodes share: bands, windows, features, ranks.

* :func:`bands_of` reads bands written as ``name: shortest-longest`` periods in
  seconds, separated by semicolons;
* :func:`band_series` filters a recording to one band, first averaging it
  down to a rate the band needs (a filter of hours on samples taken twenty
  times a second is numerically unstable, and pointless);
* :func:`window_features` describes one window: level, bands, their shares
  and ratios, stationarity, trend, spectral slope, skewness, kurtosis;
* :func:`ranks` and :func:`normal_scores` put features on one footing, so
  that none dominates a distance by its units or its tails.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy import signal, stats

from mycelia_sdk import Problem, Table
from mycelia_sdk.filters import bandpass

ROBUST = 1.4826
"""MAD to standard deviation, for a normal distribution."""


@dataclass
class Band:
    """A band of periods, in seconds."""

    name: str
    shortest_s: float
    longest_s: float

    @property
    def key(self) -> str:
        """The band's name as a column name."""
        return re.sub(r"[^a-z0-9]+", "_", self.name.lower()).strip("_")


def bands_of(text: str) -> list[Band]:
    """Bands from ``"slow: 120-7200; very slow: 1800-86400"`` (periods in seconds).

    Raises:
        ValueError: If a band is written otherwise, or is empty.
    """
    out: list[Band] = []
    for part in text.split(";"):
        if not part.strip():
            continue
        match = re.fullmatch(
            r"\s*([^:]+?)\s*:\s*([0-9.eE+]+)\s*-\s*([0-9.eE+]+)\s*", part
        )
        if not match:
            raise Problem(
                f"The band {part.strip()!r} cannot be read.",
                why="A band is written 'name: shortest-longest', periods in seconds.",
                fix="Write it like 'minutes: 60-3600'.",
            )
        name, low, high = match.group(1), float(match.group(2)), float(match.group(3))
        if not 0 < low < high:
            raise Problem(
                f"The band {name!r} is not a band.",
                why="Its shortest period must be above zero and below its longest.",
                fix="Write the shorter period first, like 'minutes: 60-3600'.",
            )
        out.append(Band(name, low, high))
    if not out:
        raise Problem(
            "No band is given.",
            why="The features are measured in bands of periods.",
            fix="Write at least one band, like 'minutes: 60-3600', or choose a preset.",
        )
    keys = [b.key for b in out]
    if len(set(keys)) < len(keys):
        raise Problem(
            "Two bands have the same name.",
            why="Each band gives its columns its name: two would collide.",
            fix="Give each band its own name.",
        )
    return out


def mad(x: np.ndarray) -> float:
    """Robust spread: 1.4826 times the median absolute deviation."""
    x = x[np.isfinite(x)]
    if len(x) < 5:
        return float("nan")
    return float(ROBUST * np.median(np.abs(x - np.median(x))))


def block_means(
    t: np.ndarray, values: np.ndarray, pieces: list[np.ndarray], factor: int
) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """Averages of ``factor`` samples within each piece: a gentle anti-alias."""
    if factor <= 1:
        return t, values, pieces
    times, means, new_pieces, start = [], [], [], 0
    for piece in pieces:
        n = len(piece) // factor
        if n == 0:
            continue
        cut = piece[: n * factor]
        times.append(t[cut].reshape(n, factor).mean(axis=1))
        means.append(values[cut].reshape(n, factor).mean(axis=1))
        new_pieces.append(np.arange(start, start + n))
        start += n
    if not times:
        return np.empty(0), np.empty(0), []
    return np.concatenate(times), np.concatenate(means), new_pieces


def band_series(
    t: np.ndarray, values: np.ndarray, rate: float, pieces: list[np.ndarray], band: Band
) -> tuple[np.ndarray, np.ndarray]:
    """The signal filtered to a band, at a rate the band needs (times, values)."""
    wanted = 20.0 / band.shortest_s
    factor = max(int(rate // wanted), 1)
    td, vd, pd_ = block_means(t, values, pieces, factor)
    if not len(td):
        return td, vd
    filtered = bandpass(vd, rate / factor, 1 / band.longest_s, 1 / band.shortest_s, pd_)
    return td, filtered


def spectral_alpha(x: np.ndarray, rate: float) -> float:
    """The spectral slope alpha (power as 1/f^alpha), over the middle frequencies."""
    x = x[np.isfinite(x)]
    if len(x) < 64:
        return float("nan")
    frequency, power = signal.welch(x - np.mean(x), fs=rate, nperseg=min(len(x), 1024))
    span = len(x) / rate
    low, high = 4 / span, min(rate / 4, 400 / span)
    keep = (frequency >= low) & (frequency <= high) & (power > 0)
    if keep.sum() < 5:
        return float("nan")
    slope = np.polyfit(np.log10(frequency[keep]), np.log10(power[keep]), 1)[0]
    return float(-slope)


def window_features(
    t: np.ndarray, x: np.ndarray, rate: float, subwindows: int
) -> dict[str, float]:
    """Level, spread, stationarity, trend, colour and shape of one window."""
    out: dict[str, float] = {
        "level_median_uv": float(np.median(x)),
        "level_range_uv": float(np.percentile(x, 95) - np.percentile(x, 5)),
        "broadband_mad_uv": mad(x),
        "difference_noise_uv": mad(np.diff(x)) / np.sqrt(2) if len(x) > 6 else np.nan,
    }
    chunk = len(x) // subwindows
    spreads = (
        np.array([mad(x[i * chunk : (i + 1) * chunk]) for i in range(subwindows)])
        if chunk >= 10
        else np.array([])
    )
    spreads = spreads[np.isfinite(spreads) & (spreads > 0)]
    out["stationarity_cv"] = (
        float(np.std(spreads) / np.mean(spreads)) if len(spreads) >= 3 else np.nan
    )
    out["trend_uv_per_h"] = (
        float(np.polyfit(t - t[0], x, 1)[0] * 3600) if np.ptp(t) > 0 else np.nan
    )
    out["spectral_alpha"] = spectral_alpha(x, rate)
    out["skewness"] = float(stats.skew(x)) if len(x) > 8 else np.nan
    out["kurtosis"] = float(stats.kurtosis(x, fisher=True)) if len(x) > 8 else np.nan
    return out


def band_features(spreads: dict[str, float], order: list[str]) -> dict[str, float]:
    """Shares of energy among the bands, and ratios of neighbouring bands."""
    out: dict[str, float] = {}
    energy = {k: v**2 for k, v in spreads.items() if np.isfinite(v)}
    total = sum(energy.values())
    for key in order:
        out[f"frac_{key}"] = (
            energy[key] / total if key in energy and total > 0 else np.nan
        )
    for first, second in itertools.pairwise(order):
        a, b = spreads.get(first, np.nan), spreads.get(second, np.nan)
        out[f"ratio_{first}_over_{second}"] = (
            float(a / b) if np.isfinite(a) and np.isfinite(b) and b > 0 else np.nan
        )
    return out


DIMENSIONLESS_PREFIXES = ("frac_", "ratio_")
DIMENSIONLESS = ("spectral_alpha", "stationarity_cv", "skewness", "kurtosis")


def feature_columns(frame: pd.DataFrame, text: str, meta: dict[str, Any]) -> list[str]:
    """The features named, or the spectral shape: shares, ratios, slope.

    Raises:
        ValueError: If a named feature is missing, or none is left.
    """
    names = [n.strip() for n in text.split(",") if n.strip()]
    if names:
        missing = [n for n in names if n not in frame]
        if missing:
            raise Problem(
                f"The features have no {', '.join(missing)}.",
                why="They have "
                f"{', '.join(meta.get('features', [c for c in frame.columns]))}.",
                fix="Write names among those in Features, or leave the field empty.",
            )
        return names
    shape = [c for c in frame.columns if c.startswith(DIMENSIONLESS_PREFIXES)]
    shape += [c for c in ("spectral_alpha",) if c in frame]
    if not shape:
        raise Problem(
            "These windows hold no shares or ratios of bands.",
            why="By default the index and the classes use them.",
            fix="Make the windows with State features, or name the features to use.",
        )
    return shape


def ranks(values: np.ndarray) -> np.ndarray:
    """Each column as its rank, from 0 to 1 (ties share the mean rank)."""
    out = np.empty_like(values, dtype=float)
    n = len(values)
    for j in range(values.shape[1]):
        out[:, j] = (stats.rankdata(values[:, j]) - 0.5) / n
    return out


def normal_scores(values: np.ndarray) -> np.ndarray:
    """Ranks turned into normal quantiles: no tail can dominate a distance."""
    return np.asarray(stats.norm.ppf(ranks(values)))


def features_of(table: Table) -> pd.DataFrame:
    """A table of state features, checked.

    Raises:
        ValueError: If the table has no time column.
    """
    frame: pd.DataFrame = table.data.to_pandas()
    if "t" not in frame:
        raise Problem(
            "These windows have no time (column 't').",
            why="The node follows the windows in time.",
            fix="Link the output of State features.",
        )
    if "channel" not in frame:
        frame["channel"] = table.label or "channel"
    frame["channel"] = frame["channel"].astype(str)
    return frame
