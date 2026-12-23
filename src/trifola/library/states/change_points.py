# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""When the level of the state changes, and whether the environment changed then.

A *change point* is a moment after which the series settles at another
level and stays there: not a peak, not a slow drift, but a new regime. The
node looks for them in each channel of an activity (the *State index*, an
*Activity index*, any such series) by binary segmentation: the split that
best separates two levels, weighted by the length of both sides
(n1·n2/n · (mean1 - mean2)² / variance), then the same within each side, up
to *Most changes*, each side at least *Shortest stretch* long.

**The test.** A series of plants and fungi wanders slowly: any split of a
correlated series separates two different means, and permuting the order
(as the station did) destroys exactly the correlation that makes this
happen, so it calls ordinary wandering a change. Each split is tested here
against copies of the stretch with its spectrum and random phases (drawn
once across the gaps): a change must be a sharper step than the series'
own wandering makes. The copies keep the step's power too, so the test is
cautious rather than eager: copies of the stretch *without* the step were
tried and passed red noise for a change one time in four, since removing
the best split removes the very wandering that produced it.

**Changes of the environment.** With an *Environment*, the same search runs
on the daily mean and the daily range of each *Variable* and on their first
principal component (a change of regime moves several variables together:
from cloudy and mild to clear and frosty, the range of temperature may
change more than its mean). The changes of the state are then compared with
those of the environment: the mean distance, in days, from each change of
the state to the nearest change of the environment, against the changes of
the state placed on random days. With few changes the test cannot reach
significance even when they coincide exactly; the node says so
(``p_floor``, the smallest p possible), so that a p above the threshold is
not read as a denial.

What it cannot say: which variable caused a change. A change of weather
moves several together, and one event cannot separate them; many
independent transitions can.

A change that falls in the gap between two segments is marked
(``between_segments``): a new installation also changes the level.

