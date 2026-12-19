# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What follows from the readings: vapour pressure deficit, dew point, rates, daylight.

The readings a sensor gives are not always the quantities an organism
answers to. From temperature and relative humidity the node computes:

* ``vpd_kpa``, the **vapour pressure deficit**: how much water the air
  can still take up, es(T)·(1 - RH/100), with es(T) = 0.6108·exp(17.27·T /
  (T + 237.3)) kPa (Tetens; Monteith and Unsworth, *Principles of
  Environmental Physics*). It is what dries a surface, which temperature or
  humidity alone measure only in part;
* ``dew_point_c``, the **dew point** (Magnus, with the coefficients 17.62
  and 243.12 °C of Sonntag 1990, valid from -45 to 60 °C);
* ``absolute_humidity_g_m3``, grams of water in a cubic metre of air.

Below 0 °C the formulas are over water, not ice: they slightly overstate
the vapour pressure over frost (by up to 10% at -10 °C).

For the variables named in *Rates of*, the **rate of change** per hour
(``temperature_c_per_h``, …): the difference across *Rate measured over*,
centred on each reading, never across a gap in the readings. A response
to a change (a surface curling as it dries) follows the rate better than
the level.

**Day and night.** ``light_on`` is 1 where the light is at or above *Light
threshold*, 0 below it. With *Location* on, the position of the sun at the
given latitude and longitude (``sun_elevation_deg``, from the Astronomical
Almanac's low-precision formulas, a hundredth of a degree from 1950 to
2050) and, day by day, astronomical sunrise, sunset and day length (the
upper limb at the horizon, refraction included: -0.833°). Indoors, under
lamps, the light sensor is the only reference that means anything; out of
doors the two can be compared, and *Environmental transitions* turns either
into events (dawn and dusk).

Besides the readings with their new columns, a table day by day (calendar
days in *Time zone*): hours of light measured and observed, first and last
light, and with *Location* the astronomical sunrise, sunset and day length.

Review of the station's ``hygroscopic_test.py`` and
``photoperiod_analysis.py``: the vapour pressure deficit is the same
formula; rates are taken across a span between readings that are both
present (the station differentiated readings in a row, across gaps);
day length is measured from the light, or computed from the location,
for any place and any season, not taken from a table of one garden.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import say
from mycelia_sdk.report import section as report_section

from ._shared import readings_of, zone_of
from .at_times import at

