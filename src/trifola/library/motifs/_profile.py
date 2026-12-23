# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The matrix profile and what the motif nodes build on it (NumPy only).

For every stretch of ``m`` values of a series, the *matrix profile* holds the
distance to its nearest neighbour elsewhere in the series: where it is
small, a shape recurs. It is computed here row by row (the STOMP recurrence:
each row of sliding dot products from the one before), over *pieces*: a
stretch that holds a hole, or crosses from one segment to the next, is never
a candidate. Three ways of comparing two stretches:

* ``shape``: each stretch on its own mean and spread (z-normalised); only
  the form counts, not the level or the size. A stretch flatter than the
  median stretch is divided by the median spread instead of its own: blown
  up to unit size, flat noise would resemble any other flat noise, and
  smooth series are full of it;
* ``centred``: each stretch on its own mean; the size counts (for intervals
  in logarithm: the proportions between them, at any tempo);
* ``raw``: the values as they are.

A stretch's score is the distance to its k-th nearest neighbour, none of
them overlapping (one length on either side), so that a stretch is never its
own neighbour a step later: it is small only for a form that returns at
least k times. The motifs are the best scores taken in turn, each excluding
the neighbourhood of its members.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MODES = ("shape", "centred", "raw")
REFRESH = 256
"""Rows after which the sliding dot products are computed afresh (rounding)."""
SIGNATURE = 32
"""Points of a motif's signature, whatever its length."""


@dataclass
class Prepared:
    """A series ready for one length: filled values and per-stretch statistics."""

    x: np.ndarray
    m: int
    valid: np.ndarray
    mean: np.ndarray
    norm: np.ndarray
    sumsq: np.ndarray
    mode: str
    floor: float = 0.0
    """``norm`` and ``sumsq`` hold, by mode: (spread used, centred sum of
    squares) for shape; (centred sum of squares, sum of squares) for centred;
    (sum of squares, sum of squares) for raw. ``floor`` is the median spread
    a flat stretch is divided by (shape only)."""


def prepare(values: np.ndarray, piece: np.ndarray, m: int, mode: str) -> Prepared:
    """Statistics of every stretch of ``m`` values; which stretches may be used.

    ``piece`` gives each value's piece (-1 for a hole); a stretch is valid when
    its first and last values belong to one piece (pieces are runs of filled
    values, so it then holds no hole). In ``shape`` mode a series whose
    stretches have no spread at all has no form, and nothing is valid.
    """
    if mode not in MODES:
        raise ValueError(f"unknown comparison {mode!r}")
    x = np.where(np.isfinite(values) & (piece >= 0), values, 0.0).astype(float)
    n = len(x) - m + 1
    if n <= 0:
        empty = np.zeros(0)
        return Prepared(x, m, empty.astype(bool), empty, empty, empty, mode)
    floor = 0.0
    valid = (piece[:n] >= 0) & (piece[:n] == piece[m - 1 :])
    total = np.concatenate([[0.0], np.cumsum(x)])
    total2 = np.concatenate([[0.0], np.cumsum(x * x)])
    sums = total[m:] - total[:-m]
    sumsq = total2[m:] - total2[:-m]
    mean = sums / m
    centred = np.maximum(sumsq - m * mean**2, 0.0)
    if mode == "shape":
        spread = np.sqrt(centred / m)
        # a stretch flatter than the series' typical stretch is not blown up
        # to its size: its noise would match any other flat noise
        floor = float(np.median(spread[valid])) if valid.any() else 0.0
        valid &= floor > 0
        norm = np.maximum(spread, floor if floor > 0 else 1.0)
        sumsq = centred
    elif mode == "centred":
        norm = centred
    else:
        norm = sumsq
    return Prepared(x, m, valid, mean, norm, sumsq, mode, floor)