Review of the station's ``regime_transition_test.py`` (and the change
points of ``phase_changepoint_analysis.py``): the same statistic, the
same search on each variable and on their composite, the same coincidence
test with its floor. Changed: the null keeps the series' correlation
(permutations ignored it); several changes are sought, not one; changes
of the state are found on any series, not only on the phase.
"""

import itertools
from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, PowerResult, Problem, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.activity import Activity, series_of
from trifola_sdk.nulls import bridged_surrogate, empirical_p
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

NODE = {
    "id": "trifola.states.change_points",
    "name": "Change points",
    "category": "States",
    "summary": {
        "does": (
            "Finds when the level changes for good, and whether the "
            "environment changed then."
        ),
        "when": "When the organism seems to switch from one state to another.",
        "gives": "The changes, the levels, and whether they beat chance.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "scott1974",
            "role": "adapted",
            "note": (
                "binary segmentation by the split that best separates two means; "
                "here tested against surrogates"
            ),
        },
        {
            "key": "theiler1992",
            "role": "method",
            "note": "copies of each stretch with its spectrum and random phases",
        },
        {
            "key": "jolliffe2016",
            "role": "method",
            "note": "the first principal component of the environment's variables",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": (
                "p values from the copies and the random days, counting the observed"
            ),
        },
    ],
    "inputs": {
        "activity": {
            "type": "Table",
            "label": "Activity (or index)",
            "optional": True,
            "description": (
                "How active the signal is, window by window, as Activity "
                "index gives it (State index works too). Link this, or "
                "the signal itself."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Signals",
            "optional": True,
            "description": (
                "Several channels to work on together; link this or Signal."
            ),
        },
        "recording": {
            "type": "Recording",
            "label": "Signal",
            "optional": True,
            "description": (
                "One channel to work on, if you have no activity table; "
                "link this or Signals."
            ),
        },
        "environment": {
            "type": "Table",
            "label": "Environment",
            "optional": True,
            "description": (
                "Readings of the surroundings, as Load environment gives "
                "them; optional, to set the result beside the conditions."
            ),
        },
    },
    "outputs": {
        "changes": {
            "type": "Table",
            "label": "Changes",
            "description": (
                "One row per lasting change: when, level before and after, how sure."
            ),
        },
        "levels": {
            "type": "Table",
            "label": "Levels",
            "description": "The activity the changes were found in.",
        },
        "environment_changes": {
            "type": "Table",
            "label": "Changes of the environment",
            "description": "The changes of the environment, to set beside them.",
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": "Whether the level changes for good, beyond chance.",
            "answers": {
                "k changes of level": (
                    "The level changes for good k times, beyond chance."
                ),
                "no change of level": "No lasting change of level beyond chance.",
            },
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "shortest_h": {
            "type": "float",
            "default": 24.0,
            "min": 0.001,
            "unit": "h",
            "label": "Shortest stretch",
            "description": "The shortest stretch between two changes.",
        },
        "max_changes": {
            "type": "int",
            "default": 3,
            "min": 1,
            "max": 20,
            "label": "Most changes",
            "description": "The most changes looked for.",
        },
        "variables": {
            "type": "str",
            "default": "temperature_c, humidity_pct, light_lux",
            "label": "Environment variables (separated by commas)",
            "description": (
                "Which environmental readings to use, separated by "
                "commas, by column name."
            ),
        },
        "surrogates": {
            "type": "int",
            "default": 199,
            "min": 19,
            "label": "Surrogates",
            "description": (
                "How many shuffled copies of the data make the chance to "
                "beat. More: a finer p value, a longer run."
            ),
        },
        "alpha": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 1.0,
            "label": "Significance",
            "description": (
                "How small the chance must be to call a result real: 0.05"
                " means less than one time in twenty by chance."
            ),
        },
    },
    "guardrails": ["segments.declared"],
    "power_check": "power",
    "example": "example",
}

CHANGE_COLUMNS = [
    "channel",
    "t",
    "t_last_before",
    "t_first_after",
    "level_before",
    "level_after",
    "shift_in_spreads",
    "score",
    "p",
    "between_segments",
]

DRAWS = 9999
"""Random placements of the changes in the coincidence test."""


def scores(x: np.ndarray, shortest: int) -> np.ndarray:
    """The separation of every split k (shortest ≤ k ≤ n - shortest); 0 elsewhere."""
    n = len(x)
    out = np.zeros(n + 1)
    variance = float(np.var(x))
    if n < 2 * shortest or variance <= 0:
        return out
    total = np.concatenate([[0.0], np.cumsum(x)])
    k = np.arange(shortest, n - shortest + 1)
    left = total[k] / k
    right = (total[n] - total[k]) / (n - k)
    out[k] = k * (n - k) / n * (left - right) ** 2 / variance
    return out


def best_split(x: np.ndarray, shortest: int) -> tuple[int, float]:
    """The split with the highest separation, and its value."""
    s = scores(x, shortest)
    k = int(np.argmax(s))
    return k, float(s[k])


def split_p(
    grid: np.ndarray,
    where: np.ndarray,
    observed: float,
    shortest: int,
    surrogates: int,
    rng: np.random.Generator,
) -> float:
    """The p of a stretch's best split, against copies of the stretch.

    ``grid`` is the stretch on its regular grid (NaN in the holes) and
    ``where`` the positions of its values; each copy keeps the stretch's
    spectrum and its holes, and its own best split is the null.
    """
    null = np.empty(surrogates)
    for i in range(surrogates):
        copy = bridged_surrogate(grid, rng)[where]
        null[i] = best_split(copy, shortest)[1]
    return empirical_p(observed, null)


def segmentation(
    values: np.ndarray,
    shortest: int,
    most: int,
    surrogates: int,
    alpha: float,
    rng: np.random.Generator,
) -> list[tuple[int, float, float]]:
    """Changes of a series on a grid: (position among the values, score, p).

    Binary segmentation: the best split of the whole, then of each side;
    a stretch is split only if its best split passes its own test.
    """
    where = np.flatnonzero(np.isfinite(values))
    found: list[tuple[int, float, float]] = []
    queue = [(0, len(where))]
    while queue and len(found) < most:
        # the longest stretch first: it holds the strongest evidence
        queue.sort(key=lambda span: span[1] - span[0], reverse=True)
        lo, hi = queue.pop(0)
        if hi - lo < 2 * shortest:
            continue
        x = values[where[lo:hi]]
        k, score = best_split(x, shortest)
        if k == 0:
            continue
        grid = values[where[lo] : where[hi - 1] + 1]
        p = split_p(grid, where[lo:hi] - where[lo], score, shortest, surrogates, rng)
        if p > alpha:
            continue
        found.append((lo + k, score, p))
        queue.extend([(lo, lo + k), (lo + k, hi)])
    return sorted(found)


def levels_of(values: np.ndarray, cuts: list[int]) -> np.ndarray:
    """The mean of each stretch between cuts, at every value's place (NaN kept)."""
    where = np.flatnonzero(np.isfinite(values))
    out = np.full(len(values), np.nan)
    edges = [0, *cuts, len(where)]
    for a, b in itertools.pairwise(edges):
        out[where[a:b]] = values[where[a:b]].mean()
    return out


