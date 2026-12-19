# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the activity does around events: the average response, against chance.

Given an activity (from *Activity index*) and any events (environmental
transitions, waterings, the lights of an experiment, events of another
channel), the node cuts the activity from *Before* to *After* around each
event, takes away its level before the event (*Subtract the level
before*), and averages: the **response**. Its size is the mean after the
event minus the mean before, averaged over the events.

**Against chance.** The same number of moments is drawn many times
(*Draws*), and the same response measured around them: the p value says
how often chance does as well (two-sided, empirical). Two ways of drawing:

* **random instants**: any moment where a whole window fits inside one
  segment;
* **same hour, other days**: each event moved by a whole number of days
  (up to *Days around*), so the moments drawn keep its time of day. Use
  this for events that come at a fixed time of day (dawn, dusk, a lamp on
  a timer): otherwise a daily rhythm of the activity, present whether or
  not the event matters, passes for a response.

Windows are taken on the activity's grid and never across a gap; an event
whose window is less than *Least share observed* present is left out.
With several channels the p values are corrected together
(Benjamini-Hochberg; guardrail ``fdr.default``).

Two more questions, when the events allow them:

* **dose and response**: when the events carry a ``strength`` (as
  *Environmental transitions* give) or an ``amplitude_uv``, the Spearman
  correlation between the size of each event and the size of the change
  after it (both taken without sign, so that rises and falls count alike);
* **asymmetry**: when the events have two directions (``direction`` or
  ``polarity``, +1 and -1, such as light on and light off, drying and
  wetting), the responses of the two kinds are measured apart and their
  difference tested by exchanging the labels at random. Physical processes
  are rarely symmetric: wetting is usually slower than drying.

Besides the table channel by channel, the node hands on the average
curves with the band chance gives (2.5th to 97.5th percentile of the
curves of the draws), ready to plot.

Review of the station's ``hygroscopic_test.py``: the superposed average
and the random-instant null are the station's; added are windows that do
not cross gaps, the null at the same hour on other days, a two-sided
p value with correction for several channels, and the dose and the
asymmetry as tests rather than readings of the curves.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from mycelia_sdk import Context, Events, PowerResult, Problem, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.nulls import benjamini_hochberg, empirical_p
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._shared import Activity, activity_of

