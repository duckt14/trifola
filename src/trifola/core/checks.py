# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The automatic checks run when a session is imported (design, section 4).

There are eleven, in the order of the design document. The first seven
summarise what the reader already established against the format, grouped
so that a person can see at a glance what went wrong where; the last four look
at the signal itself and propose the values of the review sheet: the role of
each recording, the initial hours to discard, and where to be suspicious.

Every check returns a :class:`CheckResult` with a status, a sentence for
people and the evidence it rests on, so the review sheet can show *why* it
proposes what it proposes. Nothing here changes data.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np
import pandas as pd
from scipy import stats

from trifola.core.model import Interruption, Recording, Session
from trifola.core.notices import Notice, Severity
from trifola.core.usnea.words import Quality, decode, full_scale_uv


class Status(StrEnum):
    """Outcome of one check."""

    PASSED = "passed"
    WARNING = "warning"
    FAILED = "failed"
    NOT_APPLICABLE = "not applicable"


class Role(StrEnum):
    """What a recording measures (design, section 3)."""

    LIVING_SPECIMEN = "living specimen"
    SHORTED_INPUT = "shorted input"
    INERT_SUBSTRATE = "inert substrate"
    KILLED_SPECIMEN = "killed specimen"
    ENVIRONMENT = "environment"
    OTHER = "other"


class Confidence(StrEnum):
    """How sure an automatic proposal is."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"


@dataclass(frozen=True)
class CheckResult:
    """The outcome of one check, for one recording or the whole session.

    Attributes:
        check: Stable identifier, for example ``"order"``.
        title: The check's name, as the design document gives it.
        status: How it went.
        summary: One sentence for people.
        evidence: The numbers it rests on, JSON-serialisable.
        notices: The codes of the reader's notices it covers.
    """

    check: str
    title: str
    status: Status
    summary: str
    evidence: Mapping[str, object] = field(default_factory=dict)
    notices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Proposal:
    """What the checks propose for one recording's review sheet.

    Attributes:
        role: The proposed role.
        role_evidence: Why, in words.
        role_uncertain: Whether a person must look before confirming.
        transient_s: Seconds from the start of the recording to discard.
        transient_confidence: How sure that figure is.
        transient_evidence: Why, in words.
        excluded: Proposed windows to exclude, ``(start_t, end_t, reason)``.
    """

    role: Role
    role_evidence: str
    role_uncertain: bool
    transient_s: float
    transient_confidence: Confidence
    transient_evidence: str
    excluded: tuple[tuple[float, float, str], ...] = ()


@dataclass(frozen=True)
class RecordingChecks:
    """All checks for one recording, and the proposal they lead to."""

    node: int
    results: tuple[CheckResult, ...]
    proposal: Proposal

    def result(self, check: str) -> CheckResult:
        """The result of one check, by identifier."""
        return next(r for r in self.results if r.check == check)

    @property
    def worst(self) -> Status:
        """The most serious status among the results."""
        order = [Status.NOT_APPLICABLE, Status.PASSED, Status.WARNING, Status.FAILED]
        return max((r.status for r in self.results), key=order.index)


# ------------------------------------------------- the format, by notices --

CHECKS: tuple[tuple[str, str], ...] = (
    ("format", "Format and revision"),
    ("completeness", "Completeness"),
    ("order", "Order and duplicates"),
    ("values", "Value from code"),
    ("configurations", "Configurations"),
    ("boots-gaps", "Reboots and gaps"),
    ("quality", "Quality"),
    ("role", "Role"),
    ("transient", "Initial transient"),
    ("gap-edges", "Events at gap edges"),
    ("plausibility", "Plausibility"),
)
"""Identifier and title of the eleven checks, in the design document's order."""

