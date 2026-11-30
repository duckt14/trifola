"""What the band nodes share: filters by segment, robust sigma, events, nulls.

Every operation works segment by segment and never across a gap: a filter
run across a gap rings at its edges, and an event cannot begin in one
segment and end in the next.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import signal

from mycelia_sdk.filters import robust_sigma

PRESETS: dict[str, dict[str, float]] = {
    "custom": {},
    "S. commune, fast (Adamatzky 2023)": {
        "f_low_hz": 1 / 300.0,
        "f_high_hz": 0.1,
        "min_duration_s": 10.0,
        "max_duration_s": 150.0,
        "refractory_s": 5.0,
        "sigma_block_s": 600.0,
    },
    "S. commune, slow (Adamatzky 2023)": {
        "f_low_hz": 1 / 7200.0,
        "f_high_hz": 1 / 120.0,
        "min_duration_s": 120.0,
        "max_duration_s": 3600.0,
        "refractory_s": 300.0,
        "sigma_block_s": 3600.0,
    },
    "S. commune, very slow (Adamatzky 2023)": {
        "f_low_hz": 1 / 86400.0,
        "f_high_hz": 1 / 1800.0,
        "min_duration_s": 1800.0,
        "max_duration_s": 14400.0,
        "refractory_s": 3600.0,
        "sigma_block_s": 21600.0,
    },
}
"""Bands documented with their source. *S. commune*: Adamatzky A. and others
(2023), three families of oscillation (about half a minute, ten minutes,
hours), with the duration limits, refractory times and noise blocks the
monitoring station's detector (v5) settled on."""

PRESET_FILLS: dict[str, dict[str, float]] = {k: v for k, v in PRESETS.items() if v}
"""What each preset fills; a node's literal declaration repeats it (a test
checks that they agree)."""


@dataclass(frozen=True)
class Band:
    """A frequency band and the limits derived from it."""

    f_low: float
    f_high: float
    min_duration_s: float
    max_duration_s: float
    refractory_s: float
    sigma_block_s: float

    @classmethod
    def from_params(cls, params: dict[str, float]) -> Band:
        """A band from node parameters; zero limits are derived from the band.

        The shortest duration is the shortest period (shorter is a ripple of
        the filter), the longest half the longest period (the width is
        measured at half height), the refractory time half the shortest
        period, the noise block the longer of half the longest period and
        twenty shortest periods.
        """
        low, high = float(params["f_low_hz"]), float(params["f_high_hz"])
        if not 0 < low < high:
            raise ValueError(f"the band {low:g}-{high:g} Hz is not a band")
        return cls(
            low,
            high,
            params.get("min_duration_s") or 1 / high,
            params.get("max_duration_s") or 0.5 / low,
            params.get("refractory_s") or 0.5 / high,
            params.get("sigma_block_s") or max(0.5 / low, 20 / high),
        )


def effective_low(band: Band, longest_s: float, periods: float) -> tuple[float, bool]:
    """The band's low edge, raised so ``periods`` of it fit in the longest stretch.

    Returns the edge and whether the band is underdetermined: when even the
    raised edge leaves less than an octave below the high edge, the band's
    slowest oscillations cannot be estimated from these data.
    """
    needed = periods / longest_s if longest_s > 0 else np.inf
    low = max(band.f_low, needed)
    return low, low >= band.f_high * 0.5


def band_sigma(filtered: np.ndarray, rate: float, block_s: float) -> float:
    """The noise of a band-limited signal: the median of block sigmas.

    Measured directly on the band signal (differences of successive samples
    underestimate it by orders of magnitude on narrow bands), in blocks so
    that rare large events do not inflate it.
    """
    usable = filtered[np.isfinite(filtered)]
    block = int(block_s * rate)
    if block < 20 or len(usable) < 3 * block:
        return robust_sigma(usable)
    estimates = [
        robust_sigma(usable[s : s + block])
        for s in range(0, len(usable) - block + 1, block)
    ]
    good = [e for e in estimates if np.isfinite(e) and e > 0]
    return float(np.median(good)) if len(good) >= 3 else robust_sigma(usable)


def detect(
    filtered: np.ndarray,
    rate: float,
    sigma: float,
    band: Band,
    k: float,
    pieces: list[np.ndarray],
    relative_height: float = 0.5,
) -> list[dict[str, Any]]:
    """Events beyond ``k`` sigmas of prominence, both polarities, by segment."""
    if not np.isfinite(sigma) or sigma <= 0:
        return []
    threshold = k * sigma
    distance = max(1, int(band.refractory_s * rate))
    found: list[dict[str, Any]] = []
    for piece in pieces:
        y_all = filtered[piece]
        if not np.isfinite(y_all).all() or len(y_all) < 3:
            continue
        for polarity in (1, -1):
            y = y_all * polarity
            peaks, _ = signal.find_peaks(y, prominence=threshold, distance=distance)
            if not len(peaks):
                continue
            prominences, left, right = signal.peak_prominences(y, peaks)
            _, _, left_ips, right_ips = signal.peak_widths(
                y,
                peaks,
                rel_height=relative_height,
                prominence_data=(prominences, left, right),
            )
            for i, peak in enumerate(peaks):
                start, stop = int(np.floor(left_ips[i])), int(np.ceil(right_ips[i]))
                stop = min(stop, len(y) - 1)
                if stop <= start:
                    continue
                duration = (stop - start) / rate
                if not band.min_duration_s <= duration <= band.max_duration_s:
                    continue
                found.append(
                    {
                        "start": int(piece[start]),
                        "peak": int(piece[peak]),
                        "stop": int(piece[stop]),
                        "duration_s": duration,
                        "prominence": float(prominences[i]),
                        "polarity": polarity,
                        "symmetry": float((peak - start) / max(stop - start, 1)),
                        "snr": float(prominences[i] / sigma),
                    }
                )
    kept: list[dict[str, Any]] = []
    for event in sorted(found, key=lambda e: -e["prominence"]):
        if all(abs(event["peak"] - other["peak"]) >= distance for other in kept):
            kept.append(event)
    return sorted(kept, key=lambda e: e["peak"])


def phase_randomised(
    values: np.ndarray, pieces: list[np.ndarray], rng: np.random.Generator
) -> np.ndarray:
    """A surrogate with each segment's power spectrum and random phases."""
    out = np.array(values, dtype=float)
    for piece in pieces:
        x = values[piece]
        if len(x) < 4:
            continue
        spectrum = np.fft.rfft(x)
        phases = rng.uniform(0, 2 * np.pi, len(spectrum))
        phases[0] = np.angle(spectrum[0])
        if len(x) % 2 == 0:
            phases[-1] = np.angle(spectrum[-1])
        out[piece] = np.fft.irfft(np.abs(spectrum) * np.exp(1j * phases), n=len(x))
    return out


def empirical_p(observed: int, null: np.ndarray) -> float:
    """(#{null ≥ observed} + 1) / (N + 1): never zero (Phipson and Smyth 2010)."""
    return float((np.sum(null >= observed) + 1.0) / (len(null) + 1.0))


def benjamini_hochberg(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg adjusted p values, in the order given."""
    p = np.asarray(p, dtype=float)
    n = len(p)
    if n == 0:
        return p
    order = np.argsort(p)
    ranked = p[order] * n / (np.arange(n) + 1)
    adjusted = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.clip(adjusted, 0, 1)
    return out
