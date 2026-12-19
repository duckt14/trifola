# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the daily rhythm is anchored to: the clock, sunrise, sunset, or the warmth.

Over weeks and months sunrise and sunset move by hours, and the daily peak
of temperature moves its own way. A daily rhythm that follows one of them
keeps a steady phase *relative to it* while its phase on the clock drifts.
This node takes the time of the rhythm's maximum in each cycle (the cycles
table of *Phase over time*, at a period near 24 hours) and expresses it
relative to each reference available:

* **clock**: the time of day (midnight of *Time zone*);
* **sunrise** and **sunset**: from the day-by-day table of *Derived
  environment* with a location (computed, exact for any date);
* **first light** and **last light**: from the same table, measured by the
  light sensor; only days observed for at least *Least hours of light
  observed* count, since a day seen only by night has no first light;
* **peak of** *Variable*: the hour of the day's maximum of a variable of
  the environment (hourly medians, days at least 80% observed).

For each, the coherence R of the phases (weighted by the cycles'
amplitudes, as an option) says how steady the rhythm is relative to it:
the reference that concentrates the phases most is the one the rhythm
keeps time with.

**Against self-deception.** Any reference that moves steadily absorbs part
of a steady drift, and would raise R by chance. So each reference other
than the clock is compared with itself shuffled among the days
(*Permutations*): the same times of day, in the wrong order. The clock is
compared with phases drawn at random on the circle. For comparison, the
coherence reachable by taking away the best steady drift of the phases
themselves (``r_bound``): a real anchor should come close to it, and beat
its shuffled self.

With several references and channels, the p values are corrected together
(Benjamini-Hochberg). The verdict names the reference that concentrates
the phases most among those beyond chance.

Review of the station's ``phase_drift_analysis.py`` (its four frames of
reference) and ``photoperiod_analysis.py`` (sunrise and sunset computed
from the date, the light only to check): the same frames and the same
null. The upper bound is sought on a grid (the station unwrapped the
phases, and got a bound below the values it should have bounded); first
and last light are kept as references in their own right, but only on
days observed long enough.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, PowerResult, Problem, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.nulls import benjamini_hochberg, empirical_p
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._phase import (
    best_drift,
    cycles_of,
    mean_direction,
    resultant,
    slopes_for,
    weights_of,
)
from ._spectra import zone_of

