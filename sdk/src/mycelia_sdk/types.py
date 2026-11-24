"""Pin types: what may travel along a link (design, section 5).

A link is valid only between pins of the same type. The standard types are
those of the design document; a node may also declare a type of its own with
a dotted, namespaced name (``"author.Thing"``), which then links only with
pins of exactly that name. This keeps the shared vocabulary small without
stopping anyone from passing something new between two nodes of their own.
"""

from __future__ import annotations

import re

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

_CUSTOM = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*\.[A-Z][A-Za-z0-9]*$")

PARAM_TYPES: frozenset[str] = frozenset(
    {"float", "int", "bool", "str", "choice", "path", "session"}
)
"""The types a parameter may have. A ``session`` is the name of a session
linked to the project: the engine hands the node that session, ready to read
with :func:`mycelia_sdk.series.load_session`."""


def is_known_type(name: str) -> bool:
    """Whether ``name`` is a standard type or a well-formed namespaced one."""
    return name in STANDARD_TYPES or bool(_CUSTOM.match(name))


def compatible(source: str, target: str) -> bool:
    """Whether an output of type ``source`` may feed an input of type ``target``."""
    return source == target
