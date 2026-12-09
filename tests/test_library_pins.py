"""Every pin of the library says what it takes or gives (R4.2)."""

from __future__ import annotations

from mycelia.cli.commands import LIBRARY
from mycelia_sdk.declaration import Pin, pin_description, read_declaration
from mycelia_sdk.types import STANDARD_TYPES, TYPES, type_description, type_title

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
