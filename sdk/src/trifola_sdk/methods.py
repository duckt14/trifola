# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Numerical methods shared by the library nodes.

These are the methods of the October 2026 analysis, kept operation for
operation so that the library reproduces its numbers exactly, with the
reasons for each choice written next to it. They work on plain NumPy arrays
of times (seconds) and values (microvolts) and know nothing of nodes.

SciPy and pandas are imported inside the functions that need them: the kit
itself does not require them, the nodes that use these functions declare
them in ``requires``.
"""

from __future__ import annotations

from typing import Any

import numpy as np

# ------------------------------------------------------------- times --


def relative_time(t: np.ndarray) -> np.ndarray:
    """Seconds from the first sample."""
    return np.asarray(t, dtype=np.float64) - float(t[0])


def median_step(time: np.ndarray) -> float:
    """The usual time between two samples."""
    return float(np.median(np.diff(time)))


# --------------------------------------------------------- dispersion --


def robust_sigma(values: np.ndarray) -> float:
    """1.4826 times the median absolute deviation; NaN under ten values."""
    v = values[np.isfinite(values)]
    if len(v) < 10:
        return float("nan")
    return 1.4826 * float(np.median(np.abs(v - np.median(v))))


def window_variation(
    segment: np.ndarray, step: float, window_s: float = 30.0, sigmas: float = 6.0
) -> tuple[np.ndarray, np.ndarray]:
    """Level changes between adjacent windows, drift removed, and a threshold.

    Comparing the medians of two adjacent windows sees a change whether it
    takes one sample or half a minute: consecutive differences only see the
    fast ones (on a synthetic with thirty known slow pulses, a detector on
    consecutive differences found none).

    The slow drift is removed first: the variation is reduced by its own
    rolling median over twenty windows, where drift is nearly constant and an
    isolated event is a small fraction. The dispersion is then measured on the
    quietest part: the first quartile of the absolute residual, which for a
    Gaussian is 0.3186 sigma and stands up to three quarters of contaminated
    samples.

    Returns:
        The residual variation (NaN where undefined) and, per sample, the
        threshold ``sigmas`` times the dispersion; two empty arrays when the
        segment is too short to say anything.
    """
    import pandas as pd

    width = max(3, int(window_s / step))
    n = len(segment)
    if n < 4 * width:
        return np.array([]), np.array([])
    series = pd.Series(segment)
    before = series.rolling(width, min_periods=width // 2).median().to_numpy()
    after = (
        series[::-1].rolling(width, min_periods=width // 2).median().to_numpy()[::-1]
    )
    variation = np.full(n, np.nan)
    variation[:-width] = after[width:] - before[:-width]
    slow = max(21, 20 * width)
    floor = (
        pd.Series(variation)
        .rolling(slow, center=True, min_periods=width)
        .median()
        .to_numpy()
    )
    residual = variation - np.where(np.isfinite(floor), floor, 0.0)
    valid = residual[np.isfinite(residual)]
    if len(valid) < 50:
        return np.array([]), np.array([])
    deviations = np.abs(valid - np.median(valid))
    dispersion = float(np.quantile(deviations, 0.25)) / 0.3186
    if dispersion <= 0:
        # a quarter of identical samples: fall back on the median, less
        # robust but never zero
        dispersion = 1.4826 * float(np.median(deviations))
    if dispersion <= 0:
        return np.array([]), np.array([])
    return residual, np.full(n, sigmas * dispersion)


# --------------------------------------------------- the noise curve --

SCALES: tuple[float, ...] = (5.0, 10.0, 20.0, 30.0, 60.0, 120.0, 300.0, 600.0)
"""Window lengths (s) of the noise curve."""


def noise_curve(
    time: np.ndarray, values: np.ndarray, scales: tuple[float, ...] = SCALES
) -> dict[float, float]:
    """Dispersion of adjacent-window level changes, for each window length.

    An Allan-type deviation, robust and with the drift removed (see
    :func:`window_variation` at one sigma). Scales shorter than three steps,
    or longer than a quarter of the recording, are left out.
    """
    step = median_step(time)
    found: dict[float, float] = {}
    for scale in scales:
        if scale / step < 3 or len(values) < 4 * (scale / step):
            continue
        _, threshold = window_variation(values, step, window_s=scale, sigmas=1.0)
        if len(threshold):
            found[scale] = float(threshold[0])
    return found


def loglog_slope(curve: dict[float, float]) -> float:
    """Log-log slope of a curve; NaN with fewer than three points.

    The October scripts returned its opposite and printed ``W^-slope``; here
    the slope is returned as it is (white noise gives -0.5).
    """
    if len(curve) < 3:
        return float("nan")
    x = np.log(np.array(sorted(curve)))
    y = np.log(np.array([curve[k] for k in sorted(curve)]))
    return float(np.polyfit(x, y, 1)[0])


def curve_slope(curve: dict[float, float], from_s: float = 30.0) -> float:
    """The slope over the scales from ``from_s`` up, as the October summaries."""
    return loglog_slope({k: v for k, v in curve.items() if k >= from_s})


# ----------------------------------------------------------- spectra --


def welch_asd(
    time: np.ndarray, values: np.ndarray, segments: int = 11
) -> tuple[np.ndarray, np.ndarray]:
    """Amplitude spectral density (µV/√Hz) by Welch's method, zero frequency out.

    The segment length decides the lowest visible frequency: eleven segments
    over ten hours reach about 3e-4 Hz, periods near an hour, averaged over
    eleven stretches so the curve reads as a curve, not a comb.
    """
    from scipy import signal

    step = median_step(time)
    fs = 1.0 / step
    nperseg = int(len(values) / segments)
    nperseg = max(256, 2 ** int(np.floor(np.log2(nperseg))))
    f, p = signal.welch(
        values - np.mean(values),
        fs=fs,
        nperseg=nperseg,
        noverlap=nperseg // 2,
        window="hann",
        detrend="constant",
    )
    good = f > 0
    return f[good], np.sqrt(p[good])


def spectral_slope(
    f: np.ndarray, asd: np.ndarray, f_min: float = 1e-3, f_max: float = 0.5
) -> float:
    """Log-log slope of an amplitude spectrum between two frequencies."""
    inside = (f >= f_min) & (f <= f_max) & (asd > 0)
    if inside.sum() < 5:
        return float("nan")
    return float(np.polyfit(np.log(f[inside]), np.log(asd[inside]), 1)[0])


HOUR = 3600.0


def hourly_slopes(
    time: np.ndarray, values: np.ndarray, length: float = HOUR
) -> list[dict[str, float]]:
    """Slope of the noise curve (and its level) for each whole hour."""
    step = median_step(time)
    width = int(length / step)
    found = []
    for i in range(0, len(values) - width + 1, width):
        t = time[i : i + width]
        s = values[i : i + width]
        curve = noise_curve(t, s)
        long = {k: v for k, v in curve.items() if k >= 30}
        if len(long) < 3:
            continue
        found.append(
            {
                "hour": float(time[i] / HOUR),
                "slope": loglog_slope(long),
                "level_60": float(curve.get(60.0, np.nan)),
                "level_300": float(curve.get(300.0, np.nan)),
            }
        )
    return found


def stationary_scatter(
    mean_slope: float, hours: int, length: float = HOUR, fs: float = 4.99, seed: int = 5
) -> tuple[float, float]:
    """Mean and scatter of the hourly slope on a *stationary* process.

    A noise with the observed mean slope is built, cut into hours, and the
    scatter between hours measured: the floor against which the real scatter
    is read. Without it, a specimen that changes state cannot be told from a
    noisy estimate.
    """
    rng = np.random.default_rng(seed)
    n = int(length * fs * max(2, hours))
    white = rng.normal(0, 1, n)
    spectrum = np.fft.rfft(white)
    f = np.fft.rfftfreq(n, d=1.0 / fs)
    f[0] = f[1] if len(f) > 1 else 1.0
    # Allan slope alpha  ->  spectral exponent about -(1 + 2 alpha)
    exponent = -(1.0 + 2.0 * mean_slope) / 2.0
    shape = f**exponent
    shape[0] = 0.0
    s = np.fft.irfft(spectrum * shape, n=n)
    s = s / np.std(s)
    t = np.arange(n) / fs
    values = [d["slope"] for d in hourly_slopes(t, s, length)]
    if len(values) < 3:
        return float("nan"), float("nan")
    return float(np.mean(values)), float(np.std(values))


# ------------------------------------------------------- spectrogram --


def spectrogram(
    time: np.ndarray,
    values: np.ndarray,
    window_s: float = 600.0,
    step_s: float = 120.0,
    per_decade: int = 12,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Power density in time, in logarithmic frequency bands.

    Returns band centres (Hz), window times (s), the density (bands x times)
    and how many raw rows each band averages.
    """
    from scipy import signal

    step = median_step(time)
    fs = 1.0 / step
    nperseg = max(64, int(window_s / step))
    noverlap = max(0, nperseg - int(step_s / step))
    f, t, s = signal.spectrogram(
        values - np.mean(values),
        fs=fs,
        nperseg=nperseg,
        noverlap=noverlap,
        window="hann",
        detrend="constant",
        scaling="density",
    )
    good = f > 0
    f, s, counts = log_bands(f[good], s[good], per_decade)
    return f, t, s, counts


