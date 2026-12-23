# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the rhythm nodes share: spectra with holes, the continuum, fits, folds.

* :func:`periodogram`, the amplitude spectrum of a series on a regular
  grid with holes (zero-filled, padded), with its **spectral window**: the
  spectrum of the holes alone, where peaks of the sampling pattern show;
* :func:`background`, the continuum under the lines: a running median over
  0.8 octave, which follows a red continuum and ignores narrow peaks;
* :func:`continuum_surrogate`, the null for lines: a series with the
  continuum's spectrum and random phases, and no line. Phase-randomised
  surrogates keep the spectrum *with* its lines, so they cannot test for a
  line: a rhythm in the data is in every surrogate too;
* :func:`common_phase_fit`, an oscillation of one period with a phase common
  to the whole recording and a free level for each piece;
* :func:`component`, the amplitude and phase at one period by least
  squares; :func:`fold`, the average cycle.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import fft

from trifola_sdk.activity import Activity
from trifola_sdk.problems import Problem

OCTAVES = 0.8
"""Width of the running median that estimates the continuum."""

WINDOW_ALIAS = 0.25
"""A peak where the spectral window reaches this may come from the holes."""

REFERENCES_H = {12.0: "12 h", 24.0: "24 h", 168.0: "a week"}
"""Periods named in the tables when a peak falls within their resolution."""


# ---------------------------------------------------------------- spectra --


@dataclass
class Spectrum:
    """Frequencies (Hz), squared amplitudes, and the spectral window."""

    frequency: np.ndarray
    power: np.ndarray
    window: np.ndarray
    span_s: float


def periodogram(series: Activity, pad: int = 4) -> Spectrum:
    """The squared amplitude of a sinusoid at each frequency, holes zero-filled.

    A sinusoid of amplitude A over a fully observed series gives A² at its
    frequency; with holes the estimate uses the samples present. The window
    is the spectrum of the pattern of samples (1 at zero frequency).
    """
    known = np.isfinite(series.values)
    present = int(known.sum())
    if present < 8:
        raise Problem(
            f"{series.channel} has fewer than eight values.",
            why="A spectrum needs a few values at least.",
            fix="Use a longer recording, or shorter windows.",
        )
    y = np.where(known, series.values - np.nanmean(series.values), 0.0)
    size = fft.next_fast_len(max(pad, 1) * len(y), real=True)
    spectrum = fft.rfft(y, size)
    window = fft.rfft(known.astype(float), size)
    frequency = fft.rfftfreq(size, series.step)
    return Spectrum(
        frequency[1:],
        (2 * np.abs(spectrum[1:]) / present) ** 2,
        np.abs(window[1:]) / present,
        series.span_s,
    )


