# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pin types: what may travel along a link (design, section 5).

A link is valid only between pins of the same type. The standard types are
those of the design document; a node may also declare a type of its own with
a dotted, namespaced name (``"author.Thing"``), which then links only with
pins of exactly that name. This keeps the shared vocabulary small without
stopping anyone from passing something new between two nodes of their own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

STANDARD_TYPES: frozenset[str] = frozenset(
    {
        "Session",
        "Campaign",
        "Recording",
        "RecordingSet",
        "EnvironmentSeries",
        "Segments",
        "TimeSeries",
        "Events",
        "Motifs",
        "Spectrum",
        "AllanCurve",
        "Table",
        "Scalar",
        "Verdict",
        "Figure",
        "ReportSection",
        "Report",
        "Model",
    }
)
"""The pin types of the design document."""

ANY = "mycelia.Any"
"""The type of the pins of routers and viewers: they take anything."""


@dataclass(frozen=True)
class TypeInfo:
    """How the interface names a pin type, and what travels along it."""

    title: str
    """The name a person reads: "Recording set" for ``RecordingSet``."""
    description: str
    """What a value of this type holds, in a plain sentence or two."""


TYPES: dict[str, TypeInfo] = {
    "Session": TypeInfo(
        "Session",
        "A recording session as it was saved: its channels, their review "
        "sheets and its environment, read from the project.",
    ),
    "Campaign": TypeInfo(
        "Campaign",
        "Several sessions joined one after the other in time: one long experiment.",
    ),
    "Recording": TypeInfo(
        "Recording",
        "One channel over time: its samples in microvolts, its role (living "
        "specimen, control, shorted input…), its gaps and its review sheet.",
    ),
    "RecordingSet": TypeInfo(
        "Recording set",
        "Several channels together, each one a recording, kept in order.",
    ),
    "EnvironmentSeries": TypeInfo(
        "Environment series",
        "Readings of the surroundings over time: temperature, humidity, "
        "pressure, light.",
    ),
    "Segments": TypeInfo(
        "Segments",
        "The unbroken stretches of a recording, with where each one starts and ends.",
    ),
    "TimeSeries": TypeInfo(
        "Time series",
        "Values over time that are not a channel of their own, such as a "
        "baseline that was removed.",
    ),
    "Events": TypeInfo(
        "Events",
        "Moments when something happened in a signal (a pulse, a step, a "
        "motif), each with its time, its channel and its measures.",
    ),
    "Motifs": TypeInfo(
        "Motifs",
        "Shapes that recur in a signal, with the places where they occur.",
    ),
    "Spectrum": TypeInfo(
        "Spectrum",
        "How much of a signal lies at each frequency: slow changes on the "
        "left, fast ones on the right.",
    ),
    "AllanCurve": TypeInfo(
        "Allan curve",
        "How large the noise is when the signal is averaged over windows of "
        "growing length: it tells white noise from flicker and drift.",
    ),
    "Table": TypeInfo(
        "Table",
        "Rows and columns of results, as in a spreadsheet; each node says "
        "what its columns hold.",
    ),
    "Scalar": TypeInfo("Number", "A single number, with its unit."),
    "Verdict": TypeInfo(
        "Verdict",
        "The answer of a statistical test: its outcome in words, the test "
        "used, its p value, and whether the test could have found the effect.",
    ),
    "Figure": TypeInfo(
        "Figure", "A picture ready to look at, to save or to put in a report."
    ),
    "ReportSection": TypeInfo(
        "Report section",
        "A part of a report: the text, numbers and figures that a node contributes.",
    ),
    "Report": TypeInfo("Report", "The written report, put together from its sections."),
    "Model": TypeInfo("Model", "A trained model, ready to use on new data."),
    ANY: TypeInfo(
        "Any type",
        "Whatever arrives: routers pass it on and viewers show it, of any type.",
    ),
}
"""Every standard type, with its name for people and its description."""


def type_title(name: str) -> str:
    """The name a person reads for a type: "Recording set", "Allan curve".

    A type of one's own (``author.WaveShape``) reads as its last part in
    words: "Wave shape".
    """
    if name in TYPES:
        return TYPES[name].title
    last = name.rsplit(".", 1)[-1]
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", last).split()
    return " ".join([words[0], *(w.lower() for w in words[1:])]) if words else name


def type_description(name: str) -> str:
    """What travels along pins of a type; empty for a type of one's own."""
    info = TYPES.get(name)
    return info.description if info else ""


_CUSTOM = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*\.[A-Z][A-Za-z0-9]*$")

PARAM_TYPES: frozenset[str] = frozenset(
    {"float", "int", "bool", "str", "choice", "path", "session", "catalogue"}
)
"""The types a parameter may have. A ``session`` is the name of a session
linked to the project: the engine hands the node that session, ready to read
with :func:`mycelia_sdk.series.load_session`. A ``catalogue`` names catalogues
of motifs (``all``, ``mine``, or one catalogue's name): the engine hands the
node a copy of them, ready to read with
:func:`mycelia_sdk.catalogue.load_catalogues`."""


def is_known_type(name: str) -> bool:
    """Whether ``name`` is a standard type or a well-formed namespaced one."""
    return name in STANDARD_TYPES or bool(_CUSTOM.match(name))


def compatible(source: str, target: str) -> bool:
    """Whether an output of type ``source`` may feed an input of type ``target``."""
    return source == target


PLURAL_TYPES = frozenset({"Events", "Motifs", "Segments"})
"""Types whose name is a plural: "gives events", not "gives an events"."""


def type_phrase(name: str) -> str:
    """A type as it reads in a sentence: "a table", "events", "an Allan curve"."""
    title = type_title(name)
    if name == ANY:
        return "anything"
    words = title if title.startswith("Allan") else title[0].lower() + title[1:]
    if name in PLURAL_TYPES:
        return words
    return f"{'an' if words[0].lower() in 'aeiou' else 'a'} {words}"