def log_bands(
    f: np.ndarray, s: np.ndarray, per_decade: int = 12
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Average the frequency rows in logarithmic bands.

    Without it the map means nothing: every cell of a one-window spectrogram
    is an estimate with two degrees of freedom, whose scatter equals its
    value. The specimen's and the shorted control's maps once measured 7.17x
    and 7.16x: the map drew the variance of the estimate. Averaging K rows
    lowers the scatter as √K; bands are logarithmic because high frequencies
    have many more rows to average.
    """
    positive = f > 0
    f, s = f[positive], s[positive]
    if len(f) < 4 or per_decade <= 0:
        return f, s, np.ones(len(f))
    n = max(6, int(per_decade * np.log10(f[-1] / f[0])))
    edges = np.logspace(np.log10(f[0]), np.log10(f[-1]), n + 1)
    centres, rows, counts = [], [], []
    for i in range(n):
        inside = (f >= edges[i]) & (f < edges[i + 1])
        if not inside.any():
            continue
        centres.append(float(np.exp(np.mean(np.log(f[inside])))))
        rows.append(s[inside].mean(axis=0))
        counts.append(int(inside.sum()))
    return np.array(centres), np.array(rows), np.array(counts)


def smooth_in_time(s: np.ndarray, windows: int = 9) -> np.ndarray:
    """Average each frequency row over a few neighbouring windows.

    Even after averaging in frequency each cell stays noisy: the specimen's
    map once looked *less* structured than the control's (2.48x against
    3.44x) while band power varied 25-fold through the night. Nine windows
    (an hour and a half) cut the estimate's noise by three and keep the slow
    modulation; the control is treated the same.
    """
    if windows <= 1 or s.shape[1] < 3 * windows:
        return s
    kernel = np.ones(windows) / windows
    return np.vstack([np.convolve(row, kernel, mode="same") for row in s])


def normalise_rows(s: np.ndarray, windows: int = 9) -> np.ndarray:
    """Each frequency against its own usual level, edges of the smoothing out."""
    smoothed = smooth_in_time(s, windows)
    medians = np.median(smoothed, axis=1, keepdims=True)
    medians[medians <= 0] = np.nan
    edge = windows // 2
    ratio = smoothed / medians
    if ratio.shape[1] > 2 * edge + 3 and edge:
        ratio[:, :edge] = np.nan
        ratio[:, -edge:] = np.nan
    return np.asarray(ratio)


def thirds(f: np.ndarray) -> list[tuple[str, float, float]]:
    """Three equal bands in logarithmic scale over the frequencies available."""
    lo, hi = float(f[0]), float(f[-1])
    a = lo * (hi / lo) ** (1 / 3)
    b = lo * (hi / lo) ** (2 / 3)

    def words(x: float) -> str:
        return f"{x * 1000:.0f} mHz" if x < 1 else f"{x:.2f} Hz"

    return [
        (f"slow (below {words(a)})", lo, a),
        (f"middle ({words(a)} to {words(b)})", a, b),
        (f"fast (above {words(b)})", b, hi * 1.01),
    ]


def band_amplitudes(f: np.ndarray, s: np.ndarray) -> dict[str, np.ndarray]:
    """Amplitude (µV) in each of :func:`thirds`, window by window."""
    integrate = getattr(np, "trapezoid", None) or np.trapz  # type: ignore[attr-defined]
    found = {}
    for name, lo, hi in thirds(f):
        inside = (f >= lo) & (f < hi)
        if inside.sum() < 2:
            continue
        found[name] = np.sqrt(integrate(s[inside], f[inside], axis=0))
    return found


def row_contrast(ratio: np.ndarray) -> np.ndarray:
    """How far each frequency row strays from its usual level (90th pct, log2)."""
    found = []
    for row in ratio:
        v = np.log2(row[np.isfinite(row) & (row > 0)])
        found.append(float(np.percentile(np.abs(v), 90)) if len(v) else np.nan)
    return np.array(found)


def compare_rows(
    f_a: np.ndarray, ratio_a: np.ndarray, f_b: np.ndarray, ratio_b: np.ndarray
) -> dict[str, Any]:
    """How many times map A swings more than map B, frequency by frequency.

    Row against row, because a row's contrast depends on how many raw rows it
    averages; and the maximum matters, not the median: an organism's activity
    sits in a few bands, and on a synthetic with 25 known events the median
    over rows read 1.00.
    """
    ca = row_contrast(ratio_a)
    cb = row_contrast(ratio_b)
    frequencies, ratios = [], []
    for fi, va in zip(f_a, ca, strict=False):
        if not np.isfinite(va):
            continue
        j = int(np.argmin(np.abs(np.log(f_b) - np.log(fi))))
        if np.isfinite(cb[j]) and cb[j] > 0:
            frequencies.append(fi)
            ratios.append(2**va / 2 ** cb[j])
    if not ratios:
        return {
            "maximum": float("nan"),
            "frequency": float("nan"),
            "median": float("nan"),
            "frequencies": np.array([]),
            "ratios": np.array([]),
        }
    r = np.array(ratios)
    fr = np.array(frequencies)
    k = int(np.argmax(r))
    return {
        "maximum": float(r[k]),
        "frequency": float(fr[k]),
        "median": float(np.median(r)),
        "frequencies": fr,
        "ratios": r,
    }


def read_comparison(comparison: dict[str, Any]) -> str:
    """``general``, ``scale`` or ``nothing``, from the median and the maximum.

    Synthetics of known nature showed what the two numbers say: stationary
    noise gives median 0.99 and maximum 1.35; a rising amplitude lifts every
    row (median 1.51); five-minute bursts lift one row only (maximum 8.35).
    """
    median, maximum = comparison["median"], comparison["maximum"]
    if not np.isfinite(maximum):
        return "nothing"
    if median > 1.3:
        return "general"
    if maximum > 1.5:
        return "scale"
    return "nothing"


# ---------------------------------------------------------- integrity --

GAP_STEPS = 5.0
JUMP_SIGMAS = 6.0
RETURN_FRACTION = 0.5
NOT_A_DISTURBANCE_S = 2.0
DRAWS = 2000


def find_gaps(time: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    """Indices ``i`` where time is missing between ``i`` and ``i + 1``, and how much."""
    jumps = np.diff(time)
    where = np.flatnonzero(jumps > GAP_STEPS * step)
    return where, jumps[where]


def find_jumps(values: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Jumps between consecutive samples beyond six robust sigmas."""
    differences = np.diff(values)
    sigma = robust_sigma(differences)
    if not np.isfinite(sigma) or sigma <= 0:
        return np.array([], dtype=int), float("nan"), float("nan")
    threshold = JUMP_SIGMAS * sigma
    return np.flatnonzero(np.abs(differences) > threshold), sigma, threshold


