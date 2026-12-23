# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""When and where motifs come: hour of day, state and environment.

A family of motifs (or each motif, without families) may favour an hour of
the day, a state of the organism, or certain conditions: warmth, light,
humidity. This node reads the occurrences (from *Motif families*, with their
family, or straight from *Motif search* and *Event sequence motifs*) and
asks, for each family that has at least *Fewest occurrences*:

* **hour of day**: are its occurrences gathered around an hour (local time
  of *Time zone*)? Measured by the length of their mean direction on the
  clock (0: spread round the clock; 1: all at one hour), with the hour they
  gather at;
* **state**, with a *State* linked: a *State index* or any activity (is the
  level at the occurrences higher or lower than usual?) or the classes of
  *State classes* (are some classes over-represented?, by the distance
  between the shares of classes at the occurrences and overall);
* **environment**, with an *Environment* linked: the mean of each
  *Variable* at the occurrences against its mean over the recording.

**The test.** Occurrences close in time are not independent, and a family
that comes in bursts would pass any test of counts. For the state and the
environment, each family's occurrences are moved all together by a random
shift (*Shifts* times), wrapping round the recording: their spacing, bursts
included, is kept, and only their alignment with the state and the weather
is lost. For the clock a common shift would keep the hours' agreement, so
each day's occurrences are turned together round the clock by an angle of
their own: a burst within a day stays a burst, and only the agreement of
hours between days is lost. All the tests are corrected together
(Benjamini-Hochberg).

What it cannot say: which context matters when several move together. A
family bound to the afternoon will also look bound to warmth and light,
which come in the afternoon; the table shows all, and the report says so.