NODE = {
    "id": "mycelia.environment.response_around_events",
    "name": "Response around events",
    "category": "Environment",
    "summary": {
        "does": (
            "Averages the activity around events and compares it with random moments."
        ),
        "when": (
            "When you want to know whether something (light, "
            "watering) is followed by a response."
        ),
        "gives": "The average response, its curve, and whether it beats chance.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "chree1913",
            "role": "method",
            "note": "the superposed average of the activity around many events",
        },
        {
            "key": "spearman1904",
            "role": "method",
            "note": "whether larger changes bring larger responses",
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across channels",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "p values from the moments drawn, counting the observed events",
        },
    ],
    "inputs": {
        "activity": {
            "type": "Table",
            "label": "Activity",
            "description": (
                "How active the signal is, window by window, as Activity "
                "index gives it."
            ),
        },
        "events": {
            "type": "Events",
            "label": "Events",
            "description": (
                "The events to look around: watering, light switched on, "
                "transitions of the environment, and so on."
            ),
        },
    },
    "outputs": {
        "responses": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: the average response, whether it "
                "beats chance, whether bigger events give bigger "
                "responses."
            ),
        },
        "curves": {
            "type": "Table",
            "label": "Average curves",
            "description": (
                "The average activity before and after the events, with "
                "the band chance would give."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the activity responds to the events beyond "
                "chance, in any channel."
            ),
            "answers": {
                "a response beyond chance in k of n channels": (
                    "The activity responds to the "
                    "events beyond chance in k of the n"
                    " channels (0 of n: in none)."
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
        "before_h": {
            "type": "float",
            "default": 3.0,
            "min": 0.0,
            "unit": "h",
            "label": "Before",
            "description": "How long before each event to look.",
        },
        "after_h": {
            "type": "float",
            "default": 3.0,
            "min": 0.0,
            "unit": "h",
            "label": "After",
            "description": "How long after each event to look.",
        },
        "baseline": {
            "type": "bool",
            "default": True,
            "label": "Subtract the level before",
            "description": (
                "Measure the response from the level just before each event."
            ),
        },
        "null": {
            "type": "choice",
            "default": "random instants",
            "choices": ["random instants", "same hour, other days"],
            "label": "Chance drawn as",
            "description": (
                "How chance is drawn: random moments, or the same hour on"
                " other days (fairer when activity has a daily rhythm)."
            ),
        },
        "days_around": {
            "type": "int",
            "default": 7,
            "min": 1,
            "label": "Days around (same hour, other days)",
            "description": (
                "For 'same hour, other days': how many days before and "
                "after to draw from."
            ),
        },
        "draws": {
            "type": "int",
            "default": 1000,
            "min": 0,
            "label": "Draws",
            "description": "How many random sets of moments make the chance to beat.",
        },
        "min_events": {
            "type": "int",
            "default": 5,
            "min": 1,
            "label": "Fewest events to test",
            "description": "Fewer events than this are not tested.",
        },
        "min_coverage": {
            "type": "float",
            "default": 0.8,
            "min": 0.0,
            "max": 1.0,
            "label": "Least share observed",
            "description": (
                "The least share of a window that must have samples; "
                "emptier windows are left out."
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
        "fdr": {
            "type": "bool",
            "default": True,
            "label": "Correct for several channels (Benjamini-Hochberg)",
            "description": (
                "With several tests at once, keep the share of false "
                "findings under the significance (Benjamini-Hochberg). "
                "Leave it on."
            ),
        },
    },
    "guardrails": ["fdr.default", "segments.declared"],
    "power_check": "power",
    "example": "example",
}

PERMUTATIONS = 2000
"""Exchanges of the labels for the asymmetry test."""


class Windows:
    """The windows of one channel's activity around chosen grid positions."""

    def __init__(
        self, series: Activity, before: int, after: int, min_coverage: float
    ) -> None:
        self.series = series
        self.before, self.after = before, after
        self.offsets = np.arange(-before, after + 1)
        n = len(series.values)
        known = np.isfinite(series.values)
        valid = np.zeros(n, dtype=bool)
        width = before + after + 1
        for centre in range(before, n - after):
            part = slice(centre - before, centre + after + 1)
            segments = series.segment[part][known[part]]
            if (
                known[part].sum() >= min_coverage * width
                and known[centre - before : centre].any()
                and known[centre + 1 : centre + after + 1].any()
                and len(segments)
                and np.all(segments == segments[0])
            ):
                valid[centre] = True
        self.valid = valid
        self.centres = np.flatnonzero(valid)

    def position(self, when: float) -> int:
        """The grid position nearest to a time."""
        return int(np.rint((when - self.series.t[0]) / self.series.step))

    def cut(self, positions: np.ndarray, baseline: bool) -> np.ndarray:
        """One row per position: the window, less its level before if asked."""
        if not len(positions):
            return np.empty((0, len(self.offsets)))
        rows = self.series.values[positions[:, None] + self.offsets[None, :]]
        if baseline and self.before:
            level = np.nanmean(rows[:, : self.before], axis=1)
            rows = rows - level[:, None]
        return np.asarray(rows)

    def responses(self, rows: np.ndarray) -> np.ndarray:
        """Each window's mean after minus mean before."""
        after = np.nanmean(rows[:, self.before + 1 :], axis=1) if self.after else 0.0
        before = np.nanmean(rows[:, : self.before], axis=1) if self.before else 0.0
        return np.asarray(after - before)


def draw_positions(
    windows: Windows,
    events: np.ndarray,
    null: str,
    days_around: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Positions drawn by chance, as many as the events (fewer if shifts fail)."""
    if null == "random instants":
        return np.asarray(rng.choice(windows.centres, size=len(events), replace=True))
    day = int(np.rint(86400 / windows.series.step))
    shifts = np.array([k for k in range(-days_around, days_around + 1) if k != 0])
    out = []
    for position in events:
        candidates = position + shifts * day
        inside = (candidates >= 0) & (candidates < len(windows.valid))
        candidates = candidates[inside]
        candidates = candidates[windows.valid[candidates]]
        if len(candidates):
            out.append(int(rng.choice(candidates)))
    return np.asarray(out, dtype=np.int64)


def respond(
    series: Activity,
    times: np.ndarray,
    strength: np.ndarray | None,
    direction: np.ndarray | None,
    params: dict[str, Any],
    rng: np.random.Generator,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """One channel: the response, its p, dose and asymmetry, and the curves."""
    before = int(np.rint(params["before_h"] * 3600 / series.step))
    after = int(np.rint(params["after_h"] * 3600 / series.step))
    windows = Windows(series, before, after, params["min_coverage"])
    positions = np.array([windows.position(x) for x in times], dtype=np.int64)
    inside = (positions >= 0) & (positions < len(windows.valid))
    used = np.zeros(len(times), dtype=bool)
    used[inside] = windows.valid[positions[inside]]
    cell: dict[str, Any] = {
        "channel": series.channel,
        "events": len(times),
        "used": int(used.sum()),
        "response": np.nan,
        "p": np.nan,
        "dose_rho": np.nan,
        "dose_p": np.nan,
        "response_up": np.nan,
        "response_down": np.nan,
        "asymmetry_p": np.nan,
    }
    if used.sum() < params["min_events"]:
        return cell, pd.DataFrame()
    mine = positions[used]
    rows = windows.cut(mine, params["baseline"])
    each = windows.responses(rows)
    cell["response"] = float(np.nanmean(each))
    curves = [("all", np.nanmean(rows, axis=0))]
    null_curves, null_sizes = [], []
    for _ in range(params["draws"]):
        drawn = draw_positions(
            windows, mine, params["null"], params["days_around"], rng
        )
        if len(drawn) < params["min_events"]:
            continue
        cut = windows.cut(drawn, params["baseline"])
        null_sizes.append(float(np.nanmean(windows.responses(cut))))
        null_curves.append(np.nanmean(cut, axis=0))
    if null_sizes:
        sizes = np.abs(np.asarray(null_sizes))
        cell["p"] = empirical_p(abs(cell["response"]), sizes)
    low = (
        np.percentile(np.vstack(null_curves), 2.5, axis=0)
        if null_curves
        else np.full(len(windows.offsets), np.nan)
    )
    high = (
        np.percentile(np.vstack(null_curves), 97.5, axis=0)
        if null_curves
        else np.full(len(windows.offsets), np.nan)
    )
    if strength is not None:
        dose = np.abs(strength[used])
        size = np.abs(each)
        good = np.isfinite(dose) & np.isfinite(size)
        if good.sum() >= 8 and np.ptp(dose[good]) > 0:
            rho, p = stats.spearmanr(dose[good], size[good])
            cell["dose_rho"], cell["dose_p"] = float(rho), float(p)
    if direction is not None:
        kinds = np.sign(direction[used])
        up, down = kinds > 0, kinds < 0
        if up.sum() >= params["min_events"] and down.sum() >= params["min_events"]:
            cell["response_up"] = float(np.nanmean(each[up]))
            cell["response_down"] = float(np.nanmean(each[down]))
            observed = abs(cell["response_up"] - cell["response_down"])
            exchanged = np.empty(PERMUTATIONS)
            for k in range(PERMUTATIONS):
                labels = rng.permutation(kinds)
                exchanged[k] = abs(
                    np.nanmean(each[labels > 0]) - np.nanmean(each[labels < 0])
                )
            cell["asymmetry_p"] = empirical_p(observed, exchanged)
            curves.append(("upward", np.nanmean(rows[up], axis=0)))
            curves.append(("downward", np.nanmean(rows[down], axis=0)))
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "channel": series.channel,
                    "events": kind,
                    "offset_h": windows.offsets * series.step / 3600,
                    "response": curve,
                    "chance_low": low,
                    "chance_high": high,
                }
            )
            for kind, curve in curves
        ],
        ignore_index=True,
    )
    return cell, frame


def event_columns(
    events: Events,
) -> tuple[pd.DataFrame, np.ndarray | None, np.ndarray | None]:
    """The events, their strength (if any) and their direction (if any)."""
    frame = events.data.to_pandas()
    if "t_start" not in frame:
        raise Problem(
            "These events have no time.",
            why="The node reads the environment around each event's start "
            "(column 't_start').",
            fix="Link events made by an event node of MYCELIA.",
        )
    strength = None
    for column in ("strength", "amplitude_uv"):
        if column in frame:
            strength = frame[column].to_numpy(dtype=float)
            break
    direction = None
    for column in ("direction", "polarity"):
        if column in frame and set(np.sign(frame[column].dropna())) >= {-1, 1}:
            direction = frame[column].to_numpy(dtype=float)
            break
    return frame, strength, direction


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The response of every channel around the events."""
    activity: Table = inputs["activity"]
    events: Events = inputs["events"]
    series = activity_of(activity)
    frame, strength, direction = event_columns(events)
    if params["before_h"] == 0 and params["baseline"]:
        raise Problem(
            "There is no level before the events to subtract.",
            why="The response is measured against the level just before each "
            "event: Before gives how long that is.",
            fix="Give a time in Before (for example 1 h), or choose not to "
            "subtract it.",
        )
    per_channel = "channel" in frame and bool(
        set(frame["channel"].astype(str)) & {s.channel for s in series}
    )
    ctx.guard(
        "fdr.default",
        params["fdr"] or len(series) == 1,
        f"{len(series)} channels tested without correcting for their number",
    )
    rng = np.random.default_rng(ctx.seed)
    cells, curves = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        mine = (
            (frame["channel"].astype(str) == one.channel).to_numpy()
            if per_channel
            else np.ones(len(frame), dtype=bool)
        )
        cell, curve = respond(
            one,
            frame["t_start"].to_numpy(dtype=float)[mine],
            strength[mine] if strength is not None else None,
            direction[mine] if direction is not None else None,
            params,
            rng,
        )
        cells.append(cell)
        if len(curve):
            curves.append(curve)
        if cell["used"] < cell["events"]:
            ctx.log(
                f"{one.channel}: {cell['used']} of {cell['events']} events have a "
                "whole "
                "window of activity around them"
            )
    table = pd.DataFrame(cells)
    tested = table["p"].notna()
    table["q"] = np.nan
    if tested.any():
        p = table.loc[tested, "p"].to_numpy()
        table.loc[tested, "q"] = benjamini_hochberg(p) if params["fdr"] else p
    table["responds"] = tested & (table["q"] < params["alpha"])
    found, judged = int(table["responds"].sum()), int(tested.sum())
    outcome = (
        "not tested"
        if judged == 0
        else f"a response beyond chance in {found} of {judged} channel(s)"
    )
    verdict = Verdict(
        test=f"superposed average against {params['null']}, empirical p, two-sided",
        outcome=outcome,
        statistic=float(table.loc[tested, "response"].abs().max()) if judged else None,
        p=float(table.loc[tested, "q"].min()) if judged else None,
        caveats=(
            ("events at a fixed time of day: prefer 'same hour, other days'",)
            if params["null"] == "random instants"
            else ()
        ),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] and len(series) > 1 else "",
    )
    unit = activity.units.get("activity", "")
    paragraphs = [
        say(
            "Activity from {before:g} h before to {after:g} h after {n} events of "
            "{label}, compared with {draws} draws of {null}: {outcome}.",
            before=params["before_h"],
            after=params["after_h"],
            n=len(frame),
            label=events.label,
            draws=params["draws"],
            null=params["null"],
            outcome=say("not tested")
            if judged == 0
            else say(
                "a response beyond chance in {found} of {judged} channel(s)",
                found=found,
                judged=judged,
            ),
        )
    ]
    for _, row in table[tested].iterrows():
        paragraphs.append(
            say(
                "{channel}: mean change {response:+.4g} {unit} after the event, over "
                "{used} events (q = {q:.3g}).",
                channel=row["channel"],
                response=row["response"],
                unit=unit,
                used=int(row["used"]),
                q=row["q"],
            )
        )
        if np.isfinite(row["dose_rho"]):
            paragraphs.append(
                say(
                    "{channel}: larger events, larger responses? Spearman rho = "
                    "{rho:+.2f} (p = {p:.3g}).",
                    channel=row["channel"],
                    rho=row["dose_rho"],
                    p=row["dose_p"],
                )
            )
        if np.isfinite(row["asymmetry_p"]):
            paragraphs.append(
                say(
                    "{channel}: {up:+.4g} after upward events, {down:+.4g} after "
                    "downward ones (difference p = {p:.3g}).",
                    channel=row["channel"],
                    up=row["response_up"],
                    down=row["response_down"],
                    p=row["asymmetry_p"],
                )
            )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Response around events: {label}", label=events.label),
        subject=activity.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Response around {label}", label=events.label),
                say("{found} of {judged} channel(s)", found=found, judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"responses": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    ctx.headline(
        "Not tested: too few events with activity around them"
        if judged == 0
        else f"The activity responds to the events, beyond chance, in "
        f"{plain.share(found, judged, 'channel')}"
        if found
        else "No response to the events beyond chance "
        f"({plain.counted(judged, 'channel')} tested)"
    )
    curves_frame = (
        pd.concat(curves, ignore_index=True)
        if curves
        else pd.DataFrame(
            columns=[
                "channel",
                "events",
                "offset_h",
                "response",
                "chance_low",
                "chance_high",
            ]
        )
    )
    return {
        "responses": Table.of(table, {"response": unit}, label=activity.label),
        "curves": Table.of(
            curves_frame,
            {
                "offset_h": "h",
                "response": unit,
                "chance_low": unit,
                "chance_high": unit,
            },
            label=activity.label,
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(effect: float, seed: int, days: int = 14) -> tuple[Table, Events]:
    """Activity every 10 minutes, a daily rhythm; +effect for 2 h after each event."""
    rng = np.random.default_rng(seed)
    step = 600.0
    start = 1_764_547_200.0
    n = int(days * 86400 / step)
    t = start + step / 2 + step * np.arange(n)
    hours = (t - start) / 3600
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.8 * noise[i - 1] + shocks[i]
    values = 0.3 * noise + np.sin(2 * np.pi * (hours - 3) / 24)
    when = start + 3600 * np.sort(rng.uniform(12, days * 24 - 12, 30))
    for x in when:
        values[(t > x) & (t <= x + 7200)] += effect
    direction = np.where(np.arange(30) % 2 == 0, 1, -1)
    activity = pd.DataFrame(
        {
            "t": t,
            "t_start": t - step / 2,
            "t_end": t + step / 2,
            "activity": values,
            "coverage": 1.0,
            "segment": 0,
            "channel": "channel",
        }
    )
    events = Events.of(
        {
            "t_start": when,
            "t_end": when,
            "direction": direction,
            "strength": rng.uniform(1, 3, 30),
        },
        label="synthetic events",
    )
    return Table.of(
        activity, {"activity": "µV"}, label="synthetic", step_s=step
    ), events


def power(ctx: Context) -> PowerResult:
    """A response under the daily swing is found; none is not invented."""
    params = {
        "before_h": 3.0,
        "after_h": 3.0,
        "baseline": True,
        "null": "random instants",
        "days_around": 7,
        "draws": 300,
        "min_events": 5,
        "min_coverage": 0.8,
    }
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for effect in (0.8, 0.0):
            activity, events = synthetic(effect, seed)
            cell, _ = respond(
                activity_of(activity)[0],
                events.column("t_start").astype(float),
                None,
                None,
                params,
                rng,
            )
            found += int((cell["p"] < 0.05) == (effect > 0))
    return ctx.power_result(6, found, minimum=5, detail="response found, none not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two weeks of activity rising for two hours after each of thirty events."""
    activity, events = synthetic(0.8, 1)
    return {"activity": activity, "events": events}, {"draws": 300}