_PREFIXES: dict[str, tuple[str, ...]] = {
    "format": ("revision.", "session.", "organisms.", "file.bom", "structure."),
    "completeness": (
        "table.none",
        "table.missing-columns",
        "table.no-signal",
        "table.outside-subfolders",
        "files.",
        "samples.missing-file",
        "samples.none",
        "samples.no-file-list",
        "samples.missing-columns",
        "samples.missing-raw-column",
        "samples.empty",
    ),
    "order": (
        "order.",
        "file.incomplete-last-line",
        "samples.empty-key-field",
        "samples.unreadable",
        "file.unknown-columns",
        "table.unreadable",
        "table.dropped-rows",
        "table.duplicate-times",
        "table.unsorted",
        "table.empty",
    ),
    "values": ("values.", "config.word-"),
    "configurations": (
        "config.missing",
        "config.fields-mismatch",
        "config.first-entry",
        "config.rows-mismatch",
    ),
    "boots-gaps": ("boots.", "gaps.", "counts.", "time."),
    "quality": ("quality.",),
}


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _matches(code: str, prefixes: tuple[str, ...]) -> bool:
    return any(code == p or code.startswith(p) for p in prefixes)


def _from_notices(
    check: str,
    notices: list[Notice],
    ok: str,
    evidence: Mapping[str, object] | None = None,
) -> CheckResult:
    title = dict(CHECKS)[check]
    mine = [n for n in notices if _matches(n.code, _PREFIXES[check])]
    if any(n.severity is Severity.ERROR for n in mine):
        status = Status.FAILED
    elif any(n.severity is Severity.WARNING for n in mine):
        status = Status.WARNING
    else:
        status = Status.PASSED
    serious = [n for n in mine if n.severity is not Severity.INFO]
    summary = (
        ok
        if not serious
        else serious[0].message
        + (f" (and {len(serious) - 1} more)" if len(serious) > 1 else "")
    )
    return CheckResult(
        check=check,
        title=title,
        status=status,
        summary=summary,
        evidence=dict(evidence or {}),
        notices=tuple(dict.fromkeys(n.code for n in mine)),
    )


# ------------------------------------------------------------ the signal --


def _usable(recording: Recording) -> pd.DataFrame:
    """Samples that measure something: not corrupted, not in a noise test."""
    samples = recording.samples
    quality = samples["quality"].to_numpy(dtype=np.int64)
    keep = (quality & (Quality.CORRUPTED | Quality.NOISE_TEST)) == 0
    mask = pd.Series(keep, index=samples.index) & samples["value_uv"].notna()
    return samples[mask]


