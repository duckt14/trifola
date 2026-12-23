# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Load the environmental readings of a session: temperature, humidity, pressure, light.

The readings come as TRIFOLA read them at import, whatever wrote the
session: a USNEA session's ``ambiente.csv``, the columns an input
structure names, the monitoring station's sensors set on the same clock as
its samples. They are handed on as
a table on the wall clock (``t``, seconds since 1970), one row per reading,
with a ``node`` column when the session has several environmental nodes.

A session without environmental readings stops the node, and says so.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Problem, Table
from trifola_sdk import wording as plain
from trifola_sdk.series import load_environment

NODE = {
    "id": "trifola.input.load_environment",
    "name": "Load environment",
    "category": "Input",
    "summary": {
        "does": "Loads the environmental readings of a session.",
        "when": (
            "To set the activity beside temperature, humidity, pressure and light."
        ),
        "gives": "A table of readings over time.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {
        "environment": {
            "type": "Table",
            "label": "Environment",
            "description": (
                "The readings of the surroundings over time: temperature,"
                " humidity, pressure, light, as the session saved them."
            ),
        }
    },
    "params": {
        "session": {
            "type": "session",
            "required": True,
            "label": "Session",
            "description": "The session of the project to read.",
        },
    },
}

READINGS = ("temperature_c", "humidity_pct", "pressure_hpa", "light_lux")


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Hand on the session's environmental readings."""
    table = load_environment(params["session"])
    name = params["session"].get("name", "the session")
    if table is None:
        raise Problem(
            f"{name} has no environmental readings.",
            why="The session was recorded without an environmental sensor, or "
            "its file was not imported.",
            fix="Choose a session with an environment, or import its readings "
            "(Sessions page).",
        )
    frame: pd.DataFrame = table.data.to_pandas()
    present = [c for c in READINGS if c in frame and np.isfinite(frame[c]).any()]
    hours = (
        float(frame["t"].iloc[-1] - frame["t"].iloc[0]) / 3600 if len(frame) else 0.0
    )
    ctx.log(f"{name}: {len(frame)} readings over {hours:.1f} h ({', '.join(present)})")
    ctx.headline(
        f"{plain.counted(len(frame), 'reading')} over {plain.duration(hours * 3600)}: "
        + (
            plain.listing(plain.reading(c) for c in present)
            if present
            else "nothing usable"
        )
    )
    return {"environment": Table.of(frame, table.units, **table.meta)}