def sliding_dot(query: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Dot products of ``query`` with every stretch of ``x`` of its length (FFT)."""
    m, n = len(query), len(x)
    size = 1 << int(np.ceil(np.log2(n + m)))
    product = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(query[::-1], size), size)
    return np.asarray(product[m - 1 : n], dtype=float)


def distances(p: Prepared, i: int, qt: np.ndarray) -> np.ndarray:
    """Distances from stretch i to every stretch, from their dot products."""
    m = p.m
    if p.mode == "shape":
        cross = (qt - m * p.mean[i] * p.mean) / (p.norm[i] * p.norm)
        d2 = p.sumsq[i] / p.norm[i] ** 2 + p.sumsq / p.norm**2 - 2 * cross
    elif p.mode == "centred":
        d2 = p.norm[i] + p.norm - 2 * (qt - m * p.mean[i] * p.mean)
    else:
        d2 = p.norm[i] + p.norm - 2 * qt
    return np.asarray(np.sqrt(np.maximum(d2, 0.0)), dtype=float)


def nearest(d: np.ndarray, exclusion: int, k: int) -> tuple[list[int], list[float]]:
    """The k nearest stretches in a row of distances, none overlapping another."""
    d = d.copy()
    where: list[int] = []
    found: list[float] = []
    for _ in range(k):
        j = int(np.argmin(d))
        if not np.isfinite(d[j]):
            break
        where.append(j)
        found.append(float(d[j]))
        d[max(0, j - exclusion + 1) : j + exclusion] = np.inf
    return where, found


def row(p: Prepared, i: int, qt: np.ndarray, exclusion: int) -> np.ndarray:
    """Distances from stretch i to every usable stretch outside its own reach."""
    d = distances(p, i, qt)
    d[~p.valid] = np.inf
    d[max(0, i - exclusion + 1) : i + exclusion] = np.inf
    return d


def profile(p: Prepared, exclusion: int, k: int = 1) -> np.ndarray:
    """For every stretch, the distance to its k-th nearest neighbour (none overlap).

    With k = 1 this is the matrix profile; with k > 1 a stretch scores well
    only if its form returns at least k times elsewhere, which is what a
    motif is (a single close pair is common in any smooth series).
    """
    x, m = p.x, p.m
    n = len(p.valid)
    out = np.full(n, np.inf)
    if n < 2:
        return out
    first_row = sliding_dot(x[:m], x)
    qt = first_row.copy()
    for i in range(n):
        if i and i % REFRESH:
            qt[1:] = qt[:-1] - x[i - 1] * x[: n - 1] + x[i + m - 1] * x[m : n + m - 1]
            qt[0] = first_row[i]
        elif i:
            qt = sliding_dot(x[i : i + m], x)
        if not p.valid[i]:
            continue
        _, found = nearest(row(p, i, qt, exclusion), exclusion, k)
        if len(found) == k:
            out[i] = found[-1]
    return out


def top_motifs(
    p: Prepared, scores: np.ndarray, exclusion: int, k: int, count: int
) -> list[tuple[int, list[int], float]]:
    """The best-scoring stretches in turn, with their k neighbours.

    Each choice excludes the neighbourhood of the stretch and of its
    neighbours, so that the next motif is another form, not the same one
    found from one of its members.
    """
    left = scores.copy()
    out: list[tuple[int, list[int], float]] = []
    while len(out) < count and len(left):
        i = int(np.argmin(left))
        if not np.isfinite(left[i]):
            break
        qt = sliding_dot(p.x[i : i + p.m], p.x)
        members, _ = nearest(row(p, i, qt, exclusion), exclusion, k)
        out.append((i, members, float(left[i])))
        for j in (i, *members):
            left[max(0, j - exclusion + 1) : j + exclusion] = np.inf
    return out


def occurrences(
    p: Prepared, template: int, radius: float, exclusion: int
) -> list[tuple[int, float]]:
    """Stretches within ``radius`` of the template, closest first, not overlapping."""
    d = distances(p, template, sliding_dot(p.x[template : template + p.m], p.x))
    d[~p.valid] = np.inf
    order = np.argsort(d)
    taken = np.zeros(len(d), dtype=bool)
    out: list[tuple[int, float]] = []
    for k in order:
        if d[k] > radius:
            break
        if taken[k]:
            continue
        out.append((int(k), float(d[k])))
        taken[max(0, k - exclusion + 1) : k + exclusion] = True
    return sorted(out)


def normalised(p: Prepared, i: int) -> np.ndarray:
    """Stretch i as it is compared: on its mean, and its spread (or the floor)."""
    x = p.x[i : i + p.m]
    if p.mode == "raw":
        return np.array(x, dtype=float)
    out = x - p.mean[i]
    if p.mode == "shape":
        out = out / p.norm[i]
    return np.asarray(out, dtype=float)


def signature(values: np.ndarray, mode: str, points: int = SIGNATURE) -> np.ndarray:
    """A motif's form on a fixed number of points, normalised as compared."""
    values = np.asarray(values, dtype=float)
    resampled = np.interp(
        np.linspace(0, 1, points), np.linspace(0, 1, len(values)), values
    )
    if mode != "raw":
        resampled = resampled - resampled.mean()
    if mode == "shape":
        spread = float(resampled.std())
        if spread > 0:
            resampled = resampled / spread
    return np.asarray(resampled, dtype=float)


def lower_p(observed: float, null: np.ndarray) -> float:
    """(#{null ≤ observed} + 1) / (N + 1): how often chance comes as close.

    Empirical on purpose: the closest neighbours of a series come, now and
    then, far closer than usual by pure coincidence, and a normal fitted to a
    few dozen copies misses that tail (it called noise a motif one time in
    ten at p < 0.05).
    """
    null = np.asarray(null, dtype=float)
    null = null[np.isfinite(null)]
    if not len(null):
        return float("nan")
    return float((np.sum(null <= observed) + 1.0) / (len(null) + 1.0))


def overlap(a: tuple[int, int], b: tuple[int, int]) -> int:
    """How many positions two half-open spans share."""
    return max(0, min(a[1], b[1]) - max(a[0], b[0]))
