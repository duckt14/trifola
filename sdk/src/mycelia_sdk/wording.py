# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Small helpers for the sentences a node shows to a person.

A node's headline (:meth:`mycelia_sdk.Context.headline`) is read on the node
itself, at a glance, by someone who may not know the method. These helpers
keep those sentences plain and consistent across the library: counts with
the right plural, durations in the unit a person would use, lists that stay
short, and "2 of 4 channels" written the way one would say it.

    headline = f"{counted(4, 'channel')} loaded, {duration(4.5 * 86400)} long"
    # "4 channels loaded, 4.5 days long"
"""

from __future__ import annotations

import math
from collections.abc import Iterable


def counted(n: int, singular: str, plural: str = "") -> str:
    """``n`` with its noun: "1 channel", "4 channels", "1 432 pulses".

    Thousands are grouped with a thin space so long counts stay readable.
    """
    word = singular if n == 1 else (plural or f"{singular}s")
    return f"{grouped(n)} {word}"


def grouped(n: float, digits: int = 0) -> str:
    """A number for a person: thousands grouped with a thin space."""
    if isinstance(n, float) and not math.isfinite(n):
        return "\u2013"
    text = f"{n:,.{digits}f}"
    return text.replace(",", "\u2009")


def duration(seconds: float) -> str:
    """A length of time in the unit a person would use.

    Under two minutes in seconds, under two hours in minutes, under two
    days in hours, otherwise in days; at most one decimal.
    """
    if not math.isfinite(seconds):
        return "\u2013"
    s = abs(float(seconds))
    for limit, size, unit in (
        (120, 1, "s"),
        (7200, 60, "min"),
        (172800, 3600, "h"),
    ):
        if s < limit:
            return _amount(s / size, unit)
    return _amount(s / 86400, "days")


def _amount(value: float, unit: str) -> str:
    text = f"{value:.0f}" if value >= 10 or value == round(value) else f"{value:.1f}"
    return f"{text} {unit}"


def listing(names: Iterable[str], limit: int = 3) -> str:
    """Names joined as one would say them: "a, b and c", "a, b and 3 more"."""
    items = [str(n) for n in names]
    if not items:
        return "none"
    if len(items) > limit:
        shown = items[: limit - 1]
        return f"{', '.join(shown)} and {len(items) - len(shown)} more"
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} and {items[-1]}"


def share(k: int, n: int, singular: str, plural: str = "") -> str:
    """How many of a set: "the channel", "all 4 channels", "2 of 4 channels".

    With a single item the count is left out ("the channel"), and an empty
    share reads "none of the 3 channels".
    """
    many = plural or f"{singular}s"
    if n == 1:
        return f"the {singular}" if k == 1 else f"not the {singular}"
    if k == n:
        return f"both {many}" if n == 2 else f"all {grouped(n)} {many}"
    if k == 0:
        return f"none of the {grouped(n)} {many}"
    return f"{grouped(k)} of {grouped(n)} {many}"


def percent(fraction: float) -> str:
    """A fraction as a percentage a person reads at once: "51%", "0.4%"."""
    if not math.isfinite(fraction):
        return "\u2013"
    value = 100 * fraction
    if value != 0 and abs(value) < 1:
        return f"{value:.1f}%"
    return f"{value:.0f}%"


def by_role(roles: Iterable[str]) -> str:
    """Roles counted, most frequent first: "3 living specimen, 1 shorted input".

    When all are alike, the role alone: "living specimen".
    """
    counts: dict[str, int] = {}
    for role in roles:
        counts[role] = counts.get(role, 0) + 1
    if len(counts) == 1:
        return next(iter(counts))
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join(f"{n} {role}" for role, n in ranked)


READINGS = {
    "temperature_c": "temperature",
    "humidity_pct": "humidity",
    "pressure_hpa": "pressure",
    "light_lux": "light",
    "vpd_kpa": "vapour pressure deficit",
    "dew_point_c": "dew point",
    "absolute_humidity_g_m3": "absolute humidity",
    "temperature_c_per_h": "the change of temperature",
    "humidity_pct_per_h": "the change of humidity",
    "light_on": "light on or off",
    "sun_elevation_deg": "the sun's elevation",
}
"""Plain names of the environmental columns the library knows."""


def reading(column: str) -> str:
    """An environmental column in plain words: "temperature_c" -> "temperature"."""
    return READINGS.get(column, column.replace("_", " "))


def periods(hours: Iterable[float]) -> str:
    """One period or a range, from hours: "about 24 h", "from 11 h to 25 h"."""
    values = sorted(float(h) for h in hours if math.isfinite(float(h)))
    if not values:
        return "an unknown period"
    low, high = values[0], values[-1]
    if high <= 1.1 * low:
        return f"about {duration(values[len(values) // 2] * 3600)}"
    return f"from {duration(low * 3600)} to {duration(high * 3600)}"
