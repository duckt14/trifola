# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Control coupling: is the control comparable with the specimen at all?

A control proves something about the specimen only if it is the same kind
of thing with one ingredient missing. Two criteria, declared before looking
at the data:

- **the level**: the deviation of the control's signal within a factor of
  five of the specimen's (the same order of phenomenon);
- **the kind**: the slope of the Allan curve, from 30 s up, within 0.3 (the
  same kind of process). A control that fails this is not a stricter
  control: it is something else.

In October the electrodes in wet cotton made more and larger pulses than the
fruiting body, and the comparison said "no excess". But that control was
214 times the specimen's deviation with an Allan slope of +0.76 against
+0.11: a contact drifting all the time. It showed that a *bad* interface
makes pulses of that size, not that the specimen's makes them. It had been
judged valid on its dispersion at eleven seconds, which matched (1.1x):
but an 11 s rolling median is a high-pass filter, and it hid exactly the
difference.

A control that is not coupled raises the ``control.coupling`` warning:
comparisons of counts with it do not decide, and the origin nodes, which
look at the nature of pulses rather than their number, are needed.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, PowerResult, Recording, Table, Verdict
from mycelia_sdk.events import LEVEL_FACTOR, SLOPE_DIFFERENCE, characterise, coupling
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.origin.control_coupling",
    "name": "Control coupling",
    "category": "Origin",
    "summary": {
        "does": "Checks whether a control is comparable with the specimen at all.",
        "when": "Before comparing counts or sizes of events with a control.",
        "gives": "Level and noise of both, and whether the control is fair.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "allan1966",
            "role": "method",
            "note": "the Allan-type curve whose slope compares the kind of process",
        },
        {
            "key": "barnes1971",
            "role": "background",
            "note": "the slope of the curve names the kind of noise",
        },
    ],
    "inputs": {
        "specimen": {
            "type": "Recording",
            "label": "Specimen",
            "description": "The specimen's recording.",
        },
        "control": {
            "type": "Recording",
            "label": "Control",
            "description": (
                "The control's recording (a shorted input, electrodes in "
                "an inert substrate…)."
            ),
        },
    },
    "outputs": {
        "profiles": {
            "type": "Table",
            "label": "Profiles side by side",
            "description": "Level and noise of both, side by side.",
        },
        "verdict": {
            "type": "Verdict",
            "label": "Coupled",
            "description": (
                "Whether the control is comparable with the specimen, so "
                "that comparisons with it hold."
            ),
            "answers": {
                "coupled": (
                    "The control is comparable: same "
                    "order of level, same kind of "
                    "noise."
                ),
                "not coupled": (
                    "The control is not comparable: comparisons with it do not decide."
                ),
            },
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {},
    "requires": ["pandas"],
    "guardrails": ["control.coupling"],
    "power_check": "power",
    "example": "example",
}


def profile(recording: Recording) -> dict[str, float]:
    """Deviation, noise at 10 s and 60 s, Allan slope, of a recording."""
    t, values = recording.arrays()
    return characterise(t - t[0], values)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The two profiles and the verdict."""
    specimen: Recording = inputs["specimen"]
    control: Recording = inputs["control"]
    a, b = profile(specimen), profile(control)
    found = coupling(a, b)
    rows = [
        {
            "quantity": "deviation of the signal",
            "unit": "uV",
            "specimen": a["deviation"],
            "control": b["deviation"],
            "comparison": found["level"],
        },
        {
            "quantity": "noise at 10 s",
            "unit": "uV",
            "specimen": a["allan_10"],
            "control": b["allan_10"],
            "comparison": b["allan_10"] / a["allan_10"],
        },
        {
            "quantity": "noise at 60 s",
            "unit": "uV",
            "specimen": a["allan_60"],
            "control": b["allan_60"],
            "comparison": b["allan_60"] / a["allan_60"],
        },
        {
            "quantity": "Allan slope from 30 s",
            "unit": "",
            "specimen": a["slope"],
            "control": b["slope"],
            "comparison": b["slope"] - a["slope"],
        },
    ]
    caveats = (
        f"level {found['level']:.1f}x (within {LEVEL_FACTOR:g}x: "
        f"{'yes' if found['level_ok'] else 'no'})",
        f"Allan slope differs by {found['slope_difference']:.2f} (within "
        f"{SLOPE_DIFFERENCE:g}: {'yes' if found['kind_ok'] else 'no'})",
    )
    ctx.guard(
        "control.coupling",
        found["coupled"],
        f"{control.label} against {specimen.label}: " + "; ".join(caveats),
    )
    verdict = Verdict(
        "control coupled to the specimen",
        "coupled" if found["coupled"] else "not coupled",
        statistic=found["level"],
        caveats=caveats,
    )
    ctx.log(f"{control.label}: {verdict.outcome} to {specimen.label}")
    ctx.headline(
        f"{control.label} is a fair control for {specimen.label}: same order of "
        "level and the same kind of noise"
        if found["coupled"]
        else f"{control.label} is not a fair control for {specimen.label}: "
        + (
            f"its level differs {found['level']:.0f} times"
            if not found["level_ok"]
            else "its noise is of another kind"
        )
        + "; comparisons of counts with it do not decide"
    )
    frame = pd.DataFrame(rows)
    frame["comparison"] = frame["comparison"].astype(float)
    yes, no = say("yes"), say("no")
    section = report_section(
        ctx,
        NODE,
        params,
        say(
            "Control coupling: {control} to {label}",
            control=control.label,
            label=specimen.label,
        ),
        subject=control.label,
        paragraphs=[
            say(
                "The deviation of {control} is {level:.3g} times that of {label}; "
                "their Allan slopes from 30 s are {own:+.2f} and {other:+.2f}.",
                control=control.label,
                level=found["level"],
                label=specimen.label,
                own=a["slope"],
                other=b["slope"],
            )
        ],
        numbers=[
            number(
                say("the control «{control}» is coupled", control=control.label),
                say("yes") if found["coupled"] else say("NO (see its section)"),
                key=True,
            )
        ],
        verdict=verdict,
        caveats=[
            say(
                "level {level:.3g}\u00d7 (within {factor:g}\u00d7: {answer})",
                level=found["level"],
                factor=LEVEL_FACTOR,
                answer=yes if found["level_ok"] else no,
            ),
            say(
                "Allan slope differs by {difference:.2f} (within {limit:g}: {answer})",
                difference=found["slope_difference"],
                limit=SLOPE_DIFFERENCE,
                answer=yes if found["kind_ok"] else no,
            ),
        ],
    )
    return {
        "profiles": Table.of(frame, label=specimen.label, control=control.label),
        "verdict": verdict,
        "section": section,
    }


def pair(kind: str, seed: int = 9) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Time, a white-noise specimen and a control of known kind."""
    fs = 5.0
    n = int(4 * 3600 * fs)
    rng = np.random.default_rng(seed)
    time = np.arange(n) / fs
    specimen = rng.normal(0, 1.0, n)
    if kind == "alike":
        control = rng.normal(0, 2.0, n)  # twice the level, the same kind
    else:
        walk = np.cumsum(rng.normal(0, 1.0, n))
        control = walk / np.std(walk) * 200.0  # another order, another kind
    return time, specimen, control


def power(ctx: Context) -> PowerResult:
    """A control of the same kind must come out coupled, a drifting one not."""
    found = 0
    for kind, expected in (("alike", True), ("drifting", False)):
        time, specimen, control = pair(kind)
        result = coupling(characterise(time, specimen), characterise(time, control))
        found += int(result["coupled"] == expected)
    return ctx.power_result(
        2, found, detail="a coupled control recognised, a drifting one not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """White noise against white noise of twice the level: coupled."""
    time, specimen, control = pair("alike")
    return {
        "specimen": recording_from_arrays(time, specimen, label="specimen"),
        "control": recording_from_arrays(
            time, control, label="control", role="inert substrate"
        ),
    }, {}
