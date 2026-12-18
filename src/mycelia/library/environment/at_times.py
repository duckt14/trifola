# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The environment at given instants: beside each event, or each row of a table.

For every instant (an event's start, a block's middle), the temperature,
humidity, pressure and light there, interpolated between the two readings
around it, and the distance to the nearest real reading (``env_gap_s``).
Interpolation never crosses a gap: between two readings more than
``max_gap_s`` apart there is no value, and an instant farther than that
from any reading gets none.

Before anything is joined, the node checks that the instants and the
readings share a clock: if fewer than ``min_overlap`` of the instants have
a reading, it stops (guardrail ``environment.overlap``). Instants on an
instrument's own clock and readings on the wall clock overlap nowhere, and
a join would silently give no value at all: the monitoring station's
merged tables held 5989 events and not one environmental value, and
nothing warned.

Review of the station's ``build_daily_master.py``: interpolation now needs
the two readings around an instant to be within ``max_gap_s`` of each other
(the builder only required the nearest one to be, and interpolated across
gaps of hours); spectral sensors are not read.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, Problem, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import say
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.environment.at_times",
    "name": "Environment at times",
    "category": "Environment",
    "summary": {
        "does": (
            "Reads the environment at given moments: beside each "
            "event, or each row of a table."
        ),
        "when": "When you want to know the conditions in which events happened.",
        "gives": (
            "The same events or table, with temperature, humidity and"
            " light beside each."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "environment": {"type": "Table", "label": "Environment"},
        "events": {
            "type": "Events",
            "label": "Events",
            "optional": True,
            "description": (
                "Events whose moments to read the environment at; link this or a table."
            ),
        },
        "table": {
            "type": "Table",
            "label": "Table with times",
            "optional": True,
            "description": (
                "Any table with a time column, to read the environment at each row."
            ),
        },
    },
    "outputs": {
        "events": {
            "type": "Events",
            "label": "Events with the environment",
            "optional": True,
            "description": (
                "The same events, each with the readings closest to it in time."
            ),
        },
        "table": {
            "type": "Table",
            "label": "Table with the environment",
            "optional": True,
            "description": (
                "The same table, each row with the readings closest to it in time."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "max_gap_s": {
            "type": "float",
            "default": 900.0,
            "min": 1.0,
            "unit": "s",
            "label": "Never interpolate across more than",
            "description": (
                "Readings further apart than this are never joined by a "
                "line: the instants between them count as without a "
                "reading."
            ),
        },
        "min_overlap": {
            "type": "float",
            "default": 0.5,
            "min": 0.0,
            "max": 1.0,
            "label": "Least share of instants with a reading",
            "description": (
                "The least share of instants that must find a reading; "
                "below it the node warns that the environment covers too "
                "little."
            ),
        },
    },
    "guardrails": ["environment.overlap"],
    "example": "example",
}

READINGS = ("temperature_c", "humidity_pct", "pressure_hpa", "light_lux")


def at(
    environment: pd.DataFrame,
    instants: np.ndarray,
    max_gap_s: float,
    columns: tuple[str, ...] = READINGS,
) -> pd.DataFrame:
    """Readings interpolated at ``instants``, never across a gap.

    ``columns`` are the readings to interpolate (the four sensors by
    default; any numeric column of the environment, such as a derived one,
    may be named). A column the environment lacks comes out empty.
    """
    environment = environment.sort_values("t", kind="stable")
    times = environment["t"].to_numpy(dtype=np.float64)
    out: dict[str, np.ndarray] = {}
    position = np.searchsorted(times, instants)
    left = np.clip(position - 1, 0, len(times) - 1)
    right = np.clip(position, 0, len(times) - 1)
    nearest = np.minimum(
        np.abs(instants - times[left]), np.abs(times[right] - instants)
    )
    for column in columns:
        if column not in environment:
            out[column] = np.full(len(instants), np.nan)
            continue
        values = environment[column].to_numpy(dtype=np.float64)
        known = np.isfinite(values)
        if known.sum() < 2:
            out[column] = np.full(len(instants), np.nan)
            continue
        t_known, v_known = times[known], values[known]
        spot = np.searchsorted(t_known, instants)
        before = np.clip(spot - 1, 0, len(t_known) - 1)
        after = np.clip(spot, 0, len(t_known) - 1)
        span = t_known[after] - t_known[before]
        result = np.interp(instants, t_known, v_known, left=np.nan, right=np.nan)
        exact = np.isclose(instants, t_known[after]) | np.isclose(
            instants, t_known[before]
        )
        bad = (span > max_gap_s) & ~exact
        bad |= (
            np.minimum(
                np.abs(instants - t_known[before]), np.abs(t_known[after] - instants)
            )
            > max_gap_s
        )
        result[bad] = np.nan
        out[column] = result
    frame = pd.DataFrame(out)
    frame["env_gap_s"] = nearest
    return frame


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Join the environment to the events or the table given."""
    environment: Table = inputs["environment"]
    events: Events | None = inputs.get("events")
    table: Table | None = inputs.get("table")
    if events is None and table is None:
        raise Problem(
            "There are no instants to read the environment at.",
            why="This node joins the environment to events or to the rows of a table.",
            fix="Link events (or a table with times) to its first input.",
        )
    readings = environment.data.to_pandas()
    if "t" not in readings:
        raise Problem(
            "The table linked as the environment is not one.",
            why="An environment is a table of readings with their time in a "
            "column 't'.",
            fix="Link the output of Load environment (or Derived environment).",
        )
    out: dict[str, Any] = {}
    shares: list[float] = []
    targets: list[tuple[str, str, np.ndarray, pd.DataFrame, Any]] = []
    if events is not None:
        frame = events.data.to_pandas()
        targets.append(
            ("events", events.label, frame["t_start"].to_numpy(float), frame, events)
        )
    if table is not None:
        frame = table.data.to_pandas()
        if "t_start" in frame and "t_end" in frame:
            instants = (
                frame["t_start"].to_numpy(float) + frame["t_end"].to_numpy(float)
            ) / 2
        elif "t" in frame:
            instants = frame["t"].to_numpy(float)
        elif "t_start" in frame:
            instants = frame["t_start"].to_numpy(float)
        else:
            raise Problem(
                "The table linked has no time column.",
                why="The environment is read at each row's time: a column 't', or "
                "'t_start' and 't_end'.",
                fix="Link events, or a table made by another node of MYCELIA.",
            )
        targets.append(("table", table.label, instants, frame, table))
    for pin, label, instants, frame, value in targets:
        joined = at(readings, instants, params["max_gap_s"])
        share = (
            float(np.mean(np.isfinite(joined[list(READINGS)]).any(axis=1)))
            if len(joined)
            else 0.0
        )
        shares.append(share)
        first = float(np.min(readings["t"])) if len(readings) else float("nan")
        ctx.guard(
            "environment.overlap",
            share >= params["min_overlap"],
            f"only {share:.0%} of the instants of {label or pin} have a reading within "
            f"{params['max_gap_s']:g} s (instants from {np.nanmin(instants):.0f} s, "
            f"readings from {first:.0f} s): are they on the same clock?",
        )
        # readings joined before (two joins in a row) are replaced, not doubled
        frame = frame.drop(columns=[c for c in joined.columns if c in frame])
        merged = pd.concat([frame.reset_index(drop=True), joined], axis=1)
        if pin == "events":
            out["events"] = Events.of(merged, **value.meta)
        else:
            units = {**value.units, "env_gap_s": "s", **environment.units}
            units.pop("t", None)
            out["table"] = Table.of(merged, units, **value.meta)
        ctx.log(f"{label or pin}: {share:.1%} of {len(frame)} instants have a reading")
    instants_count = sum(len(target[2]) for target in targets)
    ctx.headline(
        f"Environment read at {plain.counted(instants_count, 'instant')}: "
        + (
            "all have a reading close in time"
            if min(shares) >= 1
            else f"{plain.percent(min(shares))} have a reading close in time"
        )
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Environment joined: {label}", label=environment.label),
        subject=environment.label,
        paragraphs=[
            say(
                "The readings were joined to the instants by interpolation, never "
                "across more than {gap:g} s; {share:.1%} of the instants have one.",
                gap=params["max_gap_s"],
                share=min(shares) if shares else 0.0,
            )
        ],
        data={"shares": shares},
    )
    out["section"] = section
    return out


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A day of readings each minute, an hour missing; events across the day."""
    start = 1_764_543_600.0
    t = start + np.arange(0, 86400, 60.0)
    keep = (t < start + 36000) | (t > start + 39600)
    readings = pd.DataFrame(
        {
            "t": t[keep],
            "temperature_c": 5 + 3 * np.sin(2 * np.pi * (t[keep] - start) / 86400),
            "humidity_pct": np.full(keep.sum(), 70.0),
            "pressure_hpa": np.full(keep.sum(), 990.0),
            "light_lux": np.zeros(keep.sum()),
        }
    )
    instants = start + np.linspace(100, 86000, 50)
    events = Events.of(
        {
            "t_start": instants,
            "t_end": instants + 10,
            "amplitude_uv": np.full(50, 30.0),
        },
        label="example events",
    )
    environment = Table.of(readings, {"t": "s"}, label="example environment")
    return {"environment": environment, "events": events}, {}
