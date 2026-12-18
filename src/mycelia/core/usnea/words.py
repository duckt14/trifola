# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The configuration word and the quality flags of a USNEA sample.

Both are bit fields written by the node and copied as they are into every
row of a samples file (format, sections 6.1 and 6.4). This module is the only
place where their bits are given meaning.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntFlag

FULL_SCALE_V = 2.5
"""ADS1262 reference voltage used by the format's conversion formula."""

NOMINAL_RATES_SPS: tuple[float, ...] = (
    2.5,
    5.0,
    10.0,
    16.6,
    20.0,
    50.0,
    60.0,
    100.0,
    400.0,
)
"""Nominal sample rate for each rate code 0-8 (format, section 6.4)."""

FILTERS: tuple[str, ...] = ("SINC1", "SINC2", "SINC3", "SINC4", "FIR")
"""Digital filter for each filter code 0-4 (format, section 6.4)."""

SUPPORTED_GAINS: frozenset[int] = frozenset({1, 2, 4, 8, 16, 32})
"""Gains the format lists. Codes 6 and 7 decode to 64 and 128, not listed."""


@dataclass(frozen=True, slots=True)
class ConfigWord:
    """A decoded configuration word.

    Attributes:
        word: The raw 16-bit value.
        gain: Amplifier gain, ``2 ** code``.
        rate_code: The raw rate code (bits 3-6).
        nominal_rate_sps: Nominal rate for the code, or ``None`` if the code
            is not one the format defines.
        chopper: Whether the chopper was on. The true rate is then about half
            the nominal one.
        filter: The digital filter, or ``None`` for an undefined code.
        noise_test: Whether the input was shorted for a noise test.
        reserved: Bits 12-15, which the format says are 0.
    """

    word: int
    gain: int
    rate_code: int
    nominal_rate_sps: float | None
    chopper: bool
    filter: str | None
    noise_test: bool
    reserved: int

    @property
    def problems(self) -> list[str]:
        """Ways in which this word departs from the format, in words."""
        found = []
        if self.gain not in SUPPORTED_GAINS:
            found.append(f"gain {self.gain} is not one the format lists")
        if self.nominal_rate_sps is None:
            found.append(f"rate code {self.rate_code} is not defined")
        if self.filter is None:
            found.append("the filter code is not defined")
        if self.reserved:
            found.append("reserved bits 12-15 are not zero")
        return found


def decode(word: int) -> ConfigWord:
    """Decode a configuration word (format, section 6.4).

    Args:
        word: The value of the ``configurazione`` column.

    Returns:
        The decoded fields. Undefined codes decode to ``None`` rather than
        raising: the caller decides how serious that is.

    Raises:
        ValueError: If ``word`` is outside 0-65535.
    """
    if not 0 <= word <= 0xFFFF:
        raise ValueError(f"configuration word out of range: {word}")
    rate_code = (word >> 3) & 0xF
    filter_code = (word >> 8) & 0x7
    return ConfigWord(
        word=word,
        gain=2 ** (word & 0x7),
        rate_code=rate_code,
        nominal_rate_sps=(
            NOMINAL_RATES_SPS[rate_code] if rate_code < len(NOMINAL_RATES_SPS) else None
        ),
        chopper=bool((word >> 7) & 1),
        filter=FILTERS[filter_code] if filter_code < len(FILTERS) else None,
        noise_test=bool((word >> 11) & 1),
        reserved=(word >> 12) & 0xF,
    )


def microvolts(code: int | float, gain: int | float) -> float:
    """The format's conversion: ``code * 2.5 / gain / 2**31 * 1e6``."""
    return float(code) * FULL_SCALE_V / float(gain) / 2**31 * 1e6


def full_scale_uv(gain: int) -> float:
    """The largest magnitude a sample can have at this gain, in microvolts."""
    return FULL_SCALE_V / gain * 1e6


class Quality(IntFlag):
    """The quality flags of a sample (format, section 6.1).

    A minor revision may add bits; unknown bits are kept in the value and
    reported, never dropped.
    """

    CORRUPTED = 1
    """Checksum failed between ADC and ESP32: the code is worthless."""

    SATURATION = 2
    """A PGA alarm was on: the value may be clipped."""

    REFERENCE = 4
    """Low-reference alarm."""

    REDUNDANCY = 8
    """Arrived live with the copy of the previous block."""

    RECOVERED = 16
    """Arrived later, through retransmission on request."""

    NOISE_TEST = 32
    """Input shorted for a noise test: does not measure the organism."""

    NO_RAW = 64
    """Converted session without raw data: code, status and word are empty."""


KNOWN_QUALITY_BITS = int(
    Quality.CORRUPTED
    | Quality.SATURATION
    | Quality.REFERENCE
    | Quality.REDUNDANCY
    | Quality.RECOVERED
    | Quality.NOISE_TEST
    | Quality.NO_RAW
)
"""Every bit this build knows; anything else came from a later revision."""
