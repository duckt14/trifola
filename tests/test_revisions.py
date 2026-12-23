# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The revision rule of the formats, written once and tested here."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from trifola.core.revisions import (
    KNOWN,
    USNEA_SESSION,
    Readability,
    Revision,
    RevisionError,
    is_readable,
    readability,
)

numbers = st.integers(min_value=0, max_value=10_000)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1.0", Revision(1, 0)), ("0.3", Revision(0, 3)), ("2.15", Revision(2, 15))],
)
def test_parse(text: str, expected: Revision) -> None:
    assert Revision.parse(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "1", "1.", ".1", "1.0.0", "01.0", "1.01", " 1.0", "1.0 ", "a.b", "-1.0"],
)
def test_parse_rejects_malformed(text: str) -> None:
    with pytest.raises(RevisionError):
        Revision.parse(text)


def test_negative_numbers_are_refused() -> None:
    with pytest.raises(RevisionError):
        Revision(-1, 0)


@given(numbers, numbers)
def test_text_round_trip(major: int, minor: int) -> None:
    revision = Revision(major, minor)
    assert Revision.parse(str(revision)) == revision


def test_ordering_is_numeric_not_textual() -> None:
    assert Revision(1, 10) > Revision(1, 9)
    assert Revision(2, 0) > Revision(1, 99)


@pytest.mark.parametrize(
    ("found", "expected"),
    [
        ("1.0", Readability.SAME),
        ("1.3", Readability.NEWER_MINOR),
        ("2.0", Readability.UNKNOWN_MAJOR),
        ("0.9", Readability.UNKNOWN_MAJOR),
    ],
)
def test_readability_against_1_0(found: str, expected: Readability) -> None:
    assert readability(Revision.parse(found), Revision(1, 0)) is expected


def test_older_minor_is_readable() -> None:
    assert readability(Revision(1, 0), Revision(1, 3)) is Readability.OLDER_MINOR


@given(numbers, numbers, numbers, numbers)
def test_readable_exactly_when_majors_match(a: int, b: int, c: int, d: int) -> None:
    assert is_readable(Revision(a, b), Revision(c, d)) is (a == c)


def test_usnea_format_is_revision_1_2() -> None:
    # The reader is written against FORMATO_DATI.md, revision 1.2, and reads
    # 1.0 and 1.1 with the allowances that document lists.
    assert KNOWN["usnea-sessione"] == USNEA_SESSION == Revision(1, 2)
