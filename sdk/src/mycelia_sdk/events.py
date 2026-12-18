# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Numerical methods for events, pulses and the tests on them.

The methods of the October 2026 analysis (``eventi_rapidi``, ``anomalie`` and
``impulsi_origine``), kept operation for operation so that the library nodes
reproduce its numbers exactly, with the reason for every choice written next
to it. Like :mod:`mycelia_sdk.methods` they work on plain NumPy arrays of
times (seconds, from the first sample) and values (microvolts), and import
SciPy and pandas only inside the functions that need them.

Three detectors, each tuned to a different thing:

- :func:`find_changes` compares the medians of two adjacent windows: it sees
  a change of level whether it takes one sample or half a minute, at the
  scale of the window (:func:`scan_scales` tries them all);
- :func:`find_pulses` looks for short pulses standing out of an 11 s rolling
  median: rare, large, brief;
- :func:`find_slow_events` uses the adjacent-window detector at the minute's
  scale, because a residual against a rolling median cannot see what lasts
  as long as the median's window.

The tests after them never decide on a count alone: counts are compared at
a common amplitude (:func:`common_amplitude_rows`), and the origin of pulses
is probed by what tells two mechanisms apart (polarity, duration, drift).
"""

from __future__ import annotations

from typing import Any

import numpy as np

from mycelia_sdk.methods import SCALES, median_step, noise_curve, window_variation

# ---------------------------------------------------------- grouping --


def _groups(indices: np.ndarray, separation: int) -> list[list[int]]:
    """Runs of indices no more than ``separation`` apart."""
    groups: list[list[int]] = []
    current = [indices[0]]
    for i in indices[1:]:
        if i - current[-1] <= separation:
            current.append(i)
        else:
            groups.append(current)
            current = [i]
    groups.append(current)
    return groups


# ----------------------------------------------------- level changes --

CHANGE_SIGMAS = 6.0
"""Threshold of the change detector, in robust sigmas of its residual."""

BEFORE_S = 120.0
"""The stretch before an event on which the local trend is fitted."""

AFTER_S = 600.0
"""The stretch after an event on which its return is measured."""

RETURN_MINIMUM = 0.5
"""An event *returns* if it loses at least this share of its initial jump."""

RATIO_MINIMUM = 4.0
"""An event can be classified only if its jump is this many local noises."""


def find_changes(
    time: np.ndarray,
    values: np.ndarray,
    sigmas: float = CHANGE_SIGMAS,
    window_s: float = 30.0,
) -> tuple[list[int], float]:
    """Instants where the level changes, quickly or gradually.

    Returns the indices and the threshold in microvolts. The threshold must
    be returned and shown: "an event beyond six sigmas" alone says nothing,
    because six sigmas may be half a microvolt or fifty, and that decides
    between "the specimen is silent" and "the detector is blind".
    """
    step = median_step(time)
    variation, threshold = window_variation(
        values, step, window_s=window_s, sigmas=sigmas
    )
    if len(variation) == 0:
        return [], float("nan")
    threshold_uv = float(threshold[0])
    above = np.abs(variation) > threshold
    indices = np.flatnonzero(above & np.isfinite(variation))
    if len(indices) == 0:
        return [], threshold_uv
    # a gradual change lights many samples in a row: the point of greatest
    # variation of each group is kept, not all of them
    groups = _groups(indices, max(3, int(60.0 / step)))
    found = [int(g[int(np.argmax(np.abs(variation[g])))]) for g in groups]
    return found, threshold_uv


def measure_change(
    time: np.ndarray, values: np.ndarray, index: int, step: float
) -> dict[str, Any] | None:
    """The measures that decide the nature of an event; None if it cannot be measured.

    The baseline is extrapolated, not held fixed: a drying specimen drifts by
    hundreds of microvolts an hour, as much as the events, and against a
    fixed level every event would seem "not to return" only because the
    signal slides by itself. A line is fitted on the stretch before the
    event and prolonged after it; the return is measured against where the
    signal would have gone without the event.

    The duration is measured against the noise, not against half the
    amplitude: with noise comparable to the event, a half-amplitude level is
    crossed again at once and every event seems to last seconds.

    Values are kept at full precision (October rounded them before taking
    medians, which moves a median by less than the rounding step).
    """
    before = int(BEFORE_S / step)
    after = int(AFTER_S / step)
    start = max(0, index - before)
    end = min(len(values), index + after)
    if index - start < 20 or end - index < 20:
        return None
    t_before = time[start:index]
    y_before = values[start:index]
    good = np.isfinite(y_before)
    if good.sum() < 10:
        return None
    slope, intercept = np.polyfit(t_before[good], y_before[good], 1)

    def expected(t: np.ndarray) -> np.ndarray:
        return np.asarray(slope * t + intercept)

    residual = y_before[good] - expected(t_before[good])
    noise = 1.4826 * np.median(np.abs(residual - np.median(residual)))
    if noise <= 0:
        noise = float(np.std(residual)) or 1e-9
    t_after = time[index + 1 : end]
    y_after = values[index + 1 : end] - expected(t_after)  # drift removed
    if len(y_after) < 10:
        return None
    width = max(3, int(20.0 / step))
    at_once = float(np.median(y_after[:width]))
    at_end = float(np.median(y_after[-width:]))
    # the return means something only if the initial jump exceeds the noise:
    # otherwise it divides by a number close to zero
    classifiable = bool(abs(at_once) >= RATIO_MINIMUM * noise)
    back = (1.0 - at_end / at_once) if classifiable else float("nan")
    level = 2.0 * noise * np.sign(at_once)
    beyond = (y_after > level) if at_once > 0 else (y_after < level)
    # the noise may dip below the level for short stretches
    tolerance = max(2, int(10.0 / step))
    duration, below = 0.0, 0
    for value in beyond:
        if value:
            duration += step * (below + 1)
            below = 0
        else:
            below += 1
            if below > tolerance:
                break
    return {
        "index": int(index),
        "t_s": float(time[index]),
        "amplitude_uv": abs(at_once),
        "signed_uv": at_once,
        "local_noise_uv": float(noise),
        "ratio_to_noise": abs(at_once) / float(noise),
        "trend_uv_per_h": float(slope) * 3600,
        "return_fraction": float(back) if classifiable else None,
        "duration_s": duration,
        "classifiable": classifiable,
        "returns": bool(back >= RETURN_MINIMUM) if classifiable else None,
    }


def scan_scales(
    time: np.ndarray,
    values: np.ndarray,
    sigmas: float = CHANGE_SIGMAS,
    scales: tuple[float, ...] = SCALES,
) -> list[dict[str, Any]]:
    """The change detector at every window length: sigma, threshold, events.

    The detector is tuned to a duration: it compares two adjacent windows
    and sees well only the events that last as long as the window. Not
    knowing how long the events last, every scale is tried.
    """
    step = median_step(time)
    hours = float(time[-1] / 3600)
    rows: list[dict[str, Any]] = []
    for scale in scales:
        if scale / step < 3 or len(values) < 4 * (scale / step):
            continue
        found, threshold = find_changes(time, values, sigmas, window_s=scale)
        if not np.isfinite(threshold):
            continue
        rows.append(
            {
                "window_s": float(scale),
                "sigma_uv": float(threshold / sigmas),
                "threshold_uv": float(threshold),
                "events": len(found),
                "events_per_hour": len(found) / hours,
            }
        )
    return rows


def recommend_window(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The window the scan suggests, and whether the suggestion is weak.

    The credible scales are those up to the minimum of sigma: averaging, the
    sigma falls while noise dominates and rises again when drift does; up to
    the minimum the threshold is made of noise and its counts are honest,
    beyond it the threshold is made of drift and its zeros say nothing.
    Among them wins the one with most events. (A first rule took the scales
    within 1.5 times the minimum sigma: on white noise the minimum falls on
    the long windows and that rule threw away the short ones, where pulses
    show; on a test with seven injected pulses it suggested none.)

    A suggestion is weak when counts are small: between 6 and 3 events the
    difference is within the Poisson fluctuation (the square root of the
    sum), and "the scale with most events" becomes "the lucky scale".

    The minimum is sought on sigma rounded to the nanovolt, as October did.
    """
    chosen: dict[str, Any] | None = None
    weak, second = False, 0
    if rows:
        lowest = min(range(len(rows)), key=lambda i: round(rows[i]["sigma_uv"], 3))
        good = [r for r in rows[: lowest + 1] if r["events"] > 0]
        if good:
            chosen = max(good, key=lambda r: r["events"])
            second = max((r["events"] for r in good if r is not chosen), default=0)
            weak = (
                chosen["events"] < 10
                or abs(chosen["events"] - second) <= (chosen["events"] + second) ** 0.5
            )
    return {
        "window_s": None if chosen is None else chosen["window_s"],
        "events": None if chosen is None else chosen["events"],
        "runner_up_events": second if chosen is not None else None,
        "weak": bool(weak),
    }


