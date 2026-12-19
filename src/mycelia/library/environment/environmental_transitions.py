# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The moments the environment changes state: dawn and dusk, drying, a cold front.

A correlation between two continuous series is blind to a response that
comes only when something crosses a threshold: the lights going on, the
air leaving saturation, a sudden fall of temperature. This node turns one
environmental variable into dated **events**, one at each crossing of
*Threshold*, upward (``direction`` +1) or downward (-1), for *Response
around events* to look at what the activity does around them.

Three rules keep the events real:

* **hysteresis**: an upward crossing must reach *Threshold* + half the
  *Hysteresis*, a downward one *Threshold* - half of it, so that a reading
  hovering at the threshold does not make a burst of crossings;
* **settled states**: both the state before and the state after must last
  at least *Shortest state*; a shorter flicker (a cloud, a person opening a
  door) is absorbed into what surrounds it;
* **no crossing across a gap**: readings more than *Never interpolate
  across more than* apart are not neighbours, and the state after a gap is
  new.

Each event carries the time of the crossing (interpolated between the two
readings around it), its ``direction``, the levels before and after
(medians over *Levels measured over* on each side) and their difference,
``strength``: the dose, for *Response around events* to test whether
larger changes bring larger responses.

*Preset* fills the fields for common cases; they stay editable:

* **light on and off**: light crossing 10 lx (indoors, a lamp; out of
  doors, dawn and dusk as the sensor sees them);
* **sunrise and sunset**: the sun's elevation (from *Derived environment*
  with a location) crossing -0.833°, the astronomical horizon;
* **air leaving saturation**: relative humidity crossing 99%, for a sensor
  that sits at saturation and leaves it only when the air dries.

Review of the station's ``hygroscopic_test.py`` (its events of
desaturation) and ``photoperiod_analysis.py`` (dawn and dusk): events from
any variable at any threshold, with hysteresis, settled states and gaps,
where the station took every reading under a fixed humidity threshold as
an event and found dawn from a table of one place.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, Problem, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._shared import readings_of