def changes_of(
    series: Activity, params: dict[str, Any], rng: np.random.Generator
) -> tuple[pd.DataFrame, np.ndarray]:
    """The changes of one channel, with the levels on either side."""
    values = np.where(series.segment >= 0, series.values, np.nan)
    shortest = max(int(np.ceil(params["shortest_h"] * 3600 / series.step)), 2)
    found = segmentation(
        values,
        shortest,
        params["max_changes"],
        params["surrogates"],
        params["alpha"],
        rng,
    )
    cuts = [k for k, _, _ in found]
    levels = levels_of(values, cuts)
    where = np.flatnonzero(np.isfinite(values))
    spread = float(np.nanstd(values - levels))
    rows = []
    for k, score, p in found:
        before, after = where[k - 1], where[k]
        rows.append(
            {
                "channel": series.channel,
                "t": float((series.t[before] + series.t[after]) / 2),
                "t_last_before": float(series.t[before]),
                "t_first_after": float(series.t[after]),
                "level_before": float(levels[before]),
                "level_after": float(levels[after]),
                "shift_in_spreads": float((levels[after] - levels[before]) / spread)
                if spread > 0
                else np.nan,
                "score": score,
                "p": p,
                "between_segments": bool(
                    series.segment[before] != series.segment[after]
                ),
            }
        )
    return pd.DataFrame(rows, columns=CHANGE_COLUMNS), levels


# ------------------------------------------------------------ environment --


def daily_summaries(environment: Table, names: list[str]) -> pd.DataFrame:
    """Daily mean and range of each variable (UTC days, half a day's readings)."""
    frame = environment.data.to_pandas()
    if "t" not in frame:
        raise Problem(
            "The table linked as the environment is not one.",
            why="An environment is a table of readings with their time in a "
            "column 't'.",
            fix="Link the output of Load environment (or Derived environment).",
        )
    present = [n for n in names if n in frame]
    if not present:
        raise Problem(
            f"The environment has none of the variables {', '.join(names)}.",
            why="The node looks for changes in each of them.",
            fix="Write the names of variables it has in Environment variables.",
        )
    frame = frame[["t", *present]].copy()
    frame["day"] = np.floor(frame["t"].to_numpy(float) / 86400).astype(np.int64)
    out = pd.DataFrame(index=pd.RangeIndex(frame["day"].min(), frame["day"].max() + 1))
    for name in present:
        counts = frame.groupby("day")[name].count()
        least = 0.5 * float(counts[counts > 0].median()) if (counts > 0).any() else 0
        grouped = frame.groupby("day")[name]
        mean = grouped.mean().where(counts >= least)
        spread = (grouped.max() - grouped.min()).where(counts >= least)
        out[f"{name} mean"] = mean
        out[f"{name} range"] = spread
    return out