def jump_duration(
    values: np.ndarray, index: int, step: float, longest: int = 600
) -> tuple[float, float]:
    """How long a jump keeps the signal away from where it was, and its size.

    The starting level is the median of the samples before (one sample cannot
    define it); the event lasts until the signal is back within half the jump.
    """
    start = max(0, index - 25)
    base = float(np.median(values[start : index + 1]))
    jump = float(values[index + 1] - base)
    if jump == 0:
        return 0.0, 0.0
    limit = abs(jump) * RETURN_FRACTION
    end = min(len(values), index + 1 + longest)
    samples = 0
    for j in range(index + 1, end):
        if abs(values[j] - base) < limit:
            break
        samples += 1
    return samples * step, abs(jump)


def distance_to_edges(times: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Distance of each time from the nearest gap edge."""
    if len(edges) == 0:
        return np.full(len(times), np.inf)
    ordered = np.sort(np.asarray(edges, dtype=np.float64))
    position = np.searchsorted(ordered, times)
    position = (
        np.clip(position, 1, len(ordered) - 1)
        if len(ordered) > 1
        else np.zeros(len(times), dtype=int)
    )
    left = ordered[np.clip(position - 1, 0, len(ordered) - 1)]
    right = ordered[np.clip(position, 0, len(ordered) - 1)]
    return np.asarray(np.minimum(np.abs(times - left), np.abs(times - right)))


def nearness_test(
    times: np.ndarray, edges: np.ndarray, valid_times: np.ndarray, seed: int = 0
) -> dict[str, float] | None:
    """Do events sit closer to gap edges than chance would put them?

    The null draws event times among the instants really recorded (not
    between zero and the length: inside gaps there is nothing, and drawing
    there would bias the comparison in our favour).
    """
    if len(times) < 3 or len(edges) == 0:
        return None
    rng = np.random.default_rng(seed)
    observed = float(np.median(distance_to_edges(times, edges)))
    fake = np.empty(DRAWS)
    for k in range(DRAWS):
        draw = rng.choice(valid_times, size=len(times), replace=False)
        fake[k] = float(np.median(distance_to_edges(draw, edges)))
    p = float((np.sum(fake <= observed) + 1) / (DRAWS + 1))
    return {"observed_s": observed, "expected_s": float(np.median(fake)), "p": p}


def integrity(
    time: np.ndarray, values: np.ndarray, step: float | None = None
) -> dict[str, Any]:
    """Gaps, disturbance events and their nearness to gaps, as the October script.

    A jump on a gap edge is the seam between two pieces, not a jump of the
    signal: counted apart. A one-sample disturbance gives two crossings (up
    and down): crossings closer than four samples are one event.
    """
    step = step or median_step(time)
    gaps, lengths = find_gaps(time, step)
    edges = np.concatenate([time[gaps], time[gaps + 1]]) if len(gaps) else np.array([])
    indices, sigma, threshold = find_jumps(values)
    result: dict[str, Any] = {
        "step_s": step,
        "gaps": gaps,
        "gap_lengths_s": lengths,
        "sigma": sigma,
        "threshold": threshold,
        "events": np.array([], dtype=int),
        "durations_s": np.array([]),
        "amplitudes_uv": np.array([]),
        "seams": 0,
        "crossings": 0,
        "nearness": None,
    }
    if not np.isfinite(sigma):
        return result
    on_edges = np.isin(indices, gaps)
    inner = indices[~on_edges]
    result["seams"] = int(on_edges.sum())
    result["crossings"] = len(inner)
    if len(inner):
        groups, current = [], [inner[0]]
        for i in inner[1:]:
            if i - current[-1] <= 3:
                current.append(i)
            else:
                groups.append(current)
                current = [i]
        groups.append(current)
        inner = np.array([g[0] for g in groups], dtype=int)
    durations, amplitudes = [], []
    for i in inner:
        d, a = jump_duration(values, int(i), step)
        durations.append(d)
        amplitudes.append(a)
    result["events"] = inner
    result["durations_s"] = np.array(durations)
    result["amplitudes_uv"] = np.array(amplitudes)
    if len(inner):
        result["nearness"] = nearness_test(time[inner], edges, time)
    return result
