"""What the environment nodes share: readings, sensors, activity series, lags.

* the readings of one environmental node, sorted, and the variables to use;
* the check of a sensor (is it saturated, is it nearly constant?), so that
  no node correlates a variable that does not vary;
* activity tables (from *Activity index*) laid on their regular grid, one
  array per channel, with the pieces that never cross a gap;
* the readings interpolated on that grid, at any delay, never across a gap
  in the readings;
* the lagged correlation of two series with holes, exact at every lag.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd
from scipy import signal

from mycelia_sdk import Table
from mycelia_sdk.nulls import phase_randomised

from .at_times import at

NOT_VARIABLES = frozenset({"t", "node", "env_gap_s", "segment"})
"""Columns of an environment table that are not readings."""

SENSOR_DEFAULTS: dict[str, float] = {
    "humidity_ceiling_pct": 99.0,
    "max_pinned": 0.5,
    "min_steps": 10.0,
}
"""The sensor check's limits when a node does not expose them."""


# ---------------------------------------------------------------- readings --


def zone_of(name: str) -> Any:
    """A time zone by name; the computer's own when the name is empty.

    Raises:
        ValueError: If no zone has that name.
    """
    if not name:
        from dateutil import tz  # type: ignore[import-untyped]

        return tz.tzlocal()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone '{name}'") from None


def readings_of(environment: Table, node: int = 0) -> pd.DataFrame:
    """The readings of one environmental node, sorted by time.

    Raises:
        ValueError: If the table is not an environment, or holds several
            nodes and none was chosen (or the one chosen is not there).
    """
    frame = environment.data.to_pandas()
    if "t" not in frame:
        raise ValueError("this table is not an environment (no column 't')")
    if "node" in frame and frame["node"].nunique() > 1:
        nodes = sorted(int(n) for n in frame["node"].dropna().unique())
        if node == 0:
            raise ValueError(
                "the environment holds the readings of nodes "
                f"{', '.join(map(str, nodes))}: choose one in 'Environment node' "
                "(two sensors are never averaged: their calibrations differ)"
            )
        if node not in nodes:
            raise ValueError(
                f"there is no environmental node {node}: there are "
                f"{', '.join(map(str, nodes))}"
            )
        frame = frame[frame["node"] == node]
    elif node and "node" in frame and len(frame) and int(frame["node"].iloc[0]) != node:
        raise ValueError(
            f"there is no environmental node {node}: the readings are of node "
            f"{int(frame['node'].iloc[0])}"
        )
    ordered: pd.DataFrame = frame.sort_values("t", kind="stable").reset_index(drop=True)
    return ordered


def variables_of(frame: pd.DataFrame, text: str) -> list[str]:
    """The variables named (comma-separated), or every numeric reading.

    Raises:
        ValueError: If a named variable is not a column of the environment.
    """
    numeric = [
        str(c)
        for c in frame.columns
        if str(c) not in NOT_VARIABLES
        and pd.api.types.is_numeric_dtype(frame[c])
        and not pd.api.types.is_bool_dtype(frame[c])
        and frame[c].notna().any()
    ]
    names = [n.strip() for n in text.split(",") if n.strip()]
    if not names:
        return numeric
    unknown = [n for n in names if n not in frame.columns]
    if unknown:
        raise ValueError(
            f"the environment has no {', '.join(unknown)}; it has "
            f"{', '.join(numeric) or 'no readings'}"
        )
    return names


# ------------------------------------------------------------------ sensors --


def resolution_of(values: np.ndarray) -> float:
    """The smallest step a sensor reports: the median gap between its values."""
    distinct = np.unique(values[np.isfinite(values)])
    gaps = np.diff(distinct)
    gaps = gaps[gaps > 0]
    return float(np.median(gaps)) if len(gaps) else float("nan")


def assess(
    name: str,
    values: np.ndarray,
    humidity_ceiling_pct: float = SENSOR_DEFAULTS["humidity_ceiling_pct"],
    max_pinned: float = SENSOR_DEFAULTS["max_pinned"],
    min_steps: float = SENSOR_DEFAULTS["min_steps"],
) -> dict[str, Any]:
    """Whether a variable varies enough, and freely enough, to be correlated.

    A variable is unusable when it is **saturated** (more than ``max_pinned``
    of its readings at its top value, or, for relative humidity, at or above
    ``humidity_ceiling_pct``: humidity sensors stop near 100% when water
    condenses on them) or **nearly constant** (its excursion, from the 1st to
    the 99th percentile, under ``min_steps`` steps of its resolution).
    A floor is not judged: no light at night is a reading, not a fault.
    """
    values = np.asarray(values, dtype=float)
    finite = values[np.isfinite(values)]
    row: dict[str, Any] = {
        "variable": name,
        "readings": len(values),
        "coverage": float(len(finite) / len(values)) if len(values) else 0.0,
        "distinct": len(np.unique(finite)),
        "resolution": resolution_of(finite),
        "excursion": float(np.percentile(finite, 99) - np.percentile(finite, 1))
        if len(finite)
        else float("nan"),
        "at_top": float("nan"),
        "usable": False,
        "reason": "",
    }
    if len(finite) < 10:
        row["reason"] = "too few readings"
        return row
    step = row["resolution"] if np.isfinite(row["resolution"]) else 0.0
    top = float(np.max(finite))
    pinned = float(np.mean(finite >= top - step / 2)) if step > 0 else 1.0
    if name.startswith("humidity"):
        pinned = max(pinned, float(np.mean(finite >= humidity_ceiling_pct)))
    row["at_top"] = pinned
    steps = row["excursion"] / step if step > 0 else 0.0
    if pinned > max_pinned:
        row["reason"] = f"saturated: {pinned:.0%} of the readings at the top"
    elif steps < min_steps:
        row["reason"] = (
            f"nearly constant: an excursion of {steps:.1f} steps of its resolution"
        )
    else:
        row["usable"] = True
    return row


