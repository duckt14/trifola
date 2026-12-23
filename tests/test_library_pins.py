# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every pin of the library says what it takes or gives (R4.2)."""

from __future__ import annotations

from trifola.cli.commands import LIBRARY
from trifola_sdk.declaration import (
    SUMMARY_KEYS,
    Declaration,
    Pin,
    pin_description,
    read_declaration,
)
from trifola_sdk.types import STANDARD_TYPES, TYPES, type_description, type_title

LONGEST = 200
"""Characters a pin's text may take: it is read in a tooltip."""


def library_pins() -> list[tuple[str, str, Pin, bool]]:
    found = []
    for path in sorted(LIBRARY.glob("*/*.py")):
        if path.name.startswith("_"):
            continue
        declaration = read_declaration(path)
        where = f"{path.parent.name}/{path.stem}"
        for name, pin in declaration.inputs.items():
            found.append((where, f"input {name}", pin, False))
        for name, pin in declaration.outputs.items():
            found.append((where, f"output {name}", pin, True))
    return found


def test_every_pin_says_what_it_carries() -> None:
    silent = [
        f"{where}: {which}"
        for where, which, pin, output in library_pins()
        if not pin_description(pin, output)
    ]
    assert not silent, f"pins without a description: {silent}"


def test_the_texts_read_well() -> None:
    for where, which, pin, output in library_pins():
        text = pin_description(pin, output)
        assert text.endswith("."), f"{where}: {which}: {text!r}"
        assert text[0].isupper(), f"{where}: {which}: {text!r}"
        assert len(text) <= LONGEST, f"{where}: {which}: {len(text)} characters"
        assert "(s)" not in text, f"{where}: {which}: {text!r}"


def test_every_standard_type_has_a_name_and_a_description() -> None:
    for name in STANDARD_TYPES:
        assert name in TYPES, name
        assert type_title(name) and type_description(name).endswith("."), name
    assert type_title("RecordingSet") == "Recording set"
    assert type_title("AllanCurve") == "Allan curve"
    assert type_title("Scalar") == "Number"
    assert type_title("author.WaveShape") == "Wave shape"
    assert type_description("author.WaveShape") == ""


def library_declarations() -> list[tuple[str, Declaration]]:
    return [
        (f"{p.parent.name}/{p.stem}", read_declaration(p))
        for p in sorted(LIBRARY.glob("*/*.py"))
        if not p.name.startswith("_")
    ]


def plain_sentence(text: str, where: str, longest: int) -> None:
    # "k" stands for a count in the answers ("k recurring motifs")
    starts = text[:1].isupper() or text.startswith("k ")
    assert starts and text.endswith((".", "?")), f"{where}: {text!r}"
    assert len(text) <= longest, f"{where}: {len(text)} characters"
    assert "(s)" not in text, f"{where}: {text!r}"


def test_every_node_says_what_when_and_what_you_get() -> None:
    """R4.3: three plain lines per node; the docstring keeps the method."""
    for where, d in library_declarations():
        assert set(d.summary) == set(SUMMARY_KEYS), f"{where}: {d.summary}"
        for key, text in d.summary.items():
            plain_sentence(text, f"{where} {key}", 130)
        assert d.doc.strip(), f"{where}: no method"


def test_every_parameter_says_what_it_decides() -> None:
    for where, d in library_declarations():
        for name, param in d.params.items():
            plain_sentence(param.description, f"{where} {name}", 200)


def test_every_verdict_lists_its_answers() -> None:
    for where, d in library_declarations():
        for name, pin in d.outputs.items():
            if pin.type != "Verdict":
                assert not pin.answers, f"{where} {name}"
                continue
            assert len(pin.answers) >= 2, f"{where} {name}: {pin.answers}"
            for answer, meaning in pin.answers.items():
                plain_sentence(meaning, f"{where} {name} {answer!r}", 200)