def background(frequency: np.ndarray, power: np.ndarray) -> np.ndarray:
    """The continuum: the median of the power over 0.8 octave around each point."""
    n = len(power)
    if n < 5:
        return np.asarray(np.maximum(power, 1e-300))
    log_f = np.log2(frequency)
    half = OCTAVES / 2
    starts = np.searchsorted(log_f, log_f - half, side="left")
    stops = np.searchsorted(log_f, log_f + half, side="right")
    least = max(5, n // 200)
    narrow = stops - starts < least
    if narrow.any():
        centre = np.arange(n)
        starts = np.where(narrow, np.maximum(0, centre - least // 2), starts)
        stops = np.where(narrow, np.minimum(n, starts + least), stops)
    out = np.empty(n)
    block = max(1, n // 2000)
    for first in range(0, n, block):
        last = min(first + block, n)
        middle = (first + last) // 2
        out[first:last] = np.median(power[starts[middle] : stops[middle]])
    return np.maximum(out, 1e-300)


def continuum_surrogate(series: Activity, rng: np.random.Generator) -> np.ndarray:
    """A series with the continuum's spectrum, random phases, and no line.

    It is noise drawn from the continuum: a red continuum gives red noise, a
    1/f continuum 1/f noise, where an AR(1) null would assume one shape.

    The holes are bridged by straight lines to make the copy, then emptied
    again; the amplitude spectrum is replaced by its running median over 0.8
    octave, which keeps the shape of the continuum (red, 1/f, whatever it
    is) and drops narrow lines.
    """
    values = series.values
    known = np.isfinite(values)
    index = np.arange(len(values))
    filled = np.interp(index, index[known], values[known])
    mean = float(filled.mean())
    spectrum = fft.rfft(filled - mean)
    amplitude = np.abs(spectrum)
    frequency = fft.rfftfreq(len(filled), series.step)
    smooth = np.zeros_like(amplitude)
    if len(amplitude) > 6:
        smooth[1:] = background(frequency[1:], amplitude[1:] ** 2) ** 0.5
    # complex Gaussian coefficients: random phases and the scatter of power
    # that noise has from one frequency to the next (without it, every copy
    # would have a perfectly smooth spectrum and no chance peak at all); the
    # median of exponentially scattered power is ln 2 of its mean
    scale = smooth / np.sqrt(2 * np.log(2))
    draw = rng.normal(0, 1, len(scale)) + 1j * rng.normal(0, 1, len(scale))
    copy = fft.irfft(scale * draw, len(filled)) + mean
    copy[~known] = np.nan
    return np.asarray(copy)


def in_range(spectrum: Spectrum, low_h: float, high_h: float) -> np.ndarray:
    """Frequencies whose period lies from ``low_h`` to ``high_h`` hours."""
    period_h = 1 / spectrum.frequency / 3600
    return np.asarray((period_h >= low_h) & (period_h <= high_h))


def peaks_of(
    spectrum: Spectrum, ratio: np.ndarray, mask: np.ndarray, most: int
) -> list[int]:
    """Indices of the strongest local maxima, two resolutions apart at least."""
    candidates = np.flatnonzero(mask)
    if not len(candidates):
        return []
    local = [
        i
        for i in candidates
        if (i == 0 or ratio[i] >= ratio[i - 1])
        and (i == len(ratio) - 1 or ratio[i] >= ratio[i + 1])
    ]
    resolution = 2.0 / spectrum.span_s if spectrum.span_s > 0 else 0.0
    chosen: list[int] = []
    for i in sorted(local, key=lambda k: -ratio[k]):
        f = spectrum.frequency[i]
        if all(abs(f - spectrum.frequency[j]) >= resolution for j in chosen):
            chosen.append(int(i))
        if len(chosen) >= most:
            break
    return chosen


def near_reference(period_h: float, resolution_h: float) -> str:
    """The name of a reference period within the resolution, if any."""
    for reference, name in REFERENCES_H.items():
        if abs(period_h - reference) <= max(resolution_h, 0.01 * reference):
            return name
    return ""


# ------------------------------------------------------------- components --


def component(t: np.ndarray, y: np.ndarray, period_s: float) -> tuple[float, float]:
    """Amplitude and phase (radians) of the sinusoid at one period, with a mean."""
    omega = 2 * np.pi / period_s
    design = np.column_stack([np.ones(len(t)), np.cos(omega * t), np.sin(omega * t)])
    coefficients, *_ = np.linalg.lstsq(design, y, rcond=None)
    return float(np.hypot(coefficients[1], coefficients[2])), float(
        np.arctan2(coefficients[2], coefficients[1])
    )


@dataclass
class Packed:
    """Pieces long enough to hold a phase, laid end to end."""

    t: np.ndarray
    y: np.ndarray
    group: np.ndarray
    groups: int
    total: float


def pack(series: Activity, values: np.ndarray, pieces: list[np.ndarray]) -> Packed:
    """The values of the pieces, each centred on its own mean."""
    t = np.concatenate([series.t[p] for p in pieces])
    y = np.concatenate([values[p] for p in pieces])
    group = np.concatenate([np.full(len(p), k) for k, p in enumerate(pieces)])
    counts = np.bincount(group).astype(float)
    centred = y - (np.bincount(group, weights=y) / counts)[group]
    return Packed(t, centred, group, len(pieces), float(np.dot(centred, centred)))


def common_phase_fit(packed: Packed, period_s: float) -> tuple[float, float, float]:
    """Explained share, cosine and sine of one oscillation with a common phase.

    Each piece keeps a free level (it is centred on its mean, and so are the
    cosine and the sine within it), and two parameters only are shared by
    the whole recording: the phase is common, so the coherence between
    pieces far apart is what fixes the period.
    """
    if packed.total <= 0:
        return 0.0, 0.0, 0.0
    omega = 2 * np.pi / period_s
    counts = np.bincount(packed.group, minlength=packed.groups).astype(float)

    def centre(x: np.ndarray) -> np.ndarray:
        means = np.bincount(packed.group, weights=x, minlength=packed.groups) / counts
        return np.asarray(x - means[packed.group])

    c = centre(np.cos(omega * packed.t))
    s = centre(np.sin(omega * packed.t))
    scc, sss, scs = float(c @ c), float(s @ s), float(c @ s)
    scy, ssy = float(c @ packed.y), float(s @ packed.y)
    determinant = scc * sss - scs * scs
    if abs(determinant) < 1e-12:
        return 0.0, 0.0, 0.0
    a = (sss * scy - scs * ssy) / determinant
    b = (scc * ssy - scs * scy) / determinant
    return float((a * scy + b * ssy) / packed.total), float(a), float(b)


def usable_pieces(
    series: Activity, period_s: float, fraction: float
) -> list[np.ndarray]:
    """Pieces spanning at least ``fraction`` of a cycle (shorter ones fix no phase)."""
    out: list[np.ndarray] = []
    for piece in series.pieces():
        if (
            len(piece) >= 4
            and series.t[piece[-1]] - series.t[piece[0]] >= fraction * period_s
        ):
            out.append(piece)
    return out


def blocks(
    pieces: list[np.ndarray], series: Activity, length_s: float
) -> list[np.ndarray]:
    """The pieces cut into blocks no longer than ``length_s``: units to resample."""
    out: list[np.ndarray] = []
    for piece in pieces:
        size = max(int(length_s / series.step), 4)
        out.extend(piece[k : k + size] for k in range(0, len(piece), size))
    return [b for b in out if len(b) >= 4]


# ------------------------------------------------------------------- folds --


def fold(
    t: np.ndarray, y: np.ndarray, period_s: float, bins: int, origin_s: float = 0.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The average cycle: median and standard error in each phase bin."""
    phase = np.mod(t + origin_s, period_s) / period_s
    which = np.minimum((phase * bins).astype(int), bins - 1)
    median = np.full(bins, np.nan)
    error = np.full(bins, np.nan)
    counts = np.bincount(which, minlength=bins)
    for k in range(bins):
        chunk = y[which == k]
        if len(chunk) >= 3:
            median[k] = float(np.median(chunk))
            mad = float(np.median(np.abs(chunk - median[k])))
            error[k] = 1.4826 * mad / np.sqrt(len(chunk))
    return median, error, counts


def harmonics(profile: np.ndarray, orders: int = 3) -> list[float]:
    """Amplitudes of the first harmonics of a cycle (bins evenly spread)."""
    known = np.isfinite(profile)
    if known.sum() < 2 * orders + 2:
        return [float("nan")] * orders
    phase = (np.arange(len(profile)) + 0.5) / len(profile)
    phase, values = phase[known], profile[known] - np.mean(profile[known])
    out = []
    for order in range(1, orders + 1):
        c = np.sum(values * np.cos(2 * np.pi * order * phase))
        s = np.sum(values * np.sin(2 * np.pi * order * phase))
        out.append(float(np.hypot(c, s) / len(values) * 2))
    return out


def asymmetry(profile: np.ndarray) -> tuple[float, float]:
    """The share of the cycle spent rising (minimum to maximum), and rise/fall."""
    known = np.isfinite(profile)
    if known.sum() < 8:
        return float("nan"), float("nan")
    n = len(profile)
    filled = np.interp(np.arange(n), np.flatnonzero(known), profile[known])
    rotated = np.roll(filled, -int(np.argmin(filled)))
    top = int(np.argmax(rotated))
    if top in (0, n - 1):
        return float("nan"), float("nan")
    return top / n, top / (n - top)


def utc_offset_s(zone: Any, when: float) -> float:
    """The zone's offset from UTC at one instant, in seconds."""
    from datetime import UTC, datetime

    moment = datetime.fromtimestamp(when, tz=UTC).astimezone(zone)
    offset = moment.utcoffset()
    return offset.total_seconds() if offset is not None else 0.0


def zone_of(name: str) -> Any:
    """A time zone by name; the computer's own when the name is empty.

    Raises:
        ValueError: If no zone has that name.
    """
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