def composite(summaries: pd.DataFrame) -> np.ndarray:
    """First principal component of the standardised summaries (days with half)."""
    matrix = summaries.to_numpy(float)
    enough = np.isfinite(matrix).mean(axis=1) >= 0.5
    if summaries.shape[1] < 2 or enough.sum() < 10:
        return np.full(len(summaries), np.nan)
    centre = np.nanmedian(matrix, axis=0)
    filled = np.where(np.isfinite(matrix), matrix, centre)
    scale = filled[enough].std(axis=0)
    scale[scale <= 0] = 1.0
    z = (filled - filled[enough].mean(axis=0)) / scale
    _, _, vt = np.linalg.svd(z[enough], full_matrices=False)
    weights = vt[0] if vt[0][0] >= 0 else -vt[0]
    out = np.asarray(z @ weights, dtype=float)
    out[~enough] = np.nan
    return out


def environment_changes(
    environment: Table, params: dict[str, Any], rng: np.random.Generator
) -> pd.DataFrame:
    """Changes of each daily summary and of their composite."""
    names = [v.strip() for v in params["variables"].split(",") if v.strip()]
    summaries = daily_summaries(environment, names)
    columns = {c: summaries[c].to_numpy(float) for c in summaries.columns}
    columns["composite"] = composite(summaries)
    shortest = max(int(np.ceil(params["shortest_h"] / 24)), 2)
    rows = []
    for name, values in columns.items():
        if np.isfinite(values).sum() < 2 * shortest:
            continue
        found = segmentation(
            values,
            shortest,
            params["max_changes"],
            params["surrogates"],
            params["alpha"],
            rng,
        )
        where = np.flatnonzero(np.isfinite(values))
        levels = levels_of(values, [k for k, _, _ in found])
        for k, _, p in found:
            day_before = int(summaries.index[where[k - 1]])
            day_after = int(summaries.index[where[k]])
            rows.append(
                {
                    "variable": name,
                    "t": (day_before + day_after + 1) / 2 * 86400,
                    "day": day_after,
                    "level_before": float(levels[where[k - 1]]),
                    "level_after": float(levels[where[k]]),
                    "p": p,
                }
            )
    return pd.DataFrame(
        rows, columns=["variable", "t", "day", "level_before", "level_after", "p"]
    )


def coincidence(
    days: np.ndarray, targets: np.ndarray, span: np.ndarray, rng: np.random.Generator
) -> dict[str, float]:
    """Mean distance to the nearest target, against the days drawn at random.

    ``span`` holds the days the series was observed on: the random changes
    are drawn among them.
    """
    targets = np.unique(targets)

    def distance(chosen: np.ndarray) -> np.ndarray:
        gaps = np.abs(chosen[..., None] - targets).min(axis=-1)
        return np.asarray(gaps.mean(axis=-1), dtype=float)

    observed = float(distance(days))
    drawn = rng.choice(span, size=(DRAWS, len(days)))
    null = distance(drawn)
    return {
        "distance_days": observed,
        "null_median_days": float(np.median(null)),
        "p": empirical_p(-observed, -null),
        "p_floor": max(float(np.mean(null <= 0)), 1 / (DRAWS + 1)),
    }


