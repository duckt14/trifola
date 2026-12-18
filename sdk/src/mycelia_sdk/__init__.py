# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The MYCELIA node kit: everything a node may use, and nothing more.

A node is a Python file with a literal ``NODE`` declaration and a ``run``
function. This package provides the pin types, the run context (progress,
logging, cancellation, the working folder, the seed), the worker process
that executes nodes, and the tools that check a node and its power test.

The kit is installed into whichever Python environment the user chooses for
running nodes, so it depends on as little as possible and never on the
MYCELIA application itself.
"""

from mycelia_sdk._version import __version__
from mycelia_sdk.context import Cancelled, Context, PowerResult
from mycelia_sdk.problems import Problem
from mycelia_sdk.series import (
    AllanCurve,
    Events,
    Recording,
    RecordingSet,
    Segment,
    Spectrum,
    TimeSeries,
)
from mycelia_sdk.values import (
    Data,
    Figure,
    Report,
    ReportSection,
    Scalar,
    Table,
    Verdict,
)

__all__ = [
    "AllanCurve",
    "Cancelled",
    "Context",
    "Data",
    "Events",
    "Figure",
    "PowerResult",
    "Problem",
    "Recording",
    "RecordingSet",
    "Report",
    "ReportSection",
    "Scalar",
    "Segment",
    "Spectrum",
    "Table",
    "TimeSeries",
    "Verdict",
    "__version__",
]