def _runs(mask: np.ndarray, t: np.ndarray) -> list[tuple[float, float]]:
    """Start and end times of each run of ``True`` in ``mask``."""
    if not mask.any():
        return []
    padded = np.concatenate(([False], mask, [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return [
        (float(t[a]), float(t[b - 1]))
        for a, b in zip(edges[::2], edges[1::2], strict=True)
    ]


def check_configurations_rate(recording: Recording, base: CheckResult) -> CheckResult:
    """Add measured-against-nominal rate and mid-session changes."""
    samples = recording.samples
    words = samples["config_word"].dropna().astype(np.int64)
    changes = int((words.diff().fillna(0) != 0).sum())
    deviations: list[dict[str, object]] = []
    worst = 0.0
    for segment in recording.segments:
        if segment.measured_rate_sps is None:
            continue
        rows = samples[
            (samples["boot"] == segment.boot)
            & (samples["sample"] >= segment.first_sample)
            & (samples["sample"] <= segment.last_sample)
        ]
        seg_words = rows["config_word"].dropna()
        if seg_words.empty or not 0 <= int(seg_words.iloc[0]) <= 0xFFFF:
            continue
        decoded = decode(int(seg_words.iloc[0]))
        if decoded.nominal_rate_sps is None:
            continue
        expected = decoded.nominal_rate_sps / (2 if decoded.chopper else 1)
        off = segment.measured_rate_sps / expected - 1
        worst = max(worst, abs(off))
        deviations.append(
            {
                "boot": segment.boot,
                "first_sample": segment.first_sample,
                "measured_sps": round(segment.measured_rate_sps, 4),
                "expected_sps": expected,
                "chopper": decoded.chopper,
            }
        )
    evidence = {
        **base.evidence,
        "segments": deviations,
        "word_changes": changes,
        "worst_rate_deviation": round(worst, 5),
    }
    status, summary = base.status, base.summary
    # The chopper halves the rate only roughly, so it gets a wider allowance.
    allowance = 0.10 if any(d["chopper"] for d in deviations) else 0.02
    if worst > allowance and status is Status.PASSED:
        status = Status.WARNING
        summary = (
            f"The measured rate departs from the nominal one by {worst:.1%} "
            f"(allowed {allowance:.0%})."
        )
    elif status is Status.PASSED:
        summary = (
            f"Rate as configured (largest deviation {worst:.3%}); "
            f"{_plural(changes, 'configuration change')} during the recording."
        )
    return CheckResult(base.check, base.title, status, summary, evidence, base.notices)


def check_quality(recording: Recording, base: CheckResult) -> CheckResult:
    """Count each quality bit and find saturation zones."""
    quality = recording.samples["quality"].to_numpy(dtype=np.int64)
    t = recording.samples["t_unix"].to_numpy(dtype=np.float64)
    counts = {
        flag.name.lower(): int(np.count_nonzero(quality & flag))
        for flag in Quality
        if flag.name
    }
    zones = _runs((quality & Quality.SATURATION) != 0, t)
    evidence = {
        **base.evidence,
        "counts": counts,
        "saturation_zones": [[a, b] for a, b in zones],
    }
    status, summary = base.status, base.summary
    flagged = {k: v for k, v in counts.items() if v}
    if zones and status is Status.PASSED:
        status = Status.WARNING
        summary = f"{len(zones)} saturation zones ({counts['saturation']} samples)."
    elif status is Status.PASSED:
        summary = (
            "No quality flags."
            if not flagged
            else "Flags: " + ", ".join(f"{k} {v}" for k, v in flagged.items()) + "."
        )
    return CheckResult(base.check, base.title, status, summary, evidence, base.notices)


def check_boots_gaps(recording: Recording, base: CheckResult) -> CheckResult:
    """Summarise segments and gaps."""
    gaps = recording.gaps
    inferred = [s for s in recording.segments if s.after is Interruption.UNDECLARED_GAP]
    reboots = sum(s.after is Interruption.REBOOT for s in recording.segments)
    evidence = {
        **base.evidence,
        "segments": len(recording.segments),
        "reboots": reboots,
        "gaps": len(gaps),
        "missing": sum(g.count for g in gaps),
        "recovered": sum(g.recovered for g in gaps),
        "lost": sum(g.lost for g in gaps),
        "paused": sum(g.paused for g in gaps),
        "inferred_gaps": len(inferred),
    }
    summary = base.summary
    if base.status is Status.PASSED:
        summary = (
            f"{_plural(len(recording.segments), 'continuous segment')}, "
            f"{_plural(reboots, 'reboot')}, "
            f"{_plural(len(gaps), 'declared gap')} ({evidence['lost']} samples "
            f"lost, {evidence['recovered']} recovered, {evidence['paused']} paused)."
        )
    return CheckResult(
        base.check, base.title, base.status, summary, evidence, base.notices
    )


def _not_applicable(check: str, summary: str) -> CheckResult:
    return CheckResult(check, dict(CHECKS)[check], Status.NOT_APPLICABLE, summary)


def check_declared_rate(recording: Recording) -> CheckResult:
    """The rate measured in each stretch, against the one the structure declares."""
    title = dict(CHECKS)["configurations"]
    rates = [s.measured_rate_sps for s in recording.segments if s.measured_rate_sps]
    if not rates:
        return CheckResult(
            "configurations",
            title,
            Status.NOT_APPLICABLE,
            "Too few samples to measure the rate.",
        )
    measured = float(np.median(rates))
    declared = recording.instrument.get("rate_sps")
    evidence: dict[str, object] = {
        "measured_sps": round(measured, 6),
        "declared_sps": declared,
        "segments": [round(r, 6) for r in rates],
    }
    if not isinstance(declared, int | float) or declared <= 0:
        return CheckResult(
            "configurations",
            title,
            Status.PASSED,
            f"Measured rate {measured:.4g} samples per second; the input structure "
            "declares none.",
            evidence,
        )
    off = measured / float(declared) - 1
    evidence["deviation"] = round(off, 6)
    if abs(off) > 0.02:
        return CheckResult(
            "configurations",
            title,
            Status.WARNING,
            f"The measured rate ({measured:.4g} sps) departs from the declared one "
            f"({declared:g} sps) by {off:.1%} (allowed 2%).",
            evidence,
        )
    return CheckResult(
        "configurations",
        title,
        Status.PASSED,
        f"Rate as declared: {measured:.4g} sps against {declared:g} ({off:+.3%}).",
        evidence,
    )


def check_deduced_gaps(recording: Recording, base: CheckResult) -> CheckResult:
    """Continuous stretches, and the gaps deduced from pauses in the times."""
    deduced = sum(s.after is Interruption.UNDECLARED_GAP for s in recording.segments)
    evidence = {
        **base.evidence,
        "segments": len(recording.segments),
        "inferred_gaps": deduced,
    }
    summary = base.summary
    if base.status is Status.PASSED:
        summary = (
            f"{_plural(len(recording.segments), 'continuous segment')}; "
            f"{_plural(deduced, 'gap')} deduced from pauses in the times "
            "(nothing in the files declares gaps)."
        )
    return CheckResult(
        base.check, base.title, base.status, summary, evidence, base.notices
    )


def propose_role(
    recording: Recording,
    is_organism: bool,
    from_structure: bool = False,
    proposer: str = "the input structure",
) -> tuple[CheckResult, Role, str, bool, tuple[tuple[float, float, str], ...]]:
    """Propose a role from the manifest or input structure, and noise-test marks.

    ``proposer`` names, in words, what proposes the role of a session read
    without a manifest: the input structure, or the shared package.
    """
    samples = recording.samples
    quality = samples["quality"].to_numpy(dtype=np.int64)
    words = samples["config_word"]
    shorted = ((quality & Quality.NOISE_TEST) != 0) | (
        ((words.fillna(0).to_numpy(dtype=np.int64) >> 11) & 1) == 1
    )
    share = float(shorted.mean()) if len(shorted) else 0.0
    windows: tuple[tuple[float, float, str], ...] = ()
    if from_structure:
        declared = recording.declared_role
        role, why = (
            (Role(declared), f"{proposer} proposes it.")
            if declared
            else (
                Role.LIVING_SPECIMEN,
                f"{proposer} proposes no role, so it is taken as a living "
                "specimen until you say otherwise.",
            )
        )
    elif not is_organism:
        role, why = Role.ENVIRONMENT, "the manifest gives the node the role 'ambiente'."
    elif share >= 0.99:
        role, why = (
            Role.SHORTED_INPUT,
            (f"{share:.1%} of samples are marked PROVA_RUMORE: the input was shorted."),
        )
    else:
        role, why = (
            Role.LIVING_SPECIMEN,
            "the manifest gives the node the role 'organismo'.",
        )
        if share > 0:
            t = samples["t_unix"].to_numpy(dtype=np.float64)
            windows = tuple((a, b, "noise test") for a, b in _runs(shorted, t))
            why += f" {len(windows)} noise-test stretches are proposed for exclusion."
    question = (
        " Only you know whether the electrodes were on an inert substrate "
        "or a killed specimen instead."
    )
    status = Status.WARNING if 0 < share < 0.99 else Status.PASSED
    result = CheckResult(
        "role",
        dict(CHECKS)["role"],
        status,
        f"Proposed: {role.value}, because {why}" + (question if is_organism else ""),
        {
            "proposed": role.value,
            "noise_test_share": round(share, 6),
            "noise_test_windows": [[a, b] for a, b, _ in windows],
        },
    )
    # The role is always for a person to confirm: inert and killed specimens
    # look like living ones to every automatic test.
    return result, role, why, is_organism, windows


TRANSIENT_MIN_HOURS = 6.0
"""Shortest recording on which the initial transient is estimated."""

_BIN_S = 600.0


def estimate_transient(
    recording: Recording,
) -> tuple[CheckResult, float, Confidence, str]:
    """Estimate the initial hours of electrode settling to discard.

    The recording is summarised in ten-minute medians. The settled behaviour
    is taken from its second half: a robust slope (Theil-Sen) and the spread
    of ten-minute steps. From the start, the transient ends at the first hour
    after which the local slope over the following two hours stays within
    twice the settled slope plus three times the settled spread per hour.

    This is a heuristic proposal, always shown with its evidence, and always
    for a person to confirm.
    """
    title = dict(CHECKS)["transient"]
    usable = _usable(recording)
    if usable.empty:
        why = "no usable samples."
        return (
            CheckResult("transient", title, Status.NOT_APPLICABLE, why),
            0.0,
            Confidence.NONE,
            why,
        )
    t0 = float(usable["t_unix"].iloc[0])
    hours = (float(usable["t_unix"].iloc[-1]) - t0) / 3600
    if hours < TRANSIENT_MIN_HOURS:
        why = (
            f"the recording lasts {hours:.2f} h, less than the "
            f"{TRANSIENT_MIN_HOURS:.0f} h needed to tell settling from behaviour; "
            "nothing is proposed."
        )
        result = CheckResult(
            "transient",
            title,
            Status.NOT_APPLICABLE,
            "Not estimated: " + why,
            {"hours": round(hours, 3)},
        )
        return result, 0.0, Confidence.NONE, why
    bins = ((usable["t_unix"] - t0) // _BIN_S).astype(np.int64)
    medians = usable.groupby(bins)["value_uv"].median()
    centre_h = (medians.index.to_numpy(dtype=np.float64) + 0.5) * _BIN_S / 3600
    values = medians.to_numpy(dtype=np.float64)
    # the settled half is counted on the medians there are, not on the clock:
    # after a long pause the clock's second half may hold almost nothing
    late = np.arange(len(values)) >= len(values) // 2
    if late.sum() < 3:
        why = (
            f"only {len(values)} ten-minute medians with samples; too few to tell "
            "settling from behaviour, nothing is proposed."
        )
        result = CheckResult(
            "transient",
            title,
            Status.NOT_APPLICABLE,
            "Not estimated: " + why,
            {"hours": round(hours, 3)},
        )
        return result, 0.0, Confidence.NONE, why
    late_slope = abs(float(stats.theilslopes(values[late], centre_h[late])[0]))
    steps = np.diff(values[late])
    spread = (
        float(1.4826 * np.median(np.abs(steps - np.median(steps))))
        if len(steps)
        else 0.0
    )
    limit = 2 * late_slope + 3 * spread * (3600 / _BIN_S)
    end_h = 0.0
    initial_slope = 0.0
    for start in np.arange(0.0, float(centre_h[late][0]), 1.0):
        window = (centre_h >= start) & (centre_h < start + 2)
        if window.sum() < 4:
            continue
        slope = abs(float(stats.theilslopes(values[window], centre_h[window])[0]))
        if start == 0.0:
            initial_slope = slope
        if slope <= limit:
            end_h = float(start)
            break
    else:
        end_h = hours / 2
    ratio = initial_slope / limit if limit > 0 else float("inf")
    if end_h == 0.0:
        confidence = Confidence.HIGH if ratio < 0.5 else Confidence.MEDIUM
    elif ratio > 5:
        confidence = Confidence.HIGH
    elif ratio > 2:
        confidence = Confidence.MEDIUM
    else:
        confidence = Confidence.LOW
    why = (
        f"initial drift {initial_slope:.3g} µV/h against a settled limit of "
        f"{limit:.3g} µV/h; settled after {end_h:.0f} h."
    )
    result = CheckResult(
        "transient",
        title,
        Status.PASSED,
        f"Proposed: discard the first {end_h:.0f} h ({confidence.value} confidence).",
        {
            "hours": round(hours, 3),
            "initial_slope_uv_h": initial_slope,
            "settled_slope_uv_h": late_slope,
            "settled_spread_uv": spread,
            "limit_uv_h": limit,
            "proposed_h": end_h,
            "confidence": confidence.value,
        },
    )
    return result, end_h * 3600, confidence, why


EDGE_WINDOW_S = 5.0
"""Distance from a gap or reboot within which an event counts as at its edge."""

JUMP_SIGMAS = 8.0
"""A jump larger than this many robust deviations of the steps is an event."""


def check_gap_edges(recording: Recording) -> CheckResult:
    """Whether abrupt jumps crowd around gaps and reboots (resumptions)."""
    title = dict(CHECKS)["gap-edges"]
    edges = [s.start_t for s in recording.segments[1:]] + [
        s.end_t for s in recording.segments[:-1]
    ]
    if not edges:
        return CheckResult(
            "gap-edges",
            title,
            Status.NOT_APPLICABLE,
            "No gaps or reboots inside the recording.",
        )
    usable = _usable(recording)
    t = usable["t_unix"].to_numpy(dtype=np.float64)
    v = usable["value_uv"].to_numpy(dtype=np.float64)
    key = usable["boot"].to_numpy(dtype=np.int64) * (1 << 40) + usable[
        "sample"
    ].to_numpy(dtype=np.int64)
    contiguous = np.diff(key) == 1
    steps = np.diff(v)[contiguous]
    if len(steps) < 100:
        return CheckResult(
            "gap-edges", title, Status.NOT_APPLICABLE, "Too few samples."
        )
    sigma = 1.4826 * float(np.median(np.abs(steps - np.median(steps))))
    if sigma == 0:
        return CheckResult(
            "gap-edges", title, Status.NOT_APPLICABLE, "The signal is flat."
        )
    jump_t = t[1:][contiguous][np.abs(steps) > JUMP_SIGMAS * sigma]
    near = np.zeros(len(jump_t), dtype=bool)
    for edge in edges:
        near |= np.abs(jump_t - edge) <= EDGE_WINDOW_S
    span = float(t[-1] - t[0]) if len(t) > 1 else 0.0
    share_time = min(1.0, len(edges) * 2 * EDGE_WINDOW_S / span) if span > 0 else 1.0
    at_edges = int(near.sum())
    expected = len(jump_t) * share_time
    evidence = {
        "edges": len(edges),
        "jumps": len(jump_t),
        "jumps_at_edges": at_edges,
        "expected_at_edges": round(expected, 3),
        "window_s": EDGE_WINDOW_S,
    }
    p = (
        float(
            stats.binomtest(
                at_edges, len(jump_t), share_time, alternative="greater"
            ).pvalue
        )
        if len(jump_t)
        else 1.0
    )
    evidence["p_value"] = p
    if at_edges >= 3 and p < 0.01:
        return CheckResult(
            "gap-edges",
            title,
            Status.WARNING,
            f"{at_edges} of {len(jump_t)} jumps fall within {EDGE_WINDOW_S:.0f} s "
            "of a gap or reboot: they are resumptions, not signal.",
            evidence,
        )
    return CheckResult(
        "gap-edges",
        title,
        Status.PASSED,
        f"Jumps do not crowd at the {len(edges)} edges ({at_edges} of {len(jump_t)}).",
        evidence,
    )


def check_plausibility(recording: Recording) -> CheckResult:
    """Typical value and background noise against gain and display unit."""
    title = dict(CHECKS)["plausibility"]
    usable = _usable(recording)
    if len(usable) < 2:
        return CheckResult(
            "plausibility", title, Status.NOT_APPLICABLE, "Too few samples."
        )
    v = usable["value_uv"].to_numpy(dtype=np.float64)
    typical = float(np.median(np.abs(v)))
    steps = np.diff(v)
    noise = 1.4826 * float(np.median(np.abs(steps - np.median(steps)))) / np.sqrt(2)
    words = usable["config_word"].dropna()
    gain = decode(int(words.iloc[0])).gain if not words.empty else None
    evidence: dict[str, object] = {
        "typical_uv": typical,
        "noise_uv": noise,
        "gain": gain,
        "display_unit": recording.display_unit,
    }
    problems: list[str] = []
    if gain is not None and typical > 0.8 * full_scale_uv(gain):
        problems.append(
            f"the typical value ({typical:.0f} µV) is above 80% of full scale "
            f"at gain {gain}: a lower gain would avoid clipping"
        )
    if recording.display_unit == "mV" and float(np.percentile(np.abs(v), 99)) < 100:
        problems.append("values stay below 100 µV, which a display in mV would flatten")
    summary = f"Typical value {typical:.1f} µV, background noise {noise:.3f} µV" + (
        f" at gain {gain}." if gain else "."
    )
    if problems:
        return CheckResult(
            "plausibility",
            title,
            Status.WARNING,
            summary + " " + _sentence("; ".join(problems)),
            evidence,
        )
    return CheckResult("plausibility", title, Status.PASSED, summary, evidence)


# ----------------------------------------------------------------- driver --


def run_checks(session: Session) -> dict[int, RecordingChecks]:
    """Run the eleven checks on every recording of a session."""
    by_node: dict[int, RecordingChecks] = {}
    session_wide = [n for n in session.notices if n.node is None]
    for number, recording in session.recordings.items():
        notices = session_wide + [n for n in session.notices if n.node == number]
        from_structure = session.manifest is None
        proposer = (
            "the shared package"
            if session.importer == "package"
            else "the input structure"
        )
        node = None if from_structure else session.manifest.node(number)  # type: ignore[union-attr]
        role_result, role, why, uncertain, windows = propose_role(
            recording,
            from_structure or (node is not None and node.is_organism),
            from_structure,
            proposer,
        )
        transient_result, transient_s, confidence, transient_why = estimate_transient(
            recording
        )
        if from_structure:
            hardware = (
                _from_notices("format", notices, _sentence(session.described)),
                _from_notices(
                    "completeness",
                    notices,
                    "Every file the input structure matches was read."
                    if session.importer != "package"
                    else "Every file of the shared package was read, and checked.",
                ),
                _from_notices(
                    "order", notices, "Samples in order, without duplicates."
                ),
                _not_applicable(
                    "values",
                    "The files hold values, not raw codes: nothing to compare.",
                ),
                check_declared_rate(recording),
                check_deduced_gaps(recording, _from_notices("boots-gaps", notices, "")),
                _not_applicable("quality", "The files carry no quality flags."),
            )
        else:
            hardware = (
                _from_notices(
                    "format",
                    notices,
                    f"Format usnea-sessione, revision {session.revision}.",
                ),
                _from_notices(
                    "completeness", notices, "Every file the manifest lists is present."
                ),
                _from_notices(
                    "order", notices, "Samples in order, without duplicates."
                ),
                _from_notices(
                    "values", notices, "Every written value matches its raw code."
                ),
                check_configurations_rate(
                    recording, _from_notices("configurations", notices, "")
                ),
                check_boots_gaps(recording, _from_notices("boots-gaps", notices, "")),
                check_quality(recording, _from_notices("quality", notices, "")),
            )
        results = (
            *hardware,
            role_result,
            transient_result,
            check_gap_edges(recording),
            check_plausibility(recording),
        )
        by_node[number] = RecordingChecks(
            node=number,
            results=results,
            proposal=Proposal(
                role=role,
                role_evidence=why,
                role_uncertain=uncertain,
                transient_s=transient_s,
                transient_confidence=confidence,
                transient_evidence=transient_why,
                excluded=windows,
            ),
        )
    return by_node