NODE = {
    "id": "mycelia.environment.derived_environment",
    "name": "Derived environment",
    "category": "Environment",
    "summary": {
        "does": (
            "Works out from the readings what they imply: vapour "
            "pressure deficit, dew point, rates, daylight."
        ),
        "when": "Before any analysis that compares the activity with the conditions.",
        "gives": "The readings with the new quantities, and a table of the days.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "tetens1930",
            "role": "method",
            "note": "the saturation vapour pressure",
        },
        {
            "key": "monteith2013",
            "role": "method",
            "note": "the vapour pressure deficit and the absolute humidity",
        },
        {
            "key": "sonntag1990",
            "role": "method",
            "note": "the coefficients of the dew point, valid from -45 to 60 °C",
        },
        {
            "key": "michalsky1988",
            "role": "method",
            "note": (
                "the sun's position, sunrise and sunset from the Astronomical "
                "Almanac's formulas"
            ),
        },
    ],
    "inputs": {"environment": {"type": "Table", "label": "Environment"}},
    "outputs": {
        "environment": {
            "type": "Table",
            "label": "With derived quantities",
            "description": (
                "The readings with what follows from them: vapour "
                "pressure deficit, dew point, absolute humidity, how fast"
                " they change, light on or off, the sun's elevation."
            ),
        },
        "days": {
            "type": "Table",
            "label": "Day by day",
            "description": (
                "One row per day: hours observed, hours of light, "
                "sunrise, sunset, day length."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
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
        "rates": {
            "type": "str",
            "default": "temperature_c, humidity_pct",
            "label": "Rates of (separated by commas)",
            "description": (
                "Which readings to measure the rate of change of, separated by commas."
            ),
        },
        "rate_span_s": {
            "type": "float",
            "default": 1800.0,
            "min": 1.0,
            "unit": "s",
            "label": "Rate measured over",
            "description": (
                "Over how long a rate of change is measured. Longer: smoother rates."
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
        "light_threshold_lux": {
            "type": "float",
            "default": 10.0,
            "min": 0.0,
            "unit": "lx",
            "label": "Light threshold",
            "description": "Above this light the lamp or the sun is counted as on.",
        },
        "location": {
            "type": "bool",
            "default": False,
            "label": "Location: compute the sun's position",
            "description": (
                "Compute the sun's elevation from the place below, for "
                "sunrise and sunset."
            ),
        },
        "latitude_deg": {
            "type": "float",
            "default": 0.0,
            "min": -90.0,
            "max": 90.0,
            "unit": "°",
            "label": "Latitude (north positive)",
            "description": "Latitude of the place, in degrees: north positive.",
        },
        "longitude_deg": {
            "type": "float",
            "default": 0.0,
            "min": -180.0,
            "max": 180.0,
            "unit": "°",
            "label": "Longitude (east positive)",
            "description": "Longitude of the place, in degrees: east positive.",
        },
        "zone": {
            "type": "str",
            "default": "",
            "label": "Time zone of the days (empty: the computer's)",
            "description": (
                "The time zone in which days and hours are counted; "
                "empty: the computer's own."
            ),
        },
    },
    "example": "example",
}

HORIZON_DEG = -0.833
"""The sun's centre when its upper limb touches the horizon, with refraction."""


def saturation_kpa(temperature_c: np.ndarray) -> np.ndarray:
    """Saturation vapour pressure over water (Tetens), kPa."""
    return np.asarray(0.6108 * np.exp(17.27 * temperature_c / (temperature_c + 237.3)))


def vapour_pressure_deficit(
    temperature_c: np.ndarray, rh_pct: np.ndarray
) -> np.ndarray:
    """VPD in kPa: how much water the air can still take up."""
    return np.asarray(saturation_kpa(temperature_c) * (1 - rh_pct / 100))


def dew_point(temperature_c: np.ndarray, rh_pct: np.ndarray) -> np.ndarray:
    """Dew point in °C (Magnus, Sonntag 1990 coefficients)."""
    a, b = 17.62, 243.12
    with np.errstate(divide="ignore", invalid="ignore"):
        gamma = np.log(np.clip(rh_pct, 1e-6, None) / 100) + a * temperature_c / (
            b + temperature_c
        )
    return np.asarray(b * gamma / (a - gamma))


def absolute_humidity(temperature_c: np.ndarray, rh_pct: np.ndarray) -> np.ndarray:
    """Water vapour in g/m³: 216.7·e/(T + 273.15), e the vapour pressure in hPa."""
    vapour_hpa = 10 * saturation_kpa(temperature_c) * rh_pct / 100
    return np.asarray(216.7 * vapour_hpa / (temperature_c + 273.15))


def sun_elevation(t_unix: np.ndarray, latitude: float, longitude: float) -> np.ndarray:
    """The sun's elevation in degrees (Astronomical Almanac, low precision)."""
    n = np.asarray(t_unix, dtype=float) / 86400 + 2440587.5 - 2451545.0
    mean_longitude = np.mod(280.460 + 0.9856474 * n, 360)
    anomaly = np.radians(np.mod(357.528 + 0.9856003 * n, 360))
    ecliptic = np.radians(
        mean_longitude + 1.915 * np.sin(anomaly) + 0.020 * np.sin(2 * anomaly)
    )
    obliquity = np.radians(23.439 - 0.0000004 * n)
    right_ascension = np.arctan2(np.cos(obliquity) * np.sin(ecliptic), np.cos(ecliptic))
    declination = np.arcsin(np.sin(obliquity) * np.sin(ecliptic))
    sidereal_h = np.mod(18.697374558 + 24.06570982441908 * n, 24)
    hour_angle = np.radians(sidereal_h * 15 + longitude) - right_ascension
    lat = np.radians(latitude)
    sine = np.sin(lat) * np.sin(declination) + np.cos(lat) * np.cos(
        declination
    ) * np.cos(hour_angle)
    return np.asarray(np.degrees(np.arcsin(np.clip(sine, -1, 1))))


def crossings(
    t: np.ndarray, y: np.ndarray, level: float
) -> tuple[list[float], list[float]]:
    """Times where ``y`` rises through and falls through ``level``, interpolated."""
    above = y >= level
    change = np.flatnonzero(np.diff(above.astype(np.int8)) != 0)
    rising: list[float] = []
    falling: list[float] = []
    for i in change:
        fraction = (level - y[i]) / (y[i + 1] - y[i]) if y[i + 1] != y[i] else 0.0
        when = float(t[i] + fraction * (t[i + 1] - t[i]))
        (rising if above[i + 1] else falling).append(when)
    return rising, falling


def astronomical_days(
    days: list[str], zone: Any, latitude: float, longitude: float
) -> pd.DataFrame:
    """Sunrise, sunset and day length for each calendar day, from the location."""
    rows = []
    for day in days:
        begin = pd.Timestamp(day).tz_localize(zone)
        end = begin + pd.Timedelta(days=1)
        t = np.arange(begin.timestamp(), end.timestamp() + 60, 60.0)
        elevation = sun_elevation(t, latitude, longitude)
        rising, falling = crossings(t, elevation, HORIZON_DEG)
        up = elevation >= HORIZON_DEG
        rows.append(
            {
                "day": day,
                "sunrise": rising[0] if rising else np.nan,
                "sunset": falling[-1] if falling else np.nan,
                "day_length_h": float(np.mean(up[:-1]) * 24),
            }
        )
    return pd.DataFrame(rows)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Add the derived quantities, and a table day by day."""
    environment: Table = inputs["environment"]
    frame = readings_of(environment, params["environment_node"])
    if not len(frame):
        raise Problem(
            "The environment holds no readings.",
            why="The session has an environment, but it is empty.",
            fix="Check the environmental sensor's file in the session (Sessions page).",
        )
    t = frame["t"].to_numpy(dtype=float)
    added: dict[str, str] = {}
    has = {c for c in frame.columns if frame[c].notna().any()}
    if {"temperature_c", "humidity_pct"} <= has:
        temperature = frame["temperature_c"].to_numpy(dtype=float)
        humidity = frame["humidity_pct"].to_numpy(dtype=float)
        frame["vpd_kpa"] = vapour_pressure_deficit(temperature, humidity)
        frame["dew_point_c"] = dew_point(temperature, humidity)
        frame["absolute_humidity_g_m3"] = absolute_humidity(temperature, humidity)
        added.update(
            {"vpd_kpa": "kPa", "dew_point_c": "°C", "absolute_humidity_g_m3": "g/m³"}
        )
        if np.nanmin(temperature) < 0:
            ctx.log("below 0 °C: vapour quantities are over water, not over ice")
    else:
        ctx.log("no temperature and humidity together: no vapour quantities")
    half = params["rate_span_s"] / 2
    for name in [n.strip() for n in params["rates"].split(",") if n.strip()]:
        if name not in frame.columns:
            raise Problem(
                f"The environment has no {name} to take the rate of change of.",
                why="It has "
                f"{', '.join(c for c in frame.columns if c not in ('t', 'node'))}.",
                fix="Write one of those in the rates, or leave the field empty.",
            )
        later = at(frame, t + half, params["max_gap_s"], (name,))[name].to_numpy()
        earlier = at(frame, t - half, params["max_gap_s"], (name,))[name].to_numpy()
        frame[f"{name}_per_h"] = (later - earlier) / (params["rate_span_s"] / 3600)
        added[f"{name}_per_h"] = f"{environment.units.get(name, '')}/h".lstrip("/")
    if "light_lux" in has:
        light = frame["light_lux"].to_numpy(dtype=float)
        frame["light_on"] = np.where(
            np.isfinite(light),
            (light >= params["light_threshold_lux"]).astype(float),
            np.nan,
        )
        added["light_on"] = ""
    if params["location"]:
        frame["sun_elevation_deg"] = sun_elevation(
            t, params["latitude_deg"], params["longitude_deg"]
        )
        added["sun_elevation_deg"] = "°"
    zone = zone_of(params["zone"])
    local = pd.to_datetime(t, unit="s", utc=True).tz_convert(zone)
    day_of = np.asarray(local.strftime("%Y-%m-%d"))
    steps = np.diff(t)
    spacing = float(np.median(steps)) if len(steps) else 0.0
    # each reading stands for the time to the next, up to the gap allowed
    weight = np.append(np.minimum(steps, params["max_gap_s"]), spacing) / 3600
    rows = []
    for day in sorted(set(day_of)):
        mine = day_of == day
        row: dict[str, Any] = {"day": day, "observed_h": float(weight[mine].sum())}
        if "light_on" in frame:
            on = frame["light_on"].to_numpy()[mine]
            known = np.isfinite(on)
            row["light_observed_h"] = float(weight[mine][known].sum())
            row["light_h"] = float(weight[mine][known & (on == 1)].sum())
            lit = t[mine][known & (on == 1)]
            row["first_light"] = float(lit.min()) if len(lit) else np.nan
            row["last_light"] = float(lit.max()) if len(lit) else np.nan
        rows.append(row)
    days = pd.DataFrame(rows)
    if params["location"] and len(days):
        sky = astronomical_days(
            list(days["day"]), zone, params["latitude_deg"], params["longitude_deg"]
        )
        days = days.merge(sky, on="day", how="left")
    units = {**environment.units, **added}
    out = Table.of(frame, units, **{**environment.meta, "derived": sorted(added)})
    day_units = {
        "observed_h": "h",
        "light_observed_h": "h",
        "light_h": "h",
        "first_light": "s",
        "last_light": "s",
        "sunrise": "s",
        "sunset": "s",
        "day_length_h": "h",
    }
    ctx.log(f"added: {', '.join(added) or 'nothing'}; {len(days)} day(s)")
    ctx.headline(
        f"{plain.counted(len(added), 'quantity', 'quantities')} derived from the "
        f"readings: {plain.listing((plain.reading(a) for a in added), 4)}"
        if added
        else "Nothing derived: the readings needed are missing"
    )
    paragraphs = [
        say(
            "Derived from the readings: {added}.",
            added=", ".join(added) or "-",
        )
    ]
    if "light_h" in days and len(days):
        paragraphs.append(
            say(
                "Light at or above {threshold:g} lx for a median of {hours:.1f} h a "
                "day, over {days} day(s).",
                threshold=params["light_threshold_lux"],
                hours=float(days["light_h"].median()),
                days=len(days),
            )
        )
    if "day_length_h" in days and len(days):
        paragraphs.append(
            say(
                "Astronomical day length at {lat:.2f}°, {lon:.2f}°: from {low:.2f} to "
                "{high:.2f} h.",
                lat=params["latitude_deg"],
                lon=params["longitude_deg"],
                low=float(days["day_length_h"].min()),
                high=float(days["day_length_h"].max()),
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Derived environment: {label}", label=environment.label),
        subject=environment.label,
        paragraphs=paragraphs,
        data={"added": sorted(added), "days": len(days)},
    )
    return {
        "environment": out,
        "days": Table.of(
            days,
            {k: v for k, v in day_units.items() if k in days},
            label=environment.label,
        ),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three days each minute at 45° north in June, with the location given."""
    rng = np.random.default_rng(0)
    start = pd.Timestamp("2026-06-20", tz="Europe/Rome").timestamp()
    t = start + np.arange(0, 3 * 86400, 60.0)
    phase = 2 * np.pi * (t - start - 5 * 3600) / 86400
    day = np.sin(phase - np.pi / 2)
    readings = pd.DataFrame(
        {
            "t": t,
            "temperature_c": 20 + 6 * day + rng.normal(0, 0.2, len(t)),
            "humidity_pct": np.clip(65 - 20 * day, 0, 100),
            "pressure_hpa": np.full(len(t), 990.0),
            "light_lux": np.clip(30000 * np.sin(phase / 1.0), 0, None),
        }
    )
    environment = Table.of(readings, {"t": "s", "temperature_c": "°C"}, label="garden")
    return {"environment": environment}, {
        "location": True,
        "latitude_deg": 45.07,
        "longitude_deg": 7.69,
        "zone": "Europe/Rome",
    }
