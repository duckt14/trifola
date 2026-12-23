# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Helpers for nodes that compare two sets of events.

What every comparison must check before it compares: the hours each side
was searched, whether the same hours were discarded on both sides, whether
the reference is a control at all, and whether a negative result has shown
it could have been positive.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np

from trifola_sdk.problems import Problem

if TYPE_CHECKING:
    from trifola_sdk.context import Context
    from trifola_sdk.series import Events

CONTROL_ROLES = ("shorted input", "inert substrate", "killed specimen", "environment")
"""Roles that can stand as a control for the origin of a specimen's events."""


def amplitudes(events: Events) -> np.ndarray:
    """Signed amplitudes (µV), events without one left out."""
    values = events.column("amplitude_uv").astype(float)
    return np.asarray(values[np.isfinite(values)])


def hours(events: Events) -> float:
    """The hours searched, from the events' meta."""
    value = events.meta.get("hours")
    if value is None:
        raise Problem(
            f"The events of {events.label or 'this input'} do not say how many "
            "hours were searched.",
            why="A rate (events per hour) needs the time searched, gaps excluded.",
            fix="Link events made by an event node of TRIFOLA (Short pulses, Slow "
            "events, Band events…), which record it.",
        )
    return float(value)


def same_transient(ctx: Context, a: Events | Any, b: Events | Any) -> None:
    """Apply ``transient.same``, between recordings that both have electrodes.

    A shorted input has no electrode to settle: discarding nothing from it
    is right, so the rule applies when neither side is one.
    """
    if "shorted input" in (a.meta.get("role"), b.meta.get("role")):
        return
    first = float(a.meta.get("discarded_s", 0.0) or 0.0)
    second = float(b.meta.get("discarded_s", 0.0) or 0.0)
    ctx.guard(
        "transient.same",
        first == second,
        f"{a.label} lost {first / 3600:.2f} h, {b.label} {second / 3600:.2f} h",
    )


def powered_negative(
    ctx: Context, positive: bool, check_power: bool, power: Any, what: str
) -> tuple[bool, bool]:
    """Whether a negative result stands: (power checked, outcome stands).

    A negative without a passed power check is inconclusive, and the
    ``power.checked`` guardrail says so.
    """
    if positive:
        return True, True
    powered = False
    if check_power:
        result = power(ctx)
        powered = result.found >= result.minimum
    stands = ctx.guard(
        "power.checked", powered, f"{what} was not shown able to find it"
    )
    return powered, stands


def control_reference(ctx: Context, specimen: Any, control: Any) -> str:
    """Apply ``origin.exclusion``: the reference must be a control.

    A difference from a control excludes that the specimen's events come
    from what the control contains (the electronics, the cables, the
    electrode interface). A difference from anything else excludes nothing.
    Returns the sentence saying what the comparison can exclude.
    """
    role = str(control.meta.get("role", "other"))
    ctx.guard(
        "origin.exclusion",
        role in CONTROL_ROLES,
        f"{control.label or 'the reference'} has the role '{role}', not a control's",
    )
    return (
        f"a difference excludes that {specimen.label or 'the specimen'}'s events are "
        f"the same population as those of {control.label or 'the control'} ({role}); "
        "it does not show that they are biological"
    )


def exclusion(specimen: Any, control: Any) -> dict[str, Any]:
    """What a difference from the control excludes, as a report message."""
    from trifola_sdk.report import say

    return say(
        "a difference excludes that the events of {specimen} are the same "
        "population as those of {control} ({role}); it does not show that "
        "they are biological",
        specimen=specimen.label or "the specimen",
        control=control.label or "the control",
        role=say(str(control.meta.get("role", "other"))),
    )


def excess_message(excess: float, p: float) -> dict[str, Any]:
    """The ratio of two rates and its p, as a report message.

    When the second side has no event the ratio has no value: the message
    says so instead of printing an infinity.
    """
    from trifola_sdk.report import say

    if not np.isfinite(excess):
        return say("events on one side only, p = {p:.2e}", p=p)
    return say("excess {excess:.1f}, p = {p:.2e}", excess=excess, p=p)
