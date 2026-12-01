"""Null distributions and corrections shared by the nodes that test (NumPy only).

A series of plants and fungi is autocorrelated: neighbouring values are
alike, so a correlation, a count or a variance explained by any model looks
significant far more often than it is. The surrogates here keep a series'
power spectrum (its autocorrelation, its daily cycle) and destroy only its
alignment with anything else; the p values are empirical and never zero;
many tests are corrected together.
"""

from __future__ import annotations

import numpy as np


def runs_of(finite: np.ndarray) -> list[np.ndarray]:
    """The indices of each run of consecutive true values, in order."""
    finite = np.asarray(finite, dtype=bool)
    if not finite.any():
        return []
    edges = np.flatnonzero(np.diff(finite.astype(np.int8)) != 0) + 1
    pieces = np.split(np.arange(len(finite)), edges)
    return [p for p in pieces if finite[p[0]]]


def phase_randomised(
    values: np.ndarray, pieces: list[np.ndarray], rng: np.random.Generator
) -> np.ndarray:
    """A surrogate with each piece's power spectrum and random phases.

    Each piece (a segment, a run of values with no gap) is randomised on its
    own: a gap is never treated as continuous. Pieces shorter than four
    values are left as they are.
    """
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


def empirical_p(observed: float, null: np.ndarray) -> float:
    """(#{null ≥ observed} + 1) / (N + 1): never zero (Phipson and Smyth 2010)."""
    null = np.asarray(null, dtype=float)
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


__all__ = ["benjamini_hochberg", "empirical_p", "phase_randomised", "runs_of"]