Review of the station's ``attach_episode_state_context.py`` and the context
columns of its motif catalogues: the same idea of reading state and
environment at each occurrence. Changed: the association is tested, against
shifted occurrences, instead of being tabulated; any state (an index, an
activity or classes) and any variable; no hidden states of an HMM required.
"""

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, PowerResult, Problem, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.nulls import benjamini_hochberg
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

NODE = {
    "id": "trifola.motifs.motif_context",
    "name": "Motif context",
    "category": "Motifs",
    "summary": {
        "does": (
            "Checks when and where motifs come: hour of the day, state, environment."
        ),
        "when": "After finding motifs, to know what they go with.",
        "gives": (
            "For each group of motifs and context: whether they "
            "prefer it, against chance."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "zar1999",
            "role": "method",
            "note": (
                "the mean direction of the occurrences on the clock, and its length"
            ),
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across families and contexts",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "p values from the shifted occurrences, counting the observed ones",
        },
    ],
    "inputs": {
        "occurrences": {
            "type": "Events",
            "label": "Occurrences",
            "multiple": True,
            "description": (
                "Occurrences of motifs, from Motif search or Motif families."
            ),
        },
        "state": {
            "type": "Table",
            "label": "State",
            "optional": True,
            "description": (
                "A state over time (State index, State classes), to see "
                "if motifs prefer one."
            ),
        },
        "environment": {"type": "Table", "label": "Environment", "optional": True},
    },
    "outputs": {
        "context": {
            "type": "Table",
            "label": "Context",
            "description": (
                "One row per group and context: where motifs come, "
                "against where chance puts them."
            ),
        },
        "occurrences": {
            "type": "Events",
            "label": "Occurrences with context",
            "description": (
                "The occurrences with their family, hour of the day and state level."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether motifs come at a preferred hour, state or "
                "condition, beyond chance."
            ),
            "answers": {
                "k of n bound to a context": (
                    "k of the n groups of motifs come "
                    "at a preferred hour, state or "
                    "condition."
                ),
                "no context beyond chance": (
                    "No group of motifs prefers a context beyond chance."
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
        "variables": {
            "type": "str",
            "default": "temperature_c, humidity_pct, light_lux",
            "label": "Environment variables (separated by commas)",
            "description": (
                "Which environmental readings to use, separated by "
                "commas, by column name."
            ),
        },
        "zone": {
            "type": "str",
            "default": "",
            "label": "Time zone of the clock (empty: the computer's)",
            "description": (
                "The time zone in which days and hours are counted; "
                "empty: the computer's own."
            ),
        },
        "fewest": {
            "type": "int",
            "default": 5,
            "min": 3,
            "label": "Fewest occurrences",
            "description": "A group with fewer occurrences than this is not tested.",
        },
        "shifts": {
            "type": "int",
            "default": 999,
            "min": 99,
            "label": "Shifts",
            "description": (
                "How many circular shifts of the occurrences make the chance to beat."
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
    },
    "power_check": "power",
    "example": "example",
}

COLUMNS = [
    "group",
    "context",
    "occurrences",
    "observed",
    "reference",
    "detail",
    "p",
    "q",
    "bound",
]


def hours_of(times: np.ndarray, zone_name: str) -> np.ndarray:
    """Local hour of day (0 to 24) of each time, daylight saving included."""
    if zone_name:
        try:
            zone: Any = ZoneInfo(zone_name)
        except (ZoneInfoNotFoundError, ValueError):
            raise Problem(
                f"The time zone '{zone_name}' is not known.",
                why="Time zones are written as in the tz database: a region and a "
                "city.",
                fix="Write it like Europe/Rome or America/New_York, or leave the "
                "field empty to use the computer's own.",
            ) from None
    else:
        zone = None
    out = np.empty(len(times))
    for i, t in enumerate(times):
        moment = datetime.fromtimestamp(float(t), tz=UTC).astimezone(zone)
        out[i] = moment.hour + moment.minute / 60 + moment.second / 3600
    return out


class Source:
    """A context read at any time: a continuous series or classes."""

    def __init__(self, name: str, t: np.ndarray, values: np.ndarray, tolerance: float):
        order = np.argsort(t)
        self.name = name
        self.t = t[order]
        self.values = values[order]
        self.tolerance = tolerance
        self.categorical = values.dtype.kind in "iuOUSb"

    def at(self, times: np.ndarray) -> np.ndarray:
        """The value nearest each time, within the tolerance (else missing)."""
        if not len(self.t):
            return np.full(len(times), np.nan)
        right = np.clip(np.searchsorted(self.t, times), 0, len(self.t) - 1)
        left = np.clip(right - 1, 0, len(self.t) - 1)
        pick = np.where(
            np.abs(self.t[left] - times) <= np.abs(self.t[right] - times), left, right
        )
        far = np.abs(self.t[pick] - times) > self.tolerance
        if self.categorical:
            out = self.values[pick].astype(object)
            out[far] = None
            return out
        values = self.values[pick].astype(float)
        values[far] = np.nan
        return values


def spacing(t: np.ndarray) -> float:
    """Median spacing of a sorted set of times."""
    gaps = np.diff(np.sort(t))
    gaps = gaps[gaps > 0]
    return float(np.median(gaps)) if len(gaps) else 1.0


def sources_of(
    state: Table | None, environment: Table | None, names: list[str]
) -> list[Source]:
    """The state (one channel or classes) and each environmental variable."""
    out: list[Source] = []
    if state is not None:
        frame = state.data.to_pandas()
        if "t" not in frame:
            raise Problem(
                "The state linked has no time column ('t').",
                why="The state is read at each occurrence's time.",
                fix="Link the index of State index, an activity, or the classes of "
                "State classes.",
            )
        if "channel" in frame and frame["channel"].nunique() > 1:
            raise Problem(
                "The state holds several channels.",
                why="Each occurrence is read against one state: with several the "
                "node would not know which.",
                fix="Choose one (Select recordings before State features, or an "
                "index of one channel).",
            )
        tolerance = 0.75 * spacing(frame["t"].to_numpy(float))
        if "class" in frame:
            out.append(
                Source(
                    "state class",
                    frame["t"].to_numpy(float),
                    frame["class"].to_numpy(),
                    tolerance,
                )
            )
        elif "activity" in frame:
            out.append(
                Source(
                    "state level",
                    frame["t"].to_numpy(float),
                    frame["activity"].to_numpy(float),
                    tolerance,
                )
            )
        else:
            raise Problem(
                "The state linked is neither an index nor classes.",
                why="A state is a value (column 'activity') or a class (column "
                "'class') at each time.",
                fix="Link the index of State index, an activity, or the classes of "
                "State classes.",
            )
    if environment is not None:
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
                why="The node reads those at each occurrence.",
                fix="Write the names of variables it has in Environment variables.",
            )
        for name in present:
            part = frame[["t", name]].dropna()
            t = part["t"].to_numpy(float)
            out.append(Source(name, t, part[name].to_numpy(float), 2.0 * spacing(t)))
    return out


def shifted(
    times: np.ndarray, start: float, span: float, shifts: int, rng: np.random.Generator
) -> np.ndarray:
    """The times moved together by random shifts, wrapping round the span."""
    moves = rng.uniform(0, span, shifts)
    return start + np.mod(times[None, :] - start + moves[:, None], span)


def resultant(hours: np.ndarray) -> np.ndarray:
    """Length of the mean direction on the clock (last axis)."""
    angle = 2 * np.pi * hours / 24
    return np.asarray(
        np.hypot(np.nanmean(np.cos(angle), axis=-1), np.nanmean(np.sin(angle), axis=-1))
    )


def class_distance(values: np.ndarray, overall: dict[Any, float]) -> float:
    """Total variation distance between class shares here and overall."""
    known = [v for v in values if v is not None]
    if not known:
        return float("nan")
    kinds, counts = np.unique(np.asarray(known, dtype=object), return_counts=True)
    here = dict(zip(kinds, counts / counts.sum(), strict=True))
    keys = set(here) | set(overall)
    return float(0.5 * sum(abs(here.get(k, 0.0) - overall.get(k, 0.0)) for k in keys))


def upper(observed: float, null: np.ndarray) -> float:
    """(#{null ≥ observed} + 1) / (N + 1), missing values left out."""
    null = null[np.isfinite(null)]
    if not len(null) or not np.isfinite(observed):
        return float("nan")
    return float((np.sum(null >= observed) + 1.0) / (len(null) + 1.0))


def examine(
    groups: dict[str, np.ndarray],
    sources: list[Source],
    params: dict[str, Any],
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Every group against every context, with shifted occurrences as the null."""
    everything = np.concatenate(list(groups.values()))
    start, span = float(everything.min()), float(np.ptp(everything)) or 1.0
    rows = []
    for name, times in groups.items():
        if len(times) < params["fewest"]:
            continue
        moved = shifted(times, start, span, params["shifts"], rng)
        hours = hours_of(times, params["zone"])
        # a common shift keeps the hours' agreement: for the clock, each day's
        # occurrences turn together by their own random angle
        days = np.unique(np.floor(times / 86400), return_inverse=True)[1]
        turns = rng.uniform(0, 24, (params["shifts"], days.max() + 1))
        moved_hours = np.mod(hours[None, :] + turns[:, days], 24)
        r = float(resultant(hours))
        angle = np.arctan2(
            np.mean(np.sin(2 * np.pi * hours / 24)),
            np.mean(np.cos(2 * np.pi * hours / 24)),
        )
        rows.append(
            {
                "group": name,
                "context": "hour of day",
                "occurrences": len(times),
                "observed": r,
                "reference": float(np.median(resultant(moved_hours))),
                "detail": f"around {np.mod(angle, 2 * np.pi) / (2 * np.pi) * 24:.1f} h",
                "hour": float(np.mod(angle, 2 * np.pi) / (2 * np.pi) * 24),
                "p": upper(r, resultant(moved_hours)),
            }
        )
        for source in sources:
            here = source.at(times)
            if source.categorical:
                kinds, counts = np.unique(
                    np.asarray([v for v in source.values], dtype=object),
                    return_counts=True,
                )
                overall = dict(zip(kinds, counts / counts.sum(), strict=True))
                observed = class_distance(here, overall)
                null = np.array([class_distance(source.at(m), overall) for m in moved])
                known = [v for v in here if v is not None]
                top = (
                    max(
                        set(known),
                        key=lambda k: known.count(k) / len(known) - overall.get(k, 0.0),
                    )
                    if known
                    else ""
                )
                rows.append(
                    {
                        "group": name,
                        "context": source.name,
                        "occurrences": len(known),
                        "observed": observed,
                        "reference": float(np.nanmedian(null)),
                        "detail": f"most over-represented: {top}",
                        "hour": np.nan,
                        "p": upper(observed, null),
                    }
                )
                continue
            reference = float(np.nanmean(source.values))
            observed = float(np.nanmean(here)) if np.isfinite(here).any() else np.nan
            null = np.array(
                [
                    np.nanmean(v) if np.isfinite(v := source.at(m)).any() else np.nan
                    for m in moved
                ]
            )
            rows.append(
                {
                    "group": name,
                    "context": source.name,
                    "occurrences": int(np.isfinite(here).sum()),
                    "observed": observed,
                    "reference": reference,
                    "detail": "higher than usual"
                    if observed > reference
                    else "lower than usual",
                    "hour": np.nan,
                    "p": upper(abs(observed - reference), np.abs(null - reference)),
                }
            )
    table = pd.DataFrame(
        rows, columns=[c for c in COLUMNS if c not in ("q", "bound")] + ["hour"]
    )
    p = table["p"].to_numpy(float)
    q = np.full(len(p), np.nan)
    tested = np.isfinite(p)
    q[tested] = benjamini_hochberg(p[tested])
    table["q"] = q
    table["bound"] = table["q"] <= params["alpha"]
    return table


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Read the context of every occurrence and test each family."""
    events = inputs["occurrences"]
    events = events if isinstance(events, list) else [events]
    frame = pd.concat([e.data.to_pandas() for e in events], ignore_index=True)
    if not len(frame):
        raise Problem(
            "There are no occurrences: no motif was found upstream.",
            why="The context is read at each occurrence of a motif.",
            fix="Look at the verdict of the search: if it found no motif, "
            "there is no context to read.",
        )
    times = (
        frame["t_peak"].to_numpy(float)
        if "t_peak" in frame
        else frame["t_start"].to_numpy(float)
    )
    if "family" in frame and frame["family"].notna().any():
        key = frame["family"].map(lambda f: f"family {int(f)}" if pd.notna(f) else "")
    elif "motif" in frame:
        key = frame["motif"].astype(str)
    else:
        raise Problem(
            "These events name no motif nor family.",
            why="The node groups occurrences by family (or by motif).",
            fix="Link the occurrences of Motif search, Event sequence motifs "
            "or Motif families.",
        )
    groups = {str(k): np.sort(times[(key == k).to_numpy()]) for k in key.unique() if k}
    names = [v.strip() for v in params["variables"].split(",") if v.strip()]
    sources = sources_of(inputs.get("state"), inputs.get("environment"), names)
    rng = np.random.default_rng(ctx.seed)
    table = examine(groups, sources, params, rng)
    small = [g for g, t in groups.items() if len(t) < params["fewest"]]
    if small:
        ctx.log(
            f"fewer than {params['fewest']} occurrences, not tested: "
            + ", ".join(small)
        )
    if not len(table):
        raise Problem(
            f"No family or motif has {params['fewest']} occurrences.",
            why="A test needs at least that many occurrences to say anything.",
            fix="Lower Fewest occurrences, or find more motifs (a longer "
            "recording, more channels).",
        )
    out = frame.copy()
    out["hour"] = hours_of(times, params["zone"])
    for source in sources:
        column = source.name.replace(" ", "_")
        values = source.at(times)
        out[column] = list(values) if source.categorical else values
    bound = table[table["bound"]]
    tested = table["group"].nunique()
    found = bound["group"].nunique()
    outcome = (
        f"{found} of {tested} bound to a context"
        if found
        else "no context beyond chance"
    )
    words = (
        say("{k} of {n} bound to a context", k=found, n=tested)
        if found
        else say("no context beyond chance")
    )
    caveats = []
    many = bound.groupby("group")["context"].count()
    if (many > 1).any():
        caveats.append(
            "some families are bound to several contexts that may move together "
            "(an hour, warmth, light): which one matters cannot be told apart here"
        )
    verdict = Verdict(
        test="each family's occurrences against the same occurrences shifted together "
        "round the recording",
        outcome=outcome,
        statistic=float(table["observed"].max()) if len(table) else None,
        p=float(table["q"].min()) if len(table) else None,
        caveats=tuple(caveats),
        power_checked=True,
        correction="Benjamini-Hochberg across families and contexts",
    )
    paragraphs = [
        say(
            "The occurrences of {n} families or motifs read against the hour of day "
            "and {others} other contexts (state, environment), each against "
            "{shifts} shifts of its occurrences: {outcome}.",
            n=tested,
            others=len(sources),
            shifts=params["shifts"],
            outcome=words,
        )
    ]
    for _, row in bound.iterrows():
        paragraphs.append(
            say(
                "{group}, {context}: {observed:.3g} against {reference:.3g} "
                "({detail}), q = {q:.3g}.",
                group=row["group"],
                context=context_words(row["context"]),
                observed=row["observed"],
                reference=row["reference"],
                detail=detail_words(row),
                q=row["q"],
            )
        )
    label = events[0].label if len(events) == 1 else f"{len(events)} sets of events"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Motif context: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Context"), words, key=True)],
        verdict=verdict,
        data={"context": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    named = {"hour of day": "hour of the day", "state class": "state"}
    contexts = dict.fromkeys(named.get(c, plain.reading(c)) for c in bound["context"])
    ctx.headline(
        f"{found} of {plain.counted(tested, 'motif family', 'motif families')} come "
        f"at a preferred {plain.listing(contexts, 2)}, beyond chance"
        if found
        else f"No motif family is tied to a context beyond chance ({tested} tested)"
    )
    for column in out.columns:
        if out[column].dtype == object:
            out[column] = out[column].map(lambda v: None if v is None else str(v))
    return {
        "context": Table.of(table, label=label),
        "occurrences": Events.of(out, label=label, method="motif context"),
        "verdict": verdict,
        "section": section,
    }


def context_words(name: str) -> Any:
    """The name of a context as words the report can translate (variables kept)."""
    words = {
        "hour of day": say("hour of day"),
        "state level": say("state level"),
        "state class": say("state class"),
    }
    return words.get(name, name)


def detail_words(row: pd.Series) -> Any:
    """What the context says, as words the report can translate."""
    detail = str(row["detail"])
    if np.isfinite(row["hour"]):
        return say("around {hour:.1f} h", hour=row["hour"])
    if detail.startswith("most over-represented: "):
        return say(
            "most over-represented: {name}",
            name=detail.removeprefix("most over-represented: "),
        )
    return say(detail)


def synthetic(seed: int, days: int = 30) -> tuple[Events, Table]:
    """Three families over a month and a slow state index.

    Family 1 comes in the early afternoon (UTC), family 2 when the index is
    high, family 3 at any time.
    """
    rng = np.random.default_rng(seed)
    start = 1_764_547_200.0
    t = start + 1800 * np.arange(days * 48)
    walk = np.convolve(rng.normal(0, 1, len(t) + 200), np.ones(200) / 14, "same")[
        100:-100
    ]
    index = (walk - walk.min()) / np.ptp(walk)
    rows: list[tuple[int, float]] = []
    for _ in range(25):
        day = rng.integers(0, days)
        rows.append((1, float(start + day * 86400 + rng.normal(14, 1) * 3600)))
    high = t[index > np.quantile(index, 0.8)]
    for moment in rng.choice(high, 25, replace=False):
        rows.append((2, float(moment) + rng.uniform(-900, 900)))
    for moment in rng.uniform(t[0], t[-1], 25):
        rows.append((3, float(moment)))
    frame = pd.DataFrame(rows, columns=["family", "t_peak"])
    frame["t_start"] = frame["t_peak"] - 1800
    frame["t_end"] = frame["t_peak"] + 1800
    frame["channel"] = "c"
    frame["motif"] = frame["family"].map(lambda f: f"c:{f}")
    state = pd.DataFrame({"t": t, "activity": index, "segment": 0, "channel": "index"})
    return (
        Events.of(frame.sort_values("t_peak"), label="synthetic"),
        Table.of(state, label="index", step_s=1800.0),
    )


def power(ctx: Context) -> PowerResult:
    """The afternoon family and the high-state family are found; the third not."""
    params = {"variables": "", "zone": "UTC", "fewest": 5, "shifts": 999, "alpha": 0.05}
    found = 0
    for seed in range(2):
        rng = np.random.default_rng(seed)
        events, state = synthetic(seed)
        frame = events.data.to_pandas()
        groups = {
            f"family {f}": np.sort(frame.loc[frame["family"] == f, "t_peak"].to_numpy())
            for f in (1, 2, 3)
        }
        table = examine(groups, sources_of(state, None, []), params, rng)
        bound = set(
            zip(
                table.loc[table["bound"], "group"],
                table.loc[table["bound"], "context"],
                strict=True,
            )
        )
        found += int(("family 1", "hour of day") in bound)
        found += int(("family 2", "state level") in bound)
        found += int(not any(g == "family 3" for g, _ in bound))
    return ctx.power_result(
        6, found, minimum=5, detail="hour and state found, chance not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three families of motifs over a month, with a state index."""
    events, state = synthetic(1)
    return {"occurrences": [events], "state": state}, {"zone": "UTC"}
