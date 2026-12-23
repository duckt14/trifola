# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Guardrails: rules of method that the program applies by itself.

Each rule comes from a mistake already made in this research (design,
section 5). It has a grade:

- ``block``: the node refuses to go on, and says why;
- ``warning``: the node goes on, marked, and the warning reaches the report;
- ``note``: a line is added to the node's log and to the report.

A ``block`` can be overridden by someone who knows what they are doing, node
by node, with a reason in writing: the reason is kept in the patch, enters
the result's fingerprint, and is printed in the receipt and the report. A
guardrail is never silent, and never silently skipped.
"""

from __future__ import annotations

from dataclasses import dataclass

GRADES = ("block", "warning", "note")


@dataclass(frozen=True)
class Rule:
    """One guardrail."""

    id: str
    grade: str
    title: str
    why: str


RULES: dict[str, Rule] = {
    rule.id: rule
    for rule in (
        Rule(
            "units.microvolts",
            "block",
            "Values in microvolts",
            "Volts and microvolts were once confused: a factor of a million. "
            "Inside TRIFOLA every voltage is in µV, converted once at import.",
        ),
        Rule(
            "segments.declared",
            "block",
            "Gaps are never crossed in silence",
            "Sorting by time once made the gaps of a recording invisible. A node "
            "that works across a gap or a reboot must say so.",
        ),
        Rule(
            "transient.same",
            "warning",
            "Same hours discarded on both sides",
            "Hours were once discarded on the specimen but not on the control. "
            "A comparison with different discarded hours says so and shows both.",
        ),
        Rule(
            "threshold.common",
            "block",
            "Counts compared at the same threshold",
            "Counts found at 4.75 µV were once compared with counts found at "
            "0.19 µV. Compare counts only at a common amplitude band.",
        ),
        Rule(
            "power.checked",
            "warning",
            "A test that finds nothing must show it could have",
            "A negative result without a power check is inconclusive, not negative.",
        ),
        Rule(
            "control.coupling",
            "warning",
            "The control must be comparable",
            "A control was once used though it was not comparable. Comparisons "
            "with a control measure the coupling (level within 5 times, Allan slope "
            "within 0.3) and state it.",
        ),
        Rule(
            "band.same",
            "warning",
            "Series compared in the same band",
            "An 11 s moving median was once read as if it showed every scale. "
            "Every filter declares its band; comparing different bands is said.",
        ),
        Rule(
            "decimation.envelope",
            "block",
            "Figures reduce points by their envelope",
            "Down-sampling once erased the short pulses. Figures reduce points "
            "only by keeping each bin's minimum and maximum.",
        ),
        Rule(
            "spectrogram.log_bands",
            "note",
            "Spectrograms in logarithmic bands, smoothed",
            "Signal and control once looked alike because single bins follow a "
            "χ² law with two degrees of freedom: bands are grouped and smoothed.",
        ),
        Rule(
            "origin.exclusion",
            "block",
            "Excluding origins, never proving one",
            "'A differs from B, so A is the fungus' was once written. Nodes on "
            "the origin of pulses say which origins they exclude, never that a "
            "signal is biological.",
        ),
        Rule(
            "rate.measured",
            "warning",
            "The sampling rate is measured, never assumed",
            "The station's scripts assumed 20 samples a second; its files hold 5, "
            "so the filter before resampling cut at 0.1 Hz instead of 0.4 Hz. "
            "Rates are measured from the times; a declared rate that differs is said.",
        ),
        Rule(
            "baseline.slow_family",
            "warning",
            "A baseline slower than the slowest activity",
            "A moving median not longer than the slowest activity to keep removes "
            "it as if it were drift (the slowest family of S. commune lasts "
            "hours). The node compares its window with the activity to keep.",
        ),
        Rule(
            "band.underdetermined",
            "warning",
            "A band the recording cannot hold",
            "A band whose slowest period does not fit three times in the longest "
            "stretch cannot be estimated: the station's detector found exactly one "
            "very slow event a day, the day's own oscillation. The low edge is "
            "raised, and a band left too narrow is set aside.",
        ),
        Rule(
            "fdr.default",
            "block",
            "Many tests, corrected",
            "Counts on many channels, bands or days were once judged one by one, "
            "and the best of them passed by chance. Nodes that test many cells "
            "correct for it (Benjamini-Hochberg); turning it off needs a reason.",
        ),
        Rule(
            "environment.overlap",
            "block",
            "Environment and signal on the same clock",
            "The station's merged tables once held no environmental value at all: "
            "the signal's times were on the logger's clock, the sensors' on the "
            "wall clock, and nothing overlapped. A join that finds too little "
            "overlap stops.",
        ),
        Rule(
            "state.weights_unstable",
            "warning",
            "An index measures one quantity only if its weights hold",
            "Weights computed on different periods may describe different things "
            "under one name; an index whose weights change is not comparable through "
            "time, and cannot describe an evolution.",
        ),
        Rule(
            "state.suspicious",
            "warning",
            "Classes too good to be true are outliers",
            "The station's first classes scored a stability of 0.99 and a silhouette "
            "of 0.93: one class held 93% of the windows, the others were the most "
            "extreme windows. Near-perfect scores with unbalanced classes are flagged.",
        ),
        Rule(
            "rhythm.cycles",
            "warning",
            "A period is sought only where three cycles fit",
            "A period longer than a third of the recording is seen less than three "
            "times: its peak cannot be told from the slow drift of the continuum. "
            "The longest period sought is shortened, and said.",
        ),
        Rule(
            "rhythm.window",
            "warning",
            "A peak of the gaps is not a rhythm",
            "Recordings interrupted at regular times (every night, every day) have "
            "peaks in their spectrum that the gaps alone make. A peak where the "
            "spectral window is high is flagged as possibly the gaps' own.",
        ),
        Rule(
            "environment.saturated",
            "warning",
            "Only variables that vary are correlated",
            "The station's humidity sensor read 99.99% almost always, and an "
            "r = -0.28 with it correlated the activity with the sensor's rounding. "
            "A saturated or nearly constant variable is left out, and said.",
        ),
    )
}
"""Every guardrail, by identifier."""


class GuardrailBlocked(RuntimeError):  # noqa: N818 - it is a stop, not a fault
    """A ``block`` guardrail stopped the node."""

    def __init__(self, rule: Rule, detail: str) -> None:
        self.rule = rule
        self.detail = detail
        super().__init__(
            f"stopped by the guardrail '{rule.title}' ({rule.id}): {detail}. "
            f"{rule.why} If you are sure, override it on this node with a reason."
        )

    def parts(self) -> dict[str, str]:
        """What, why and what to do, as the worker sends them."""
        detail = self.detail.rstrip(".")
        return {
            "what": f"The guardrail '{self.rule.title}' stopped the node: {detail}.",
            "why": self.rule.why,
            "fix": "Check the data or the settings it points at. If you are sure "
            "the result is still sound, override the guardrail on this node: in "
            "the Inspector, tab Parameters, under Guardrails, write the reason "
            "(it goes into the report).",
        }


def rule(rule_id: str) -> Rule:
    """A guardrail by identifier.

    Raises:
        KeyError: With the known identifiers, if there is no such rule.
    """
    try:
        return RULES[rule_id]
    except KeyError:
        known = ", ".join(sorted(RULES))
        raise KeyError(f"no guardrail '{rule_id}' (known: {known})") from None
