# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Drift association: do the pulses fall where the baseline is sliding?

If a pulse is a jolt of the contact, it comes when the contact is already
moving. For each pulse the drift of the baseline (an 11 s rolling median) is
measured around it: the medians of the five minutes before and after,
leaving out the ten seconds right around the pulse, which would create the
drift being measured. The median of those drifts is compared with that of
as many instants drawn at random, 4000 times (one-sided: are the pulses'
drifts larger?).

A negligible drift cannot explain anything: under a microvolt an hour the
test does not apply (in a shorted input the baseline moves by fractions of a
nanovolt an hour, and the test gave p = 0.00025 on a ratio of two numbers
practically zero).

**When a negative says nothing.** The test itself can find a strong
association: its power check gives it thirty pulses placed in the most
restless quarter of a drifting recording, which it must find, and sixty at
random instants, which it must not. A weaker link escapes it (pulses merely
more frequent where the drift is faster, as in the October synthetic, gave
p = 0.05 even at their true places), so a negative excludes a strong link
only. But pulses found with a *local* threshold are found with the same
sensitivity everywhere, which normalises away exactly what this test looks
for: in October, on detected pulses, the test did not tell the two
mechanisms apart. So with pulses found with a local threshold a positive
counts, and a negative is inconclusive.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, PowerResult, Problem, Recording, Table, Verdict
from mycelia_sdk.comparison import powered_negative
from mycelia_sdk.events import drift_test
from mycelia_sdk.report import say
from mycelia_sdk.report import section as report_section

from ._synthetic import TIME, cases