# -------------------------------------------------------------------- run --


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Find the changes of every channel and, if linked, of the environment."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    rng = np.random.default_rng(ctx.seed)
    found, levels = [], []
    for k, one in enumerate(series):
        ctx.progress(k / (len(series) + 1), one.channel)
        ctx.check_cancelled()
        table, level = changes_of(one, params, rng)
        found.append(table)
        keep = np.isfinite(level)
        levels.append(
            pd.DataFrame(
                {
                    "t": one.t[keep],
                    "activity": level[keep],
                    "segment": one.segment[keep],
                    "channel": one.channel,
                }
            )
        )
    changes = pd.concat(
        [f for f in found if len(f)] or [pd.DataFrame(columns=CHANGE_COLUMNS)]
    )
    changes = changes.reset_index(drop=True)
    for _, row in changes[changes["between_segments"].astype(bool)].iterrows():
        ctx.log(
            f"{row['channel']}: a change between two segments (a new installation "
            "changes the level too)"
        )
    environment = inputs.get("environment")
    outside = pd.DataFrame(
        columns=["variable", "t", "day", "level_before", "level_after", "p"]
    )
    coincidences: list[dict[str, Any]] = []
    if environment is not None:
        ctx.progress(len(series) / (len(series) + 1), "environment")
        outside = environment_changes(environment, params, rng)
        for one in series:
            mine = changes[changes["channel"] == one.channel]
            if not len(mine) or not len(outside):
                continue
            span = np.unique(
                np.floor(one.t[np.isfinite(one.values)] / 86400).astype(np.int64)
            )
            result = coincidence(
                np.floor(mine["t"].to_numpy(float) / 86400).astype(np.int64),
                outside["day"].to_numpy(np.int64),
                span,
                rng,
            )
            coincidences.append({"channel": one.channel, **result})
            near = []
            for t in mine["t"]:
                gaps = np.abs(outside["t"].to_numpy(float) - t)
                near.append(
                    (
                        str(outside["variable"].iloc[int(np.argmin(gaps))]),
                        float(gaps.min() / 86400),
                    )
                )
            changes.loc[mine.index, "nearest_environment"] = [n for n, _ in near]
            changes.loc[mine.index, "distance_days"] = [d for _, d in near]
    counts = {
        one.channel: int((changes["channel"] == one.channel).sum()) for one in series
    }
    changed = [c for c, n in counts.items() if n]
    if len(series) == 1:
        n = counts[series[0].channel]
        outcome = (
            "1 change of level"
            if n == 1
            else f"{n} changes of level"
            if n
            else "no change of level"
        )
        words = (
            say("1 change of level")
            if n == 1
            else say("{n} changes of level", n=n)
            if n
            else say("no change of level")
        )
    else:
        outcome = (
            f"changes of level in {len(changed)} of {len(series)} channels"
            if changed
            else "no change of level"
        )
        words = (
            say(
                "changes of level in {k} of {n} channels",
                k=len(changed),
                n=len(series),
            )
            if changed
            else say("no change of level")
        )
    caveats = []
    if (changes["between_segments"].astype(bool)).any():
        caveats.append("some changes fall between segments")
    for cell in coincidences:
        if cell["p_floor"] > params["alpha"]:
            caveats.append(
                f"{cell['channel']}: too few changes for the coincidence test to "
                f"reach {params['alpha']:g} (smallest p {cell['p_floor']:.3g})"
            )
    verdict = Verdict(
        test="binary segmentation of the level, each split against copies of the "
        "stretch (same spectrum, random phases)",
        outcome=outcome,
        statistic=float(changes["score"].max()) if len(changes) else None,
        p=float(changes["p"].min()) if len(changes) else None,
        caveats=tuple(caveats),
        power_checked=True,
        correction="",
    )
    paragraphs = [
        say(
            "Changes of level sought by binary segmentation (at most {most}, "
            "stretches of {shortest:g} h at least), each against copies of its "
            "stretch: {outcome}.",
            most=params["max_changes"],
            shortest=params["shortest_h"],
            outcome=words,
        )
    ]
    for _, row in changes.iterrows():
        paragraphs.append(
            say(
                "{channel}: from {before:.4g} to {after:.4g} ({shift:+.2f} "
                "spreads) between {start} and {end}, p = {p:.3g}.",
                channel=row["channel"],
                before=row["level_before"],
                after=row["level_after"],
                shift=row["shift_in_spreads"],
                start=pd.Timestamp(row["t_last_before"], unit="s").strftime(
                    "%Y-%m-%d %H:%M"
                ),
                end=pd.Timestamp(row["t_first_after"], unit="s").strftime(
                    "%Y-%m-%d %H:%M"
                ),
                p=row["p"],
            )
        )
    if environment is not None:
        paragraphs.append(
            say(
                "{n} changes in the daily means and ranges of the environment and "
                "their composite.",
                n=len(outside),
            )
        )
        for cell in coincidences:
            paragraphs.append(
                say(
                    "{channel}: the changes lie {d:.1f} days on average from the "
                    "nearest change of the environment (on random days "
                    "{null:.1f}), p = {p:.3g}; the smallest p these changes "
                    "allow is {floor:.3g}.",
                    channel=cell["channel"],
                    d=cell["distance_days"],
                    null=cell["null_median_days"],
                    p=cell["p"],
                    floor=cell["p_floor"],
                )
            )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Change points: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Changes of level"), say("{count}", count=len(changes)), key=True
            )
        ],
        verdict=verdict,
        data={
            "changes": changes.replace({np.nan: None}).to_dict("records"),
            "coincidence": coincidences,
        },
    )
    ctx.log(outcome)
    tied = sum(1 for cell in coincidences if cell["p"] <= params["alpha"])
    ctx.headline(
        (
            f"{plain.counted(len(changes), 'lasting change')} of level in "
            f"{plain.share(len(changed), len(series), 'channel')}, beyond chance"
            if changed
            else "No lasting change of level beyond chance "
            f"({plain.counted(len(series), 'channel')})"
        )
        + (
            f"; they come with changes of the environment in "
            f"{plain.share(tied, len(coincidences), 'channel')}"
            if tied
            else "; not tied to changes of the environment"
            if coincidences
            else ""
        )
    )
    step = series[0].step
    return {
        "changes": Table.of(
            changes,
            {
                "t": "s",
                "t_last_before": "s",
                "t_first_after": "s",
                "distance_days": "d",
            },
            label=label,
            coincidence=coincidences,
        ),
        "levels": Table.of(
            pd.concat(levels, ignore_index=True), {"t": "s"}, label=label, step_s=step
        ),
        "environment_changes": Table.of(outside, {"t": "s"}, label=label),
        "verdict": verdict,
        "section": section,
    }