# ------------------------------------------------------- short pulses --

PULSE_SIGMAS = 8.0
"""A pulse stands out of the local baseline by this many robust sigmas: high
on purpose, it looks for the anomalies that spoil every other statistic."""

BASELINE_S = 11.0
"""The local baseline: a rolling median over this time, much longer than a
pulse and much shorter than the drift."""

PULSE_MAX_S = 2.0
"""Beyond this duration it is no longer an instrumental pulse."""

SEPARATION_S = 3.0
"""Two crossings closer than this belong to the same pulse."""

LOCAL_S = 600.0
"""With a local threshold, the dispersion is measured over this time around
each point: much more than a pulse, much less than a drift episode."""


def _baseline(values: np.ndarray, step: float, baseline_s: float) -> np.ndarray:
    import pandas as pd

    width = max(3, int(baseline_s / step))
    return np.asarray(
        pd.Series(values).rolling(width, center=True, min_periods=1).median()
    )


def find_pulses(
    time: np.ndarray,
    values: np.ndarray,
    sigmas: float = PULSE_SIGMAS,
    baseline_s: float = BASELINE_S,
    local: bool = False,
    threshold_uv: float | None = None,
) -> tuple[list[dict[str, Any]], float, float]:
    """Isolated pulses against the local baseline.

    The baseline is a rolling median, not a constant: the specimen's slow
    drift would drown any fixed threshold. The dispersion is measured on the
    residual after the baseline, with the median absolute deviation: pulses
    are rare, so they do not inflate it.

    A threshold for the whole recording counts more "pulses" where the
    baseline is restless, because there the residual is larger and noise
    crosses it by itself: on a synthetic with sixty pulses injected at any
    instant inside an episodic drift it found 221, associated with the drift
    at p = 0.0002. With ``local`` the threshold follows the dispersion of the
    ten minutes around each point and the sensitivity stays the same
    everywhere; the scale returned is then the typical one used.

    ``threshold_uv`` imposes the same amplitude everywhere instead (not an
    October option of this function: October imposed one only to clean).

    Returns:
        The pulses (``index``, ``first``, ``last``, ``hour``, ``amplitude``
        signed, ``duration_s`` above half the peak, ``sigmas``), the scale
        (µV) and the step (s).
    """
    import pandas as pd

    step = median_step(time)
    width = max(3, int(baseline_s / step))
    series = pd.Series(values)
    base = series.rolling(width, center=True, min_periods=1).median()
    residual = (series - base).to_numpy()
    finite = residual[np.isfinite(residual)]
    if len(finite) < 100:
        return [], float("nan"), step
    scale = 1.4826 * float(np.median(np.abs(finite - np.median(finite))))
    if scale <= 0:
        return [], float("nan"), step
    limit: Any
    if threshold_uv is not None:
        limit = float(threshold_uv)
    elif local:
        wide = max(5, int(LOCAL_S / step))
        point_scale = (
            1.4826
            * pd.Series(np.abs(residual))
            .rolling(wide, center=True, min_periods=wide // 4)
            .median()
            .to_numpy()
        )
        point_scale[~np.isfinite(point_scale) | (point_scale <= 0)] = scale
        limit = sigmas * point_scale
        scale = float(np.median(point_scale))
    else:
        limit = sigmas * scale
    above = np.flatnonzero(np.abs(residual) > limit)
    if not len(above):
        return [], scale, step
    pulses = []
    for group in _groups(above, max(2, int(SEPARATION_S / step))):
        peak = int(group[int(np.argmax(np.abs(residual[group])))])
        amplitude = float(residual[peak])
        half = abs(amplitude) / 2.0
        a = b = peak
        while a > 0 and abs(residual[a - 1]) > half:
            a -= 1
        while b < len(residual) - 1 and abs(residual[b + 1]) > half:
            b += 1
        pulses.append(
            {
                "index": peak,
                "first": a,
                "last": b,
                "hour": float(time[peak] / 3600.0),
                "amplitude": amplitude,
                "duration_s": (b - a + 1) * step,
                "sigmas": abs(amplitude) / scale,
            }
        )
    return pulses, scale, step


def replace_pulses(
    time: np.ndarray,
    values: np.ndarray,
    sigmas: float = PULSE_SIGMAS,
    threshold_uv: float | None = None,
) -> tuple[np.ndarray, np.ndarray, float]:
    """The values with pulses replaced by the local baseline.

    Samples are not deleted: time would go with them, and every analysis
    that relies on a regular step would suffer. The value is replaced by the
    local median, what the signal would have been without the pulse. Only
    what is needed is replaced: the samples beyond the threshold, widened by
    two on each side for the pulse's flanks (widening by three seconds
    touched 0.47% of the samples to replace some thirty truly anomalous).

    Returns:
        The cleaned values, which samples were replaced, and the limit (µV).
        Nothing is replaced if no pulse is found.
    """
    pulses, scale, step = find_pulses(time, values, sigmas)
    replaced = np.zeros(len(values), dtype=bool)
    if not pulses:
        return values.copy(), replaced, float("nan")
    base = _baseline(values, step, BASELINE_S)
    import pandas as pd

    residual = (pd.Series(values) - pd.Series(base)).to_numpy()
    limit = threshold_uv if threshold_uv else sigmas * scale
    above = np.abs(residual) > limit
    replaced = above.copy()
    for k in (1, 2):
        replaced[k:] |= above[:-k]
        replaced[:-k] |= above[k:]
    cleaned = values.copy()
    cleaned[replaced] = base[replaced]
    return cleaned, replaced, float(limit)


# -------------------------------------------------------- slow events --

SLOW_WINDOW_S = 60.0
"""The time scale of the slow pass."""


def find_slow_events(
    time: np.ndarray,
    values: np.ndarray,
    sigmas: float = PULSE_SIGMAS,
    window_s: float = SLOW_WINDOW_S,
) -> tuple[list[dict[str, Any]], float]:
    """Events at the minute's scale, with the adjacent-window detector.

    A residual against its own rolling median cannot see what lasts as long
    as the median's window: with an 11 s base an event rising in a minute is
    flattened, and with a 120 s base the median starts following it. On a
    synthetic with twenty known 25 µV events both found none; comparing the
    medians of two adjacent windows found all thirty of another test.

    Returns:
        The events (``index``, ``first``, ``last``, ``hour``, ``amplitude``,
        ``duration_s`` of the run above threshold, ``sigmas``) and the scale
        (the threshold divided by ``sigmas``).
    """
    step = median_step(time)
    variation, threshold = window_variation(
        values, step, window_s=window_s, sigmas=sigmas
    )
    if not len(variation):
        return [], float("nan")
    scale = float(threshold[0]) / sigmas
    above = np.flatnonzero(np.abs(variation) > threshold)
    if not len(above):
        return [], scale
    events = []
    for group in _groups(above, max(2, int(window_s / step))):
        peak = int(group[int(np.argmax(np.abs(variation[group])))])
        events.append(
            {
                "index": peak,
                "first": int(group[0]),
                "last": int(group[-1]),
                "hour": float(time[peak] / 3600.0),
                "amplitude": float(variation[peak]),
                "duration_s": (group[-1] - group[0] + 1) * step,
                "sigmas": abs(variation[peak]) / scale,
            }
        )
    return events, scale


# ------------------------------------------------------------- rates --


def compare_rates(
    n_a: int, hours_a: float, n_b: int, hours_b: float
) -> dict[str, Any] | None:
    """Does A have more events than B, for the time each was recorded?

    If the rate is the same, the number falling in A, given the total,
    follows a binomial with probability A's share of the time: the exact test
    for two Poisson counts with different exposures. The excess is the ratio
    of the rates, not of observed over expected: that one is always pulled
    towards one, because the expected already holds half the observed (on a
    synthetic with three times the pulses it gave 1.52 instead of 3).

    Returns:
        ``observed``, ``expected``, ``rate_a``, ``rate_b`` (per hour),
        ``excess`` and the one-sided ``p``; None with no event at all.
    """
    from scipy.stats import binomtest

    total = n_a + n_b
    if total == 0:
        return None
    share = hours_a / (hours_a + hours_b)
    outcome = binomtest(n_a, total, share, alternative="greater")
    rate_a = n_a / hours_a if hours_a > 0 else float("nan")
    rate_b = n_b / hours_b if hours_b > 0 else float("nan")
    return {
        "observed": n_a,
        "expected": float(total * share),
        "rate_a": rate_a,
        "rate_b": rate_b,
        "excess": rate_a / rate_b if rate_b > 0 else float("inf"),
        "p": float(outcome.pvalue),
    }


def common_amplitude_rows(
    amplitudes_a: np.ndarray,
    threshold_a: float,
    hours_a: float,
    amplitudes_b: np.ndarray,
    threshold_b: float,
    hours_b: float,
) -> list[tuple[float, int, int, dict[str, Any] | None]]:
    """Counts above the same amplitudes in both, not above the same sigmas.

    Comparing at sigmas reversed a conclusion: each recording was searched at
    eight times its own noise, and the specimen's noise was twenty-five times
    the instrument's, so the two thresholds were 4.75 and 0.19 µV, two sieves
    with different meshes. The result, 20 pulses against 219 and "no excess,
    they are artefacts", was wrong: the instrument's 219 were all between
    0.2 and 0.6 µV, the specimen's 20 between 5 and 100.

    The amplitudes go from the lowest both passes could see (the larger of
    the two thresholds) to the largest observed, in five logarithmic steps
    rounded to the hundredth of a microvolt.

    Returns:
        Rows of (amplitude, count in A, count in B, :func:`compare_rates`).
    """
    a = np.abs(np.asarray(amplitudes_a, dtype=float))
    b = np.abs(np.asarray(amplitudes_b, dtype=float))
    every = np.concatenate([a, b]) if (len(a) or len(b)) else np.array([])
    if not len(every):
        return []
    lowest = max(threshold_a, threshold_b)
    highest = every.max()
    if not np.isfinite(lowest) or lowest <= 0 or highest <= lowest:
        return []
    levels = np.unique(np.round(np.logspace(np.log10(lowest), np.log10(highest), 5), 2))
    rows = []
    for level in levels:
        na = int(np.sum(a >= level))
        nb = int(np.sum(b >= level))
        rows.append((float(level), na, nb, compare_rates(na, hours_a, nb, hours_b)))
    return rows


# --------------------------------------------------- control coupling --

LEVEL_FACTOR = 5.0
"""A coupled control's deviation is within this factor of the specimen's."""

SLOPE_DIFFERENCE = 0.3
"""A coupled control's Allan slope is within this of the specimen's."""


def characterise(time: np.ndarray, values: np.ndarray) -> dict[str, float]:
    """Deviation of the signal, noise at 10 s and 60 s, Allan slope from 30 s."""
    from mycelia_sdk.methods import loglog_slope

    curve = noise_curve(time, values)
    long = {k: v for k, v in curve.items() if k >= 30}
    return {
        "deviation": float(np.std(values - np.median(values))),
        "allan_10": curve.get(10.0, np.nan),
        "allan_60": curve.get(60.0, np.nan),
        "slope": loglog_slope(long) if len(long) >= 3 else np.nan,
    }


def coupling(a: dict[str, float], b: dict[str, float]) -> dict[str, Any]:
    """Is control ``b`` coupled to case ``a``?

    Two criteria, declared before looking: the overall level within a factor
    of five, and the Allan slope within 0.3. The first says it is the same
    order of phenomenon, the second the same *kind* of process. A control
    that fails the second is not a stricter control: it is something else.
    (One was judged valid on its dispersion at eleven seconds, which matched;
    but an 11 s rolling median is a high-pass filter, and it hid exactly the
    difference.)
    """
    level = b["deviation"] / a["deviation"]
    difference = abs(b["slope"] - a["slope"])
    ok_level = 1 / LEVEL_FACTOR <= level <= LEVEL_FACTOR
    ok_kind = difference <= SLOPE_DIFFERENCE
    return {
        "level": level,
        "slope_difference": difference,
        "level_ok": bool(ok_level),
        "kind_ok": bool(ok_kind),
        "coupled": bool(ok_level and ok_kind),
    }


# ----------------------------------------------------------- polarity --

MINIMUM_EVENTS = 8
"""Fewer events than this are too few for a polarity, drift or duration test."""


def polarity_test(amplitudes: np.ndarray) -> dict[str, Any] | None:
    """Do the pulses have a preferred direction? Two-sided binomial against one half.

    A degrading contact pushes nearly always the same way; a symmetric
    process does not. None with fewer than :data:`MINIMUM_EVENTS`.
    """
    from scipy.stats import binomtest

    amplitudes = np.asarray(amplitudes, dtype=float)
    if len(amplitudes) < MINIMUM_EVENTS:
        return None
    positive = int(sum(1 for x in amplitudes if x > 0))
    outcome = binomtest(positive, len(amplitudes), 0.5)
    return {
        "positive": positive,
        "n": len(amplitudes),
        "share": positive / len(amplitudes),
        "p": float(outcome.pvalue),
    }


def common_band(
    amplitudes_a: np.ndarray, amplitudes_b: np.ndarray, share: float = 0.8
) -> tuple[float, float] | None:
    """The amplitude range where both populations live.

    Polarity and duration may depend on amplitude: if one population is
    larger, a difference between them could be only that. Within the same
    band that possibility is excluded. From the larger of the two minima to
    the smaller of the two ``share`` quantiles; None if empty.
    """
    a = np.abs(np.asarray(amplitudes_a, dtype=float))
    b = np.abs(np.asarray(amplitudes_b, dtype=float))
    if not len(a) or not len(b):
        return None
    low = max(a.min(), b.min())
    high = min(np.quantile(a, share), np.quantile(b, share))
    return (float(low), float(high)) if high > low else None


def in_band(amplitudes: np.ndarray, band: tuple[float, float] | None) -> np.ndarray:
    """Which amplitudes fall within the band (all of them with no band)."""
    amplitudes = np.asarray(amplitudes, dtype=float)
    if band is None:
        return np.ones(len(amplitudes), dtype=bool)
    low, high = band
    return np.asarray((low <= np.abs(amplitudes)) & (np.abs(amplitudes) <= high))


def compare_polarity(
    amplitudes_a: np.ndarray,
    amplitudes_b: np.ndarray,
    band: tuple[float, float] | None = None,
) -> dict[str, Any] | None:
    """Do the two populations have the same direction? Fisher's exact test.

    The comparison against one half is not enough: October found the
    specimen at 72% positive with p = 0.10 (eighteen events, not
    significant) and the control at 13% with p < 1e-5, which reads as if only
    one had a direction. The question was whether the two populations are
    the same thing, and the direct comparison of 13/18 with 23/182 gave
    p = 1.2e-07. None with fewer than five events on either side.
    """
    from scipy.stats import fisher_exact

    a = np.asarray(amplitudes_a, dtype=float)
    b = np.asarray(amplitudes_b, dtype=float)
    a, b = a[in_band(a, band)], b[in_band(b, band)]
    if len(a) < 5 or len(b) < 5:
        return None
    pa = int(sum(1 for x in a if x > 0))
    pb = int(sum(1 for x in b if x > 0))
    _, p = fisher_exact([[pa, len(a) - pa], [pb, len(b) - pb]])
    return {
        "positive_a": pa,
        "n_a": len(a),
        "positive_b": pb,
        "n_b": len(b),
        "p": float(p),
    }


def compare_durations(
    durations_a: np.ndarray, durations_b: np.ndarray
) -> dict[str, Any] | None:
    """Do the two populations last alike? Two-sided Mann-Whitney.

    None with fewer than :data:`MINIMUM_EVENTS` on either side.
    """
    from scipy.stats import mannwhitneyu

    a = np.asarray(durations_a, dtype=float)
    b = np.asarray(durations_b, dtype=float)
    if len(a) < MINIMUM_EVENTS or len(b) < MINIMUM_EVENTS:
        return None
    outcome = mannwhitneyu(a, b, alternative="two-sided")
    return {
        "median_a": float(np.median(a)),
        "median_b": float(np.median(b)),
        "n_a": len(a),
        "n_b": len(b),
        "p": float(outcome.pvalue),
    }


# -------------------------------------------------------------- drift --

DRIFT_WINDOW_S = 300.0
"""How far on each side of an instant the baseline's drift is measured."""

DRIFT_EXCLUSION_S = 10.0
"""The seconds right around the instant are left out: the pulse is there,
and it would create the drift being measured."""

DRAWS = 4000
"""Random sets of instants drawn for the drift test."""

NEGLIGIBLE_DRIFT_UV_H = 1.0
"""Under a microvolt an hour there is no drift to follow."""


def local_drift(base: np.ndarray, indices: Any, step: float) -> np.ndarray:
    """How fast the baseline slides around each instant, in µV/h.

    The medians of the two stretches beside the instant are compared,
    skipping the seconds right around it.
    """
    width = int(DRIFT_WINDOW_S / step)
    gap = int(DRIFT_EXCLUSION_S / step)
    found = []
    for i in indices:
        a0, a1 = i - width - gap, i - gap
        b0, b1 = i + gap, i + width + gap
        if a0 < 0 or b1 >= len(base):
            continue
        before = np.median(base[a0:a1])
        after = np.median(base[b0:b1])
        hours = (DRIFT_WINDOW_S + DRIFT_EXCLUSION_S) / 3600.0
        found.append(abs(after - before) / hours)
    return np.array(found)


def drift_test(
    time: np.ndarray,
    values: np.ndarray,
    indices: list[int],
    seed: int = 0,
    draws: int = DRAWS,
) -> tuple[dict[str, Any] | None, str]:
    """Do the pulses fall where the baseline is sliding?

    If a pulse is a jolt of the contact, it comes when the contact is
    moving. Null hypothesis: pulses fall at any instant of the recording;
    as many instants are drawn, ``draws`` times, and the median drift
    compared. A negligible drift cannot explain anything: in a shorted input
    the baseline moves by fractions of a nanovolt an hour, and the test gave
    p = 0.00025 on a ratio between two numbers practically zero.

    Returns:
        ``observed``, ``expected``, ``ratio`` and the one-sided ``p``, with
        an empty reason; or None and the reason the test does not apply.
    """
    if len(indices) < MINIMUM_EVENTS:
        return None, "too few pulses"
    step = median_step(time)
    base = _baseline(values, step, BASELINE_S)
    real = local_drift(base, indices, step)
    if len(real) < 5:
        return None, "pulses too close to the edges"
    observed = float(np.median(real))
    rng = np.random.default_rng(seed)
    margin = int((DRIFT_WINDOW_S + DRIFT_EXCLUSION_S) / step) + 1
    possible = np.arange(margin, len(values) - margin)
    fake = np.empty(draws)
    for k in range(draws):
        chosen = rng.choice(possible, size=len(real), replace=False)
        d = local_drift(base, chosen, step)
        fake[k] = float(np.median(d)) if len(d) else np.nan
    fake = fake[np.isfinite(fake)]
    if not len(fake):
        return None, "no instant to compare with"
    p = float((np.sum(fake >= observed) + 1) / (len(fake) + 1))
    expected = float(np.median(fake))
    if expected < NEGLIGIBLE_DRIFT_UV_H:
        return None, f"negligible drift ({expected:.3f} uV/h)"
    return {
        "observed": observed,
        "expected": expected,
        "ratio": observed / expected if expected else np.nan,
        "p": p,
    }, ""