NODE = {
    "id": "mycelia.origin.drift_association",
    "name": "Drift association",
    "category": "Origin",
    "summary": {
        "does": "Checks whether the pulses come where the baseline slides.",
        "when": "To rule out jolts of the electrode contact as the source of pulses.",
        "gives": (
            "How fast the baseline slides at the pulses against at random moments."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "tukey1977",
            "role": "method",
            "note": "the running median that is the baseline whose drift is measured",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": (
                "the p value against instants drawn at random, counting the pulses' own"
            ),
        },
    ],
    "inputs": {
        "recording": {"type": "Recording", "label": "Recording"},
        "pulses": {
            "type": "Events",
            "label": "Its pulses",
            "description": "The recording's pulses, from Short pulses.",
        },
    },
    "outputs": {
        "test": {
            "type": "Table",
            "label": "Drift at pulses and at random",
            "description": (
                "How fast the baseline slides at the pulses, against at random moments."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Associated with drift",
            "description": (
                "Whether the pulses come where the baseline slides, as "
                "jolts of the contact would."
            ),
            "answers": {
                "associated": (
                    "The pulses come where the baseline"
                    " slides, as jolts of the contact "
                    "do."
                ),
                "not associated": "The pulses do not follow the drift.",
                "inconclusive": (
                    "Undecided: no effect was found, "
                    "but the test was not shown able to"
                    " find one of the size that "
                    "matters."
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
        "draws": {
            "type": "int",
            "default": 4000,
            "min": 100,
            "label": "Random draws",
            "description": "How many sets of random moments make the chance to beat.",
        },
        "seed": {
            "type": "int",
            "default": 0,
            "label": "Seed of the draws",
            "description": (
                "Fixes the random draw, so the same run gives the same answer."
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
    "requires": ["pandas"],
    "guardrails": ["power.checked"],
    "power_check": "power",
    "example": "example",
}

SIGNIFICANCE = 0.01


def indices_of(recording: Recording, pulses: Events) -> list[int]:
    """The samples of the recording at the pulses' peaks."""
    t = recording.column("t")
    peaks = pulses.column(
        "t_peak" if "t_peak" in pulses.data.column_names else "t_start"
    )
    where = np.minimum(np.searchsorted(t, peaks), len(t) - 1)
    if not np.array_equal(t[where], peaks):
        raise Problem(
            f"The pulses of {pulses.label} are not at samples of {recording.label}.",
            why="Each pulse is read on the recording it was found in.",
            fix="Link the recording the pulses were found in.",
        )
    return [int(i) for i in where]


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The test and its verdict."""
    recording: Recording = inputs["recording"]
    pulses: Events = inputs["pulses"]
    t, values = recording.arrays()
    ctx.progress(0.1, "random draws")
    result, reason = drift_test(
        t - t[0],
        values,
        indices_of(recording, pulses),
        seed=int(params["seed"]),
        draws=int(params["draws"]),
    )
    local = bool(pulses.meta.get("local_threshold", False))
    if result is None:
        verdict = Verdict("associated with drift", "not applicable", caveats=(reason,))
        row: dict[str, Any] = {
            "observed": None,
            "expected": None,
            "ratio": None,
            "p": None,
        }
    else:
        row = dict(result)
        associated = result["p"] < SIGNIFICANCE
        if local and not associated:
            powered = False
            stands = ctx.guard(
                "power.checked",
                False,
                "pulses found with a local threshold: on such pulses the test was "
                "not able to find an association (October)",
            )
        else:
            powered, stands = powered_negative(
                ctx, associated, params["check_power"], power, "the drift test"
            )
        verdict = Verdict(
            "associated with drift",
            "associated"
            if associated
            else ("not associated" if stands else "inconclusive"),
            statistic=result["ratio"],
            p=result["p"],
            caveats=(
                f"drift at the pulses {result['observed']:.1f} uV/h, "
                f"at random instants {result['expected']:.1f} uV/h",
                "an association is a trait of a contact artefact"
                if associated
                else "a negative excludes a strong link with the drift, not a weak one",
            ),
            power_checked=powered,
        )
    row["reason"] = reason
    ctx.log(
        f"{recording.label}: {verdict.outcome}" + (f" ({reason})" if reason else "")
    )
    ctx.headline(
        {
            "associated": "The pulses come where the baseline is sliding, as jolts "
            "of the contact do",
            "not associated": "The pulses do not come where the baseline is sliding: "
            "a strong link with the drift is excluded",
            "inconclusive": "Whether the pulses follow the drift is undecided: the "
            "test was not shown able to find it",
        }.get(verdict.outcome, f"Not tested: {reason}")
    )
    units = {"observed": "uV/h", "expected": "uV/h"}
    caveats = []
    if result is None:
        paragraphs = [say("The test does not apply: {reason}.", reason=why(reason))]
    else:
        associated = result["p"] < SIGNIFICANCE
        paragraphs = [
            say(
                "Drift of the baseline at the pulses {observed:.1f} µV/h, at "
                "{draws} random sets of instants {expected:.1f} µV/h; p = {p:.3g}.",
                observed=result["observed"],
                draws=int(params["draws"]),
                expected=result["expected"],
                p=result["p"],
            )
        ]
        caveats.append(
            say("an association is a trait of a contact artefact")
            if associated
            else say("a negative excludes a strong link with the drift, not a weak one")
        )
        if local and not associated:
            caveats.append(
                say(
                    "pulses found with a local threshold: on such pulses the test "
                    "could not find an association, so a negative says nothing"
                )
            )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Drift association: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=paragraphs,
        verdict=verdict,
        caveats=caveats,
        data=dict(row),
    )
    return {
        "test": Table.of(pd.DataFrame([row]), units, label=recording.label),
        "verdict": verdict,
        "section": section,
    }


def why(reason: str) -> dict[str, Any]:
    """The reason the test does not apply, as a report message."""
    if reason.startswith("negligible drift"):
        drift = float(reason.split("(", 1)[1].split(" ", 1)[0])
        return say("negligible drift ({drift:.3f} µV/h)", drift=drift)
    return say(reason)


def power(ctx: Context) -> PowerResult:
    """Pulses in the restless quarter must be associated; random ones not."""
    found = 0
    unstable, where = cases()["restless"]
    result, _ = drift_test(TIME, unstable, [int(i) for i in where])
    found += int(result is not None and result["p"] < SIGNIFICANCE)
    independent, where = cases()["independent"]
    result, _ = drift_test(TIME, independent, [int(i) for i in where])
    found += int(result is not None and result["p"] >= SIGNIFICANCE)
    return ctx.power_result(
        2, found, detail="an association found, its absence not mistaken"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A drifting recording, with pulses in its most restless quarter."""
    from mycelia_sdk.series import recording_from_arrays

    values, where = cases()["restless"]
    recording = recording_from_arrays(TIME, values, label="unstable contact")
    pulses = Events.of(
        {
            "t_start": TIME[where],
            "t_end": TIME[where],
            "t_peak": TIME[where],
            "amplitude_uv": -40.0 * np.ones(len(where)),
        },
        label="unstable contact",
    )
    return {"recording": recording, "pulses": pulses}, {
        "draws": 500,
        "check_power": False,
    }