NODE = {
    "id": "mycelia.environment.environmental_transitions",
    "name": "Environmental transitions",
    "category": "Environment",
    "summary": {
        "does": (
            "Finds the moments the environment changes state: light "
            "on and off, sunrise, drying air."
        ),
        "when": "When you want events to look around, such as dawn or watering.",
        "gives": (
            "Events at each crossing of the threshold, with the level before and after."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "schmitt1938",
            "role": "adapted",
            "note": (
                "two thresholds, so that a reading hovering at one makes no burst "
                "of crossings"
            ),
        },
        {
            "key": "michalsky1988",
            "role": "background",
            "note": "the sun's elevation that the sunrise and sunset preset reads",
        },
    ],
    "inputs": {"environment": {"type": "Table", "label": "Environment"}},
    "outputs": {
        "events": {
            "type": "Events",
            "label": "Transitions",
            "description": (
                "Each moment the chosen variable crosses its threshold "
                "and settles: direction, level before and after, "
                "strength."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "preset": {
            "type": "choice",
            "default": "custom",
            "choices": [
                "custom",
                "light on and off",
                "sunrise and sunset",
                "air leaving saturation",
            ],
            "fills": {
                "light on and off": {
                    "variable": "light_lux",
                    "threshold": 10.0,
                    "hysteresis": 4.0,
                    "min_state_s": 1800.0,
                },
                "sunrise and sunset": {
                    "variable": "sun_elevation_deg",
                    "threshold": -0.833,
                    "hysteresis": 0.0,
                    "min_state_s": 3600.0,
                },
                "air leaving saturation": {
                    "variable": "humidity_pct",
                    "threshold": 99.0,
                    "hysteresis": 0.5,
                    "min_state_s": 1800.0,
                },
            },
            "label": "Preset",
            "description": (
                "Common transitions ready to use; choosing one fills in "
                "the variable and threshold."
            ),
        },
        "variable": {
            "type": "str",
            "default": "light_lux",
            "label": "Variable",
            "description": (
                "The reading to watch, by column name (light_lux, humidity_pct…)."
            ),
        },
        "threshold": {
            "type": "float",
            "default": 10.0,
            "label": "Threshold",
            "description": "The level whose crossing counts as a change of state.",
        },
        "hysteresis": {
            "type": "float",
            "default": 4.0,
            "min": 0.0,
            "label": "Hysteresis (width around the threshold)",
            "description": (
                "A margin around the threshold that must be crossed "
                "whole, so that a flicker near it is not taken for many "
                "changes."
            ),
        },
        "min_state_s": {
            "type": "float",
            "default": 1800.0,
            "min": 0.0,
            "unit": "s",
            "label": "Shortest state",
            "description": "A new state must last at least this long to count.",
        },
        "direction": {
            "type": "choice",
            "default": "both",
            "choices": ["both", "upward", "downward"],
            "label": "Crossings",
            "description": (
                "Which crossings to keep: both, only upward, or only downward."
            ),
        },
        "level_span_s": {
            "type": "float",
            "default": 3600.0,
            "min": 1.0,
            "unit": "s",
            "label": "Levels measured over",
            "description": "Over how long the levels before and after are measured.",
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
    },
    "example": "example",
}


def states(
    t: np.ndarray, x: np.ndarray, threshold: float, hysteresis: float, max_gap_s: float
) -> np.ndarray:
    """+1 above, -1 below, 0 unknown, with hysteresis; a gap forgets the state."""
    high, low = threshold + hysteresis / 2, threshold - hysteresis / 2
    out = np.zeros(len(x), dtype=np.int8)
    state = 0
    for i in range(len(x)):
        if i and t[i] - t[i - 1] > max_gap_s:
            state = 0
        if not np.isfinite(x[i]):
            state = 0
        elif x[i] >= high and (hysteresis > 0 or x[i] >= threshold):
            state = 1
        elif x[i] <= low and (hysteresis > 0 or x[i] < threshold):
            state = -1
        out[i] = state
    return out


def runs(t: np.ndarray, state: np.ndarray, max_gap_s: float) -> list[dict[str, Any]]:
    """Stretches of one state, with the readings they span; gaps end them."""
    found: list[dict[str, Any]] = []
    for i in range(len(state)):
        gap = i > 0 and t[i] - t[i - 1] > max_gap_s
        if found and not gap and state[i] == found[-1]["state"]:
            found[-1]["last"] = i
        else:
            found.append(
                {"state": int(state[i]), "first": i, "last": i, "gap_before": gap}
            )
    for run in found:
        run["begin"] = float(t[run["first"]])
        run["end"] = float(t[run["last"]])
    return found


def settle(found: list[dict[str, Any]], min_state_s: float) -> list[dict[str, Any]]:
    """Absorb short flickers between two runs of the same state, until none is left."""
    merged = True
    while merged:
        merged = False
        for k in range(1, len(found) - 1):
            run, before, after = found[k], found[k - 1], found[k + 1]
            short = after["begin"] - run["begin"] < min_state_s
            if (
                short
                and before["state"] == after["state"] != 0
                and not run["gap_before"]
                and not after["gap_before"]
            ):
                before["last"], before["end"] = after["last"], after["end"]
                del found[k : k + 2]
                merged = True
                break
    return found


def transitions(readings: pd.DataFrame, params: dict[str, Any]) -> pd.DataFrame:
    """The settled crossings of the threshold, with levels and strength."""
    variable = params["variable"]
    t = readings["t"].to_numpy(dtype=float)
    x = readings[variable].to_numpy(dtype=float)
    state = states(t, x, params["threshold"], params["hysteresis"], params["max_gap_s"])
    found = settle(runs(t, state, params["max_gap_s"]), params["min_state_s"])
    span = params["level_span_s"]

    def lasting(k: int) -> float:
        """How long run ``k`` holds: to the next run's start, or to its own end."""
        nxt = found[k + 1] if k + 1 < len(found) else None
        if nxt is not None and not nxt["gap_before"]:
            return float(nxt["begin"] - found[k]["begin"])
        return float(found[k]["end"] - found[k]["begin"])

    rows = []
    level = params["threshold"]
    for k in range(1, len(found)):
        before, after = found[k - 1], found[k]
        if after["gap_before"] or 0 in (before["state"], after["state"]):
            continue
        if before["state"] == after["state"]:
            continue
        if min(lasting(k - 1), lasting(k)) < params["min_state_s"]:
            continue
        direction = after["state"]
        if params["direction"] == "upward" and direction < 0:
            continue
        if params["direction"] == "downward" and direction > 0:
            continue
        # the crossing of the threshold itself, which with hysteresis may come
        # some readings before the state changes
        side = direction > 0
        j = after["first"]
        while j > before["first"] and (x[j - 1] >= level) == side:
            j -= 1
        a, b = max(j - 1, before["first"]), j
        fraction = (level - x[a]) / (x[b] - x[a]) if x[b] != x[a] else 1.0
        when = float(t[a] + np.clip(fraction, 0, 1) * (t[b] - t[a]))
        ahead = (t >= when) & (t < when + span)
        behind = (t < when) & (t >= when - span)
        level_before = float(np.nanmedian(x[behind])) if behind.any() else np.nan
        level_after = float(np.nanmedian(x[ahead])) if ahead.any() else np.nan
        rows.append(
            {
                "t_start": when,
                "t_end": when,
                "direction": int(direction),
                "level_before": level_before,
                "level_after": level_after,
                "strength": level_after - level_before,
                "variable": variable,
            }
        )
    return pd.DataFrame(
        rows,
        columns=[
            "t_start",
            "t_end",
            "direction",
            "level_before",
            "level_after",
            "strength",
            "variable",
        ],
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Find the settled crossings of the threshold."""
    environment: Table = inputs["environment"]
    readings = readings_of(environment, params["environment_node"])
    variable = params["variable"].strip()
    if variable not in readings.columns:
        have = ", ".join(c for c in readings.columns if c not in ("t", "node"))
        hint = (
            " (the sun's elevation comes from Derived environment, with a location)"
            if variable == "sun_elevation_deg"
            else ""
        )
        raise Problem(
            f"The environment has no {variable}{hint}.",
            why=f"It has {have}.",
            fix="Choose one of those in Variable.",
        )
    params = {**params, "variable": variable}
    found = transitions(readings, params)
    up = int((found["direction"] > 0).sum())
    down = int((found["direction"] < 0).sum())
    label = f"{variable} across {params['threshold']:g}"
    ctx.log(f"{len(found)} transitions: {up} upward, {down} downward")
    if not len(found):
        ctx.log(
            f"{variable} ranges from {np.nanmin(readings[variable]):.4g} to "
            f"{np.nanmax(readings[variable]):.4g}: the threshold may lie outside it"
        )
    name = plain.reading(variable).capitalize()
    ctx.headline(
        f"{name} crossed {params['threshold']:g} and settled "
        f"{plain.counted(len(found), 'time')}: {up} upward, {down} downward"
        if len(found)
        else f"{name} never crossed {params['threshold']:g}: it stays between "
        f"{np.nanmin(readings[variable]):.4g} and {np.nanmax(readings[variable]):.4g}"
    )
    days = (
        (float(readings["t"].max()) - float(readings["t"].min())) / 86400
        if len(readings)
        else 0.0
    )
    events = Events.of(
        found,
        label=label,
        method="environmental transitions",
        variable=variable,
        threshold=params["threshold"],
        hysteresis=params["hysteresis"],
        hours=days * 24,
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Environmental transitions: {label}", label=label),
        subject=environment.label,
        paragraphs=[
            say(
                "{variable} crossing {threshold:g} (hysteresis {hysteresis:g}, states "
                "of at least {state:g} s): {up} upward and {down} downward transitions "
                "in {days:.1f} days.",
                variable=variable,
                threshold=params["threshold"],
                hysteresis=params["hysteresis"],
                state=params["min_state_s"],
                up=up,
                down=down,
                days=days,
            )
        ],
        numbers=[
            number(
                say("Transitions of {variable}", variable=variable),
                say("{up} upward, {down} downward", up=up, down=down),
            )
        ],
        data={"upward": up, "downward": down},
    )
    return {"events": events, "section": section}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Four days of light each minute, with a passing cloud and an hour missing."""
    start = 1_764_547_200.0
    t = start + np.arange(0, 4 * 86400, 60.0)
    hours = (t - start) / 3600
    light = np.clip(800 * np.sin(2 * np.pi * (hours - 7) / 24), 0, None)
    cloud = (hours > 33) & (hours < 33.3)
    light[cloud] = 3.0
    keep = (hours < 60) | (hours >= 61)
    readings = pd.DataFrame({"t": t[keep], "light_lux": light[keep]})
    return {"environment": Table.of(readings, {"t": "s"}, label="example")}, {}