def usable_variables(
    frame: pd.DataFrame,
    names: list[str],
    ctx: Any,
    limits: dict[str, float] | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """The variables that pass the sensor check; the others raise a warning."""
    limits = {**SENSOR_DEFAULTS, **(limits or {})}
    checks = [assess(n, frame[n].to_numpy(dtype=float), **limits) for n in names]
    for row in checks:
        ctx.guard(
            "environment.saturated",
            row["usable"],
            f"{row['variable']} is left out: {row['reason']}",
        )
    return [r["variable"] for r in checks if r["usable"]], checks


# ----------------------------------------------------------------- activity --


@dataclass
class Activity:
    """One channel's activity on its regular grid (empty windows are NaN)."""

    channel: str
    t: np.ndarray
    values: np.ndarray
    segment: np.ndarray
    step: float

    def pieces(self) -> list[np.ndarray]:
        """Runs of filled windows of one segment: never across a gap."""
        good = np.isfinite(self.values) & (self.segment >= 0)
        if not good.any():
            return []
        cut = np.flatnonzero(
            (np.diff(good.astype(np.int8)) != 0) | (np.diff(self.segment) != 0)
        )
        pieces = np.split(np.arange(len(good)), cut + 1)
        return [p for p in pieces if good[p[0]]]


def surrogate(values: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """A copy with the same spectrum and random phases, holes kept as holes.

    The phases are drawn once for the whole series, across its holes
    (bridged by a straight line only to make the copy, then emptied again):
    a rhythm keeps one phase across a gap, in the copy as in the data. Drawn
    piece by piece, a daily cycle would get a different phase after every
    gap, the copies would correlate less with anything daily than the data
    do, and a shared period would pass for a coupling.
    """
    known = np.isfinite(values)
    if known.sum() < 4:
        return np.array(values, dtype=float)
    index = np.arange(len(values))
    filled = np.interp(index, index[known], values[known])
    out = phase_randomised(filled, [index], rng)
    out[~known] = np.nan
    return out


def activity_of(table: Table) -> list[Activity]:
    """Each channel of an activity table, on its grid.

    Raises:
        ValueError: If the table is not an activity table.
    """
    frame = table.data.to_pandas()
    if not {"t", "activity"} <= set(frame.columns):
        raise ValueError(
            "this table is not an activity (it needs the columns 't' and "
            "'activity': make it with Activity index)"
        )
    if "channel" not in frame:
        frame["channel"] = table.label or "activity"
    if "segment" not in frame:
        frame["segment"] = np.where(np.isfinite(frame["activity"]), 0, -1)
    out: list[Activity] = []
    for channel, part in frame.groupby("channel", sort=False):
        part = part.sort_values("t", kind="stable")
        t = part["t"].to_numpy(dtype=float)
        if len(t) < 2:
            continue
        step = float(table.meta.get("step_s") or np.median(np.diff(t)))
        position = np.rint((t - t[0]) / step).astype(np.int64)
        n = int(position[-1]) + 1
        values = np.full(n, np.nan)
        segment = np.full(n, -1, dtype=np.int64)
        values[position] = part["activity"].to_numpy(dtype=float)
        segment[position] = part["segment"].to_numpy(dtype=np.int64)
        grid = t[0] + step * np.arange(n)
        out.append(Activity(str(channel), grid, values, segment, step))
    if not out:
        raise ValueError("the activity table holds no channel with two windows")
    return out


def on_grid(
    readings: pd.DataFrame,
    variable: str,
    times: np.ndarray,
    max_gap_s: float,
    lag_s: float = 0.0,
) -> np.ndarray:
    """A variable at ``times - lag_s`` (it leads by ``lag_s``), never across a gap."""
    return at(readings, times - lag_s, max_gap_s, (variable,))[variable].to_numpy(float)


def overlap_guard(
    ctx: Any, readings: pd.DataFrame, series: list[Activity], minimum: float
) -> None:
    """Stop if the activity and the readings do not share a clock."""
    times = np.concatenate([a.t[np.isfinite(a.values)] for a in series])
    if not len(times) or not len(readings):
        share = 0.0
    else:
        first, last = float(readings["t"].min()), float(readings["t"].max())
        share = float(np.mean((times >= first) & (times <= last)))
    ctx.guard(
        "environment.overlap",
        share >= minimum,
        f"only {share:.0%} of the activity falls within the readings (activity from "
        f"{np.min(times) if len(times) else float('nan'):.0f} s, readings from "
        f"{float(readings['t'].min()) if len(readings) else float('nan'):.0f} s): "
        "are they on the same clock?",
    )


# --------------------------------------------------------------------- lags --


def _corr(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.asarray(signal.correlate(x, y, mode="full", method="fft"))


@dataclass
class LaggedPair:
    """The pieces of an exact lagged correlation that do not depend on ``a``."""

    lags: np.ndarray
    count: np.ndarray
    e_mask: np.ndarray
    e_values: np.ndarray
    sum_e: np.ndarray
    sum_ee: np.ndarray

    @classmethod
    def of(cls, a_mask: np.ndarray, e: np.ndarray) -> LaggedPair:
        """Prepare the environment side, for a fixed pattern of holes in ``a``."""
        known = np.isfinite(e)
        ez = np.where(known, e, 0.0)
        if known.any():
            ez = np.where(known, (ez - ez[known].mean()) / (ez[known].std() or 1), 0.0)
        mask = a_mask.astype(float)
        lags = signal.correlation_lags(len(a_mask), len(e), mode="full")
        return cls(
            lags,
            np.rint(_corr(mask, known.astype(float))),
            known.astype(float),
            ez,
            _corr(mask, ez),
            _corr(mask, ez**2),
        )

    def r(self, a: np.ndarray) -> np.ndarray:
        """Pearson r at every lag, over the pairs both known (positive: e leads)."""
        known = np.isfinite(a)
        az = np.where(known, a, 0.0)
        if known.any():
            az = np.where(known, (az - az[known].mean()) / (az[known].std() or 1), 0.0)
        n = self.count
        sa = _corr(az, self.e_mask)
        saa = _corr(az**2, self.e_mask)
        sae = _corr(az, self.e_values)
        num = n * sae - sa * self.sum_e
        den = (n * saa - sa**2) * (n * self.sum_ee - self.sum_e**2)
        with np.errstate(invalid="ignore", divide="ignore"):
            out = num / np.sqrt(den)
        out[(n < 3) | ~(den > 0)] = np.nan
        return np.asarray(np.clip(out, -1, 1))


def usable_lag(pair: LaggedPair, wanted: int, share: float = 0.5) -> int:
    """The longest lag (up to ``wanted``) keeping ``share`` of the pairs or more."""
    zero = float(pair.count[pair.lags == 0][0]) if (pair.lags == 0).any() else 0.0
    if zero <= 0:
        return 0
    enough = pair.count >= share * zero
    longest = 0
    for lag in range(1, wanted + 1):
        here = enough[np.abs(pair.lags) == lag]
        if len(here) < 2 or not here.all():
            break
        longest = lag
    return longest


# --------------------------------------------------------------- regression --


def lag_list(text: str) -> list[float]:
    """Lags in hours from a parameter such as ``"0, 1, 3, 6"``.

    Raises:
        ValueError: If the text is not a list of numbers.
    """
    try:
        lags = sorted(
            {float(x) for x in text.replace(";", ",").split(",") if x.strip()}
        )
    except ValueError:
        raise ValueError(
            f"the lags {text!r} are not numbers separated by commas"
        ) from None
    if not lags:
        raise ValueError("give at least one lag (0 is the same instant)")
    return lags


def design(
    readings: pd.DataFrame,
    variables: list[str],
    lags_h: list[float],
    times: np.ndarray,
    max_gap_s: float,
) -> tuple[np.ndarray, list[tuple[str, float]]]:
    """One column per variable and lag: the variable ``lag`` hours before."""
    columns, names = [], []
    for variable in variables:
        for lag in lags_h:
            columns.append(on_grid(readings, variable, times, max_gap_s, lag * 3600))
            names.append((variable, lag))
    return np.column_stack(columns) if columns else np.empty((len(times), 0)), names


def basis(x: np.ndarray) -> np.ndarray:
    """An orthonormal basis of the centred columns of ``x`` (with the intercept)."""
    if x.shape[1] == 0:
        return np.empty((x.shape[0], 0))
    centred = x - x.mean(axis=0)
    q, r = np.linalg.qr(centred)
    keep = np.abs(np.diag(r)) > 1e-10 * max(1.0, float(np.abs(r).max()))
    return np.asarray(q[:, keep])


def r_squared(q: np.ndarray, y: np.ndarray) -> np.ndarray:
    """R² of ``y`` (one column per series) on the basis ``q``."""
    yc = y - y.mean(axis=0)
    total = np.sum(yc**2, axis=0)
    if q.shape[1] == 0:
        return np.zeros(yc.shape[1] if yc.ndim > 1 else 1)
    explained = np.sum((q.T @ yc) ** 2, axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.asarray(np.where(total > 0, explained / total, np.nan))