NODE = {
    "id": "mycelia.rhythms.phase_anchors",
    "name": "Phase anchors",
    "category": "Rhythms",
    "summary": {
        "does": (
            "Checks what the daily rhythm keeps time with: clock, "
            "sunrise, sunset, warmth."
        ),
        "when": "After Phase over time, to know what sets the rhythm.",
        "gives": "How closely the rhythm keeps time with each reference.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across references and channels",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "p values against each reference shuffled among the days",
        },
    ],
    "inputs": {
        "cycles": {
            "type": "Table",
            "label": "Cycles (Phase over time)",
            "description": "The rhythm cycle by cycle, as Phase over time gives it.",
        },
        "days": {
            "type": "Table",
            "label": "Days (Derived environment)",
            "optional": True,
            "description": (
                "Day by day, from Derived environment: sunrise and sunset."
            ),
        },
        "environment": {
            "type": "Table",
            "label": "Environment",
            "optional": True,
            "description": (
                "Readings of the surroundings, for the warmest moment of each day."
            ),
        },
    },
    "outputs": {
        "anchors": {
            "type": "Table",
            "label": "Reference by reference",
            "description": (
                "One row per reference: how closely the rhythm keeps time with it."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the rhythm keeps time with the clock, sunrise, "
                "sunset or the warmth."
            ),
            "answers": {
                "phase anchored beyond chance in k of n channels": (
                    "The rhythm keeps time with a reference in k of the n channels."
                ),
                "not tested": (
                    "Not tested: there was too little "
                    "to test (too few events, cycles or"
                    " windows)."
                ),
            },
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "variable": {
            "type": "str",
            "default": "temperature_c",
            "label": "Variable whose daily peak is a reference",
            "description": "The reading whose daily peak is a reference.",
        },
        "light_hours": {
            "type": "float",
            "default": 20.0,
            "min": 0.0,
            "max": 24.0,
            "unit": "h",
            "label": "Least hours of light observed",
            "description": "Days with fewer hours of light observed are left out.",
        },
        "weighted": {
            "type": "bool",
            "default": True,
            "label": "Weigh the phases by their amplitudes",
            "description": "Count larger cycles more.",
        },
        "permutations": {
            "type": "int",
            "default": 1000,
            "min": 0,
            "label": "Permutations",
            "description": (
                "How many shuffled versions of the data make the chance "
                "to beat. More: a finer p value, a longer run."
            ),
        },
        "alpha": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 1.0,
            "label": "Significance (after correction)",
            "description": (
                "How small the chance must be to call a result real: 0.05"
                " means less than one time in twenty by chance."
            ),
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
    "guardrails": [],
    "power_check": "power",
    "example": "example",
}

DAY = 86400.0


def day_of(times: np.ndarray, zone: Any) -> np.ndarray:
    """The calendar day (YYYY-MM-DD) of each time, in the zone."""
    stamps = pd.to_datetime(times, unit="s", utc=True).tz_convert(zone)
    return np.asarray(stamps.strftime("%Y-%m-%d"))


def midnights(days: np.ndarray, zone: Any) -> np.ndarray:
    """The time of the midnight that starts each day."""
    return np.array([pd.Timestamp(d).tz_localize(zone).timestamp() for d in days])


def variable_peaks(environment: Table, variable: str, zone: Any) -> dict[str, float]:
    """The time of each day's maximum of a variable (hourly medians)."""
    frame = environment.data.to_pandas()
    if variable not in frame:
        raise Problem(
            f"The environment has no {variable}.",
            why="It has "
            f"{', '.join(c for c in frame.columns if c not in ('t', 'node'))}.",
            fix="Choose one of those in Variable.",
        )
    frame = frame[["t", variable]].dropna()
    hours = np.floor(frame["t"].to_numpy(float) / 3600) * 3600
    hourly = frame.groupby(hours)[variable].median()
    days = day_of(hourly.index.to_numpy(float), zone)
    out: dict[str, float] = {}
    for day in sorted(set(days)):
        mine = hourly[days == day]
        if len(mine) >= 0.8 * 24:
            out[str(day)] = float(mine.idxmax()) + 1800
    return out


def references_of(
    cycles: pd.DataFrame,
    days: Table | None,
    environment: Table | None,
    params: dict[str, Any],
    zone: Any,
) -> dict[str, np.ndarray]:
    """For each reference, its time on the day of each cycle (NaN: none)."""
    day = day_of(cycles["t_max"].to_numpy(float), zone)
    out = {"clock": midnights(day, zone)}
    if days is not None:
        table = days.data.to_pandas()
        if "day" not in table:
            raise Problem(
                "The days table has no column 'day'.",
                why="Dawn and dusk are read day by day.",
                fix="Link the Days output of Derived environment.",
            )
        by_day = table.set_index(table["day"].astype(str))
        observed = (
            by_day["light_observed_h"]
            if "light_observed_h" in by_day
            else pd.Series(24.0, index=by_day.index)
        )
        for column, name, needs_light in (
            ("sunrise", "sunrise", False),
            ("sunset", "sunset", False),
            ("first_light", "first light", True),
            ("last_light", "last light", True),
        ):
            if column not in by_day:
                continue
            values: list[float] = []
            for d in day:
                if d not in by_day.index:
                    values.append(np.nan)
                    continue
                if needs_light and float(observed.get(d, 0.0)) < params["light_hours"]:
                    values.append(np.nan)
                    continue
                values.append(float(by_day.at[d, column]))
            if np.isfinite(values).sum() >= 6:
                out[name] = np.asarray(values, dtype=float)
    if environment is not None and params["variable"].strip():
        peaks = variable_peaks(environment, params["variable"].strip(), zone)
        times = np.array([peaks.get(d, np.nan) for d in day])
        if np.isfinite(times).sum() >= 6:
            out[f"peak of {params['variable'].strip()}"] = times
    return out


def anchor(
    t_max: np.ndarray,
    reference: np.ndarray,
    weights: np.ndarray,
    name: str,
    permutations: int,
    rng: np.random.Generator,
) -> dict[str, Any]:
    """Coherence of the phases relative to one reference, and its null."""
    known = np.isfinite(reference)
    angles = 2 * np.pi * np.mod(t_max[known] - reference[known], DAY) / DAY
    w = weights[known]
    r = resultant(angles, w)
    row = {
        "reference": name,
        "cycles": int(known.sum()),
        "r": r,
        "offset_h": mean_direction(angles, w) / (2 * np.pi) * 24,
        "null_p95": np.nan,
        "p": np.nan,
    }
    if permutations and known.sum() >= 3:
        null = np.empty(permutations)
        for k in range(permutations):
            if name == "clock":
                null[k] = resultant(rng.uniform(0, 2 * np.pi, len(angles)), w)
            else:
                shuffled = rng.permutation(reference[known])
                # the reference's time of day, moved onto the cycle's own day
                moved = (
                    np.mod(shuffled, DAY)
                    - np.mod(reference[known], DAY)
                    + reference[known]
                )
                null[k] = resultant(
                    2 * np.pi * np.mod(t_max[known] - moved, DAY) / DAY, w
                )
        row["p"] = empirical_p(r, null)
        row["null_p95"] = float(np.percentile(null, 95))
    return row


def reference_words(name: str) -> Any:
    """A reference's name, as words the report can translate."""
    if name.startswith("peak of "):
        return say("the peak of {variable}", variable=name[len("peak of ") :])
    words = {
        "clock": say("the clock"),
        "sunrise": say("sunrise"),
        "sunset": say("sunset"),
        "first light": say("first light"),
        "last light": say("last light"),
    }
    return words.get(name, name)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Express the phases relative to every reference, against their shuffles."""
    cycles = cycles_of(inputs["cycles"])
    periods = cycles["period_h"].astype(float)
    if not periods.between(20, 28).all():
        raise Problem(
            f"The cycles are of {periods.median():.4g} h.",
            why="The references (clock, dawn, dusk) are daily: they anchor "
            "only cycles of 20 to 28 hours.",
            fix="Use Phase anchors on a daily rhythm (Rhythm fit with the "
            "circadian preset).",
        )
    zone = zone_of(params["zone"])
    rng = np.random.default_rng(ctx.seed)
    rows = []
    channels = sorted(set(cycles["channel"]))
    for k, channel in enumerate(channels):
        ctx.progress(k / len(channels), channel)
        mine = (
            cycles[cycles["channel"] == channel]
            .sort_values("t_max")
            .reset_index(drop=True)
        )
        if len(mine) < 6:
            ctx.log(f"{channel}: only {len(mine)} cycles; not tested")
            continue
        t_max = mine["t_max"].to_numpy(float)
        weights = weights_of(mine["amplitude"].to_numpy(), params["weighted"])
        refs = references_of(
            mine, inputs.get("days"), inputs.get("environment"), params, zone
        )
        angles = mine["phase"].to_numpy(float)
        slopes = slopes_for(DAY, 3600.0, float(t_max[-1] - t_max[0]))
        bound = best_drift(t_max - t_max[0], angles, weights, slopes, DAY).coherence
        clock_angles = 2 * np.pi * np.mod(t_max - refs["clock"], DAY) / DAY
        for name, reference in refs.items():
            row = anchor(t_max, reference, weights, name, params["permutations"], rng)
            known = np.isfinite(reference)
            row["r_clock_same_days"] = resultant(clock_angles[known], weights[known])
            row["r_bound"] = bound
            row["channel"] = channel
            rows.append(row)
    if not rows:
        raise Problem(
            "No channel has six cycles with a phase.",
            why="An anchor is judged over several days: six cycles at least.",
            fix="Use a longer recording, or relax Phase over time.",
        )
    table = pd.DataFrame(rows)
    table = table[["channel"] + [c for c in table.columns if c != "channel"]]
    tested = table["p"].notna()
    table["q"] = np.nan
    if tested.any():
        table.loc[tested, "q"] = benjamini_hochberg(table.loc[tested, "p"].to_numpy())
    table["beyond_chance"] = tested & (table["q"] < params["alpha"])
    best_of: dict[str, str] = {}
    for channel, part in table[table["beyond_chance"]].groupby("channel"):
        best_of[str(channel)] = str(
            part.sort_values("r", ascending=False)["reference"].iloc[0]
        )
    table["anchor"] = [
        best_of.get(c) == r
        for c, r in zip(table["channel"], table["reference"], strict=True)
    ]
    judged = len(set(table.loc[tested, "channel"]))
    outcome = (
        "not tested"
        if judged == 0
        else f"phase anchored beyond chance in {len(best_of)} of {judged} channel(s)"
    )
    verdict = Verdict(
        test="phase coherence relative to each reference, against the reference "
        "shuffled among the days",
        outcome=outcome,
        statistic=float(table.loc[table["anchor"], "r"].max()) if best_of else None,
        p=float(table.loc[table["anchor"], "q"].min()) if best_of else None,
        caveats=tuple(f"{c}: {r}" for c, r in best_of.items()),
        power_checked=True,
        correction="Benjamini-Hochberg" if len(table) > 1 else "",
    )
    paragraphs = [
        say(
            "The time of the rhythm's maximum, cycle by cycle, relative to {refs}: "
            "{outcome}.",
            refs=", ".join(sorted(set(table["reference"]))),
            outcome=say("not tested")
            if judged == 0
            else say(
                "phase anchored beyond chance in {found} of {judged} channel(s)",
                found=len(best_of),
                judged=judged,
            ),
        )
    ]
    for name, chosen in best_of.items():
        line = table[(table["channel"] == name) & (table["reference"] == chosen)].iloc[
            0
        ]
        paragraphs.append(
            say(
                "{channel}: the steadiest reference is {reference}, the maximum "
                "{offset:.1f} h after it, R = {r:.2f} (clock on the same days "
                "{clock:.2f}, steady drift removed {bound:.2f}; q = {q:.3g}).",
                channel=name,
                reference=reference_words(chosen),
                offset=line["offset_h"],
                r=line["r"],
                clock=line["r_clock_same_days"],
                bound=line["r_bound"],
                q=line["q"],
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Phase anchors: {label}", label=", ".join(channels)),
        subject=", ".join(channels),
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Channels with an anchor"),
                say("{found} of {judged}", found=len(best_of), judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"anchors": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    anchors = dict.fromkeys(best_of.values())
    ctx.headline(
        "Not tested: too few cycles with a phase"
        if judged == 0
        else f"The rhythm keeps time with {plain.listing(anchors, 2)} in "
        f"{plain.share(len(best_of), judged, 'channel')}, beyond chance"
        if best_of
        else f"The rhythm keeps time with none of the references "
        f"({plain.counted(judged, 'channel')})"
    )
    return {
        "anchors": Table.of(table, {"offset_h": "h"}, label=", ".join(channels)),
        "verdict": verdict,
        "section": section,
    }


def synthetic(
    anchored_to_sunset: bool, seed: int, days: int = 120
) -> tuple[Table, Table]:
    """Cycles whose maximum follows sunset (moving by hours) or the clock."""
    from datetime import UTC, datetime

    rng = np.random.default_rng(seed)
    start = datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    rows, sky = [], []
    for k in range(days):
        midnight = start + k * DAY
        sunset = midnight + 3600 * (
            16.8 + 2.2 * np.sin(np.pi * k / 180)
        )  # winter to spring
        sunrise = midnight + 3600 * (7.8 - 1.6 * np.sin(np.pi * k / 180))
        sky.append(
            {
                "day": datetime.fromtimestamp(midnight, tz=UTC).strftime("%Y-%m-%d"),
                "sunrise": sunrise,
                "sunset": sunset,
            }
        )
        if rng.random() < 0.15:
            continue
        base = sunset + 2 * 3600 if anchored_to_sunset else midnight + 19 * 3600
        t_max = base + rng.normal(0, 1.2 * 3600)
        phase = 2 * np.pi * np.mod(t_max - midnight, DAY) / DAY
        rows.append(
            {
                "channel": "channel",
                "cycle": k,
                "t_start": midnight,
                "t_end": midnight + DAY,
                "t_max": t_max,
                "phase": phase,
                "phase_h": phase / (2 * np.pi) * 24,
                "amplitude": 1.0,
                "coverage": 1.0,
                "period_h": 24.0,
            }
        )
    return Table.of(pd.DataFrame(rows), label="synthetic"), Table.of(
        pd.DataFrame(sky), label="synthetic"
    )


def power(ctx: Context) -> PowerResult:
    """Phases that follow sunset are anchored to sunset; to the clock, to the clock."""
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for to_sunset in (True, False):
            cycles, days = synthetic(to_sunset, seed)
            frame = cycles_of(cycles)
            t_max = frame["t_max"].to_numpy(float)
            refs = references_of(
                frame, days, None, {"light_hours": 20.0, "variable": ""}, "UTC"
            )
            rows = {
                name: anchor(t_max, ref, np.ones(len(t_max)), name, 200, rng)
                for name, ref in refs.items()
            }
            winner = max(
                (r for r in rows.values() if r["p"] < 0.05),
                key=lambda r: r["r"],
                default=None,
            )
            expected = "sunset" if to_sunset else "clock"
            found += int(winner is not None and winner["reference"] == expected)
    return ctx.power_result(6, found, minimum=5, detail="the true anchor found")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Four months of cycles whose maximum comes two hours after sunset."""
    cycles, days = synthetic(True, 1)
    return {"cycles": cycles, "days": days}, {"permutations": 300, "zone": "UTC"}
