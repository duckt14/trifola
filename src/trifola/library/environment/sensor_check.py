# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Can each environmental variable be used? Saturation, resolution, excursion.

Before an environmental variable is correlated with anything, it must vary,
and vary freely. For every variable of an environment table the node
measures:

* ``coverage``, the share of readings present, and ``distinct``, how many
  different values the sensor gave;
* ``resolution``, the smallest step it reports, and ``excursion``, its range
  from the 1st to the 99th percentile;
* ``at_top``, the share of readings at its top value, or for relative
  humidity at or above *Humidity ceiling* (humidity sensors stop near 100%
  when water condenses on them, and then report the same value for days).

A variable is **saturated** when more than *Most readings at the top* of
them are there, and **nearly constant** when its excursion spans fewer than
*Fewest steps of resolution*. Either way it is marked unusable, with the
reason, and the guardrail ``environment.saturated`` warns. The other
environment nodes run the same check by themselves and leave such a
variable out of their tests, so this node is for looking: a table, and a
report section, before analysing.

A floor is not judged a fault: light at zero all night is a reading. The
check says what the readings allow, not whether the sensor is broken; a
variable left out may well matter to the organism, but these readings
cannot tell.

Review of the station's ``thermal_confound_test.py`` (its first test,
"validity of the sensors"): the same measures and the same conclusion, made
a node every analysis passes through. The station's multi-week analysis
had found r = -0.28 with humidity, a sensor saturated at 99.99%: it was
correlating the rounding of the sensor, and the rare dips under saturation,
which came when it was warmest, made it a hidden clock of the day.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Problem, Table
from trifola_sdk import wording as plain
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

from ._shared import assess, readings_of, variables_of

NODE = {
    "id": "trifola.environment.sensor_check",
    "name": "Sensor check",
    "category": "Environment",
    "summary": {
        "does": (
            "Checks each environmental sensor: coverage, resolution, "
            "range, time stuck at the top."
        ),
        "when": (
            "Before using readings in an analysis, to leave out a "
            "sensor that cannot be trusted."
        ),
        "gives": "A row per reading, and whether it can be used.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"environment": {"type": "Table", "label": "Environment"}},
    "outputs": {
        "sensors": {
            "type": "Table",
            "label": "Variable by variable",
            "description": (
                "One row per variable: coverage, resolution, range, time "
                "at the top of the scale, and whether it can be used."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "variables": {
            "type": "str",
            "default": "",
            "label": "Variables, separated by commas (empty: all)",
            "description": (
                "Which readings to check, separated by commas; empty: all."
            ),
        },
        "environment_node": {
            "type": "int",
            "default": 0,
            "min": 0,
            "label": "Environment node (0: the only one)",
            "description": (
                "Which environment to use when several are linked: 1 the "
                "first, 2 the second; 0 when there is only one."
            ),
        },
        "humidity_ceiling_pct": {
            "type": "float",
            "default": 99.0,
            "min": 50.0,
            "max": 100.0,
            "unit": "%",
            "label": "Humidity ceiling",
            "description": "Humidity at or above this is taken as the sensor's top.",
        },
        "max_pinned": {
            "type": "float",
            "default": 0.5,
            "min": 0.0,
            "max": 1.0,
            "label": "Most readings at the top",
            "description": (
                "A reading that sits at its top more than this share of "
                "the time is left out."
            ),
        },
        "min_steps": {
            "type": "float",
            "default": 10.0,
            "min": 1.0,
            "label": "Fewest steps of resolution",
            "description": (
                "A reading must take at least this many distinct values over its range."
            ),
        },
    },
    "guardrails": ["environment.saturated"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Check every variable of the environment."""
    environment: Table = inputs["environment"]
    readings = readings_of(environment, params["environment_node"])
    names = variables_of(readings, params["variables"])
    if not names:
        raise Problem(
            "The environment holds no readings.",
            why="The session has an environment, but it is empty.",
            fix="Check the environmental sensor's file in the session (Sessions page).",
        )
    rows = []
    for name in names:
        row = assess(
            name,
            readings[name].to_numpy(dtype=float),
            params["humidity_ceiling_pct"],
            params["max_pinned"],
            params["min_steps"],
        )
        rows.append(row)
        ctx.guard("environment.saturated", row["usable"], f"{name}: {row['reason']}")
    table = pd.DataFrame(rows)
    usable = [r["variable"] for r in rows if r["usable"]]
    left_out = [r for r in rows if not r["usable"]]
    ctx.log(
        f"usable: {', '.join(usable) or 'none'}; left out: "
        + (", ".join(f"{r['variable']} ({r['reason']})" for r in left_out) or "none")
    )
    ctx.headline(
        f"{len(usable)} of {len(rows)} sensors usable"
        + (
            "; left out: "
            + "; ".join(
                f"{plain.reading(r['variable'])} ({r['reason']})" for r in left_out
            )
            if left_out
            else ""
        )
    )
    units = {**environment.units}
    units.pop("t", None)
    paragraphs = [
        say(
            "{usable} of {total} environmental variables vary enough to be "
            "correlated: {names}.",
            usable=len(usable),
            total=len(rows),
            names=", ".join(usable) or "-",
        )
    ]
    for row in left_out:
        paragraphs.append(
            say(
                "{variable} is left out: {share:.0%} of its readings at the top, "
                "an excursion of {excursion:.4g} with a resolution of {step:.4g}.",
                variable=row["variable"],
                share=row["at_top"] if np.isfinite(row["at_top"]) else 0.0,
                excursion=row["excursion"],
                step=row["resolution"],
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Environmental sensors: {label}", label=environment.label),
        subject=environment.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Environmental variables usable"),
                say("{usable} of {total}", usable=len(usable), total=len(rows)),
            )
        ],
        data={"sensors": table.replace({np.nan: None}).to_dict("records")},
    )
    return {
        "sensors": Table.of(table, units, label=environment.label),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A week each minute: free temperature and light, humidity stuck at 99.99%."""
    rng = np.random.default_rng(0)
    t = 1_764_547_200.0 + np.arange(0, 7 * 86400, 60.0)
    day = np.sin(2 * np.pi * t / 86400)
    humidity = np.full(len(t), 99.99)
    humidity[rng.random(len(t)) < 0.02] = 99.97
    readings = pd.DataFrame(
        {
            "t": t,
            "temperature_c": np.round(6 + 5 * day + rng.normal(0, 0.3, len(t)), 2),
            "humidity_pct": humidity,
            "pressure_hpa": np.round(1000 + rng.normal(0, 2, len(t)), 1),
            "light_lux": np.round(np.clip(2000 * day, 0, None), 0),
        }
    )
    return {"environment": Table.of(readings, {"t": "s"}, label="example")}, {}