def synthetic(shift: float, seed: int, days: int = 40, step: float = 1800.0) -> Table:
    """Red noise with a daily cycle, a gap, and a step of ``shift`` on day 17."""
    rng = np.random.default_rng(seed)
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    phi = np.exp(-step / (6 * 3600))
    x = np.zeros(n)
    shocks = rng.normal(0, np.sqrt(1 - phi**2), n)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + shocks[i]
    hours = (t - t[0]) / 3600
    values = x + 0.7 * np.sin(2 * np.pi * hours / 24) + rng.normal(0, 0.5, n)
    values = values + shift * (hours >= 17 * 24)
    segment = np.zeros(n, dtype=np.int64)
    gap = (hours >= 26 * 24) & (hours < 27 * 24)
    values[gap] = np.nan
    segment[gap] = -1
    segment[hours >= 27 * 24] = 1
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "c"}
    )
    return Table.of(frame, label="synthetic", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A step of two spreads is found on its day; red noise has none."""
    params = {"shortest_h": 48.0, "max_changes": 2, "surrogates": 39, "alpha": 0.05}
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for shift in (2.0, 0.0):
            series = series_of(synthetic(shift, seed))[0]
            table, _ = changes_of(series, params, rng)
            if shift:
                hours = (table["t"] - series.t[0]) / 3600
                found += int(
                    len(table) >= 1 and bool((abs(hours - 17 * 24) < 24).any())
                )
            else:
                found += int(len(table) == 0)
    return ctx.power_result(6, found, minimum=5, detail="a step found, red noise not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Forty days of red noise with a daily cycle and a step on day 17."""
    return {"activity": synthetic(2.0, 1)}, {"surrogates": 99}
