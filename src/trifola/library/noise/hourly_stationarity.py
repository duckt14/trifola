# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Is the recording stationary hour by hour?

The Allan-type slope is measured on every whole hour. A specimen that
changes state shows hourly slopes that scatter more than a stationary
process would: the expected scatter is measured on a synthetic noise with
the same mean slope, cut into the same number of hours. The recording is
called stationary when its scatter stays within one and a half times that.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, PowerResult, Recording, Table, Verdict
from trifola_sdk.methods import hourly_slopes, stationary_scatter
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.noise.hourly_stationarity",
    "name": "Hourly stationarity",
    "category": "Noise",
    "summary": {
        "does": "Checks whether the noise stays the same from hour to hour.",
        "when": "Before trusting any measure averaged over a long recording.",
        "gives": (
            "The noise hour by hour, and whether it changes more than"
            " chance would give."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "allan1966",
            "role": "adapted",
            "note": "the Allan-type slope, here robust and measured hour by hour",
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "hours": {
            "type": "Table",
            "label": "Hour by hour",
            "description": (
                "One row per hour: the slope of its noise curve and its level."
            ),
        },
        "summary": {
            "type": "Table",
            "label": "Summary",
            "description": (
                "The hours together: how much they scatter, against what chance gives."
            ),
        },
        "stationary": {
            "type": "Verdict",
            "label": "Stationary",
            "description": "Whether the noise stays the same from hour to hour.",
            "answers": {
                "stationary": "The noise stays the same from hour to hour.",
                "not stationary": (
                    "The noise changes from hour to hour more than chance would give."
                ),
                "inconclusive": (
                    "Undecided: no effect was found, "
                    "but the test was not shown able to"
                    " find one of the size that "
                    "matters."
                ),
                "not applicable": "Too few whole hours to judge.",
            },
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "tolerance": {
            "type": "float",
            "default": 1.5,
            "min": 1.0,
            "label": "Scatter allowed, times the expected",
            "description": (
                "How much more than expected the hours may scatter and "
                "still count as stable."
            ),
        },
        "check_power": {
            "type": "bool",
            "default": True,
            "label": "Run the power check with the test",
            "description": (
                "Also check that the test could have found an effect, so "
                "that a 'no' is a real no and not a test too weak to see."
            ),
        },
    },
    "requires": ["pandas", "scipy"],
    "guardrails": ["power.checked"],
    "power_check": "power",
    "example": "example",
}


def assess(
    time: np.ndarray, values: np.ndarray, tolerance: float = 1.5
) -> dict[str, Any]:
    """Hourly slopes, their scatter, the scatter expected, the verdict."""
    hours = hourly_slopes(time, values)
    slopes = [h["slope"] for h in hours]
    mean = float(np.mean(slopes)) if hours else 0.0
    band = stationary_scatter(mean, max(2, len(hours)))
    scatter = float(np.std(slopes)) if hours else float("nan")
    stationary = bool(scatter <= tolerance * band[1]) if hours else None
    return {
        "hours": hours,
        "mean": mean,
        "scatter": scatter,
        "expected_scatter": band[1],
        "stationary": stationary,
    }


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Slope hour by hour, against a stationary synthetic."""
    recording: Recording = inputs["recording"]
    t, values = recording.arrays()
    ctx.progress(0.1, "hour by hour")
    found = assess(t - t[0], values, params["tolerance"])
    summary = {
        "hours_analysed": len(found["hours"]),
        "mean_slope": found["mean"],
        "scatter": found["scatter"],
        "expected_scatter": found["expected_scatter"],
        "stationary": found["stationary"],
    }
    powered = False
    stationary = found["stationary"]
    if stationary is None:
        outcome = "not applicable"
    elif not stationary:
        outcome = "not stationary"
    else:
        # "stationary" is the negative finding: nothing changed. It counts
        # only if the test has shown it can see a change of state.
        if params["check_power"]:
            result = power(ctx)
            powered = result.found >= result.minimum
        outcome = "stationary"
        if not ctx.guard(
            "power.checked", powered, "stationarity without its power check"
        ):
            outcome = "inconclusive"
    ctx.log(
        f"{recording.label}: scatter {found['scatter']:.3f} against "
        f"{found['expected_scatter']:.3f} expected, {outcome}"
    )
    ctx.headline(
        {
            "not stationary": "The noise changes from hour to hour, "
            f"{found['scatter'] / found['expected_scatter']:.1f} times more than "
            "chance would give",
            "stationary": "The noise stays the same from hour to hour",
            "inconclusive": "The noise looks steady from hour to hour, but the test "
            "was not shown able to see a change",
        }.get(outcome, "Too few whole hours to judge")
    )
    verdict = Verdict(
        "hourly stationarity",
        outcome,
        statistic=found["scatter"],
        caveats=(f"expected scatter {found['expected_scatter']:.3f}",),
        power_checked=powered or outcome == "not stationary",
    )
    numbers = []
    if found["stationary"] is not None:
        numbers.append(
            number(
                say("{label} stationary hour by hour", label=recording.label),
                say(
                    "{answer} (scatter {scatter} against {expected} of the estimate)",
                    answer=say("yes") if found["stationary"] else say("NO"),
                    scatter=round(found["scatter"], 3),
                    expected=round(found["expected_scatter"], 3),
                ),
                key=True,
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Hourly stationarity: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "Allan slope over {count} hours: mean {mean:+.2f}, scatter "
                "{scatter:.3f}; a stationary process of the same length scatters "
                "{expected:.3f} by itself.",
                count=len(found["hours"]),
                mean=found["mean"],
                scatter=found["scatter"],
                expected=found["expected_scatter"],
            )
        ],
        numbers=numbers,
        verdict=verdict,
        data=summary,
    )
    return {
        "section": section,
        "hours": Table.of(
            pd.DataFrame(
                found["hours"], columns=["hour", "slope", "level_60", "level_300"]
            ),
            {"hour": "h", "level_60": "uV", "level_300": "uV"},
            label=recording.label,
            role=recording.role,
            expected_scatter=found["expected_scatter"],
            mean_slope=found["mean"],
        ),
        "summary": Table.of(
            pd.DataFrame([summary]), label=recording.label, role=recording.role
        ),
        "stationary": verdict,
    }


def power(ctx: Context) -> PowerResult:
    """A noise whose slope changes halfway must come out not stationary."""
    rng = np.random.default_rng(7)
    fs = 4.99
    n = int(3600 * fs * 3)
    white = rng.normal(0, 1, 2 * n)
    walk = np.cumsum(rng.normal(0, 1, 2 * n)) / 30.0
    values = np.concatenate([white[:n], walk[n:] + white[n:] * 0.05])
    t = np.arange(2 * n) / fs
    changed = assess(t, values)
    return ctx.power_result(
        1,
        0 if changed["stationary"] else 1,
        detail="white noise turning into a random walk",
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three hours of white noise."""
    rng = np.random.default_rng(3)
    t = np.arange(3 * 3600 * 5) * 0.2
    return {
        "recording": recording_from_arrays(t, rng.normal(0, 1, len(t)), label="white")
    }, {"check_power": False}
