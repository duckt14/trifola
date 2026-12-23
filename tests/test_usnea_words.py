# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The configuration word and the quality flags (format, 6.1 and 6.4)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from support.usnea import covers
from trifola.core.usnea.words import (
    FILTERS,
    KNOWN_QUALITY_BITS,
    NOMINAL_RATES_SPS,
    Quality,
    decode,
    full_scale_uv,
    microvolts,
)


@covers("6.4-word")
def test_the_example_of_the_format() -> None:
    # "la parola 804 (0x324): guadagno 16; 20 campioni al secondo; chopper
    # spento; filtro SINC4" (format, section 5).
    word = decode(804)
    assert (
        word.gain,
        word.nominal_rate_sps,
        word.chopper,
        word.filter,
        word.noise_test,
    ) == (16, 20.0, False, "SINC4", False)
    assert word.problems == []


@covers("6.4-word")
@pytest.mark.parametrize("code", range(9))
def test_every_rate_code(code: int) -> None:
    assert decode(code << 3).nominal_rate_sps == NOMINAL_RATES_SPS[code]


@covers("6.4-word")
@pytest.mark.parametrize(
    ("code", "gain"), [(0, 1), (1, 2), (2, 4), (3, 8), (4, 16), (5, 32)]
)
def test_every_gain_code(code: int, gain: int) -> None:
    assert decode(code).gain == gain


@covers("6.4-word")
@pytest.mark.parametrize("code", range(5))
def test_every_filter_code(code: int) -> None:
    assert decode(code << 8).filter == FILTERS[code]


@covers("6.4-word")
def test_chopper_and_noise_test_bits() -> None:
    assert decode(1 << 7).chopper and not decode(0).chopper
    assert decode(1 << 11).noise_test and not decode(0).noise_test


@covers("6.4-word-invalid")
@pytest.mark.parametrize(
    ("word", "problem"),
    [
        (6, "gain 64"),
        (9 << 3, "rate code 9"),
        (5 << 8, "filter"),
        (1 << 12, "reserved"),
    ],
)
def test_undefined_codes_are_problems_not_errors(word: int, problem: str) -> None:
    assert any(problem in p for p in decode(word).problems)


@pytest.mark.parametrize("word", [-1, 65536])
def test_words_outside_16_bits_are_refused(word: int) -> None:
    with pytest.raises(ValueError, match="out of range"):
        decode(word)


@given(st.integers(0, 0xFFFF))
def test_decoding_is_total_on_16_bits(word: int) -> None:
    decoded = decode(word)
    assert decoded.word == word and decoded.reserved == word >> 12


@covers("6.1-value-from-code")
def test_the_conversion_formula() -> None:
    assert microvolts(2**31, 1) == pytest.approx(2.5e6)
    assert microvolts(-(2**31), 16) == pytest.approx(-2.5e6 / 16)
    assert full_scale_uv(16) == pytest.approx(156_250.0)


def test_the_quality_bits_are_those_of_the_format() -> None:
    assert [int(q) for q in Quality] == [1, 2, 4, 8, 16, 32, 64]
    assert KNOWN_QUALITY_BITS == 127
