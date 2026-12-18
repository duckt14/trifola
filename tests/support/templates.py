# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How the library's patch templates are built.

Each template answers one question about a recording, step by step: every
step is a comment frame whose text says what its nodes do and why, laid out
left to right in the order the analysis goes. The JSON files in the library
are what this module writes; a test checks that the two never drift apart.

Regenerate them with::

    uv run python -m support.templates   (from the tests folder)
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mycelia.cli.commands import LIBRARY
from mycelia.engine.editing import add_frame, change_frame
from mycelia.engine.patch import Link, Patch, PatchNode
from mycelia.engine.registry import Registry

FOLDER = LIBRARY / "patches"

NODE_WIDTH = 216.0
HEADER, ROW, FOOTER = 40.0, 22.0, 24.0
"""The sizes of a node on the canvas (``gui/patch/scene.py``)."""
PAD, GAP, COLUMN_GAP, FRAME_GAP = 24.0, 40.0, 40.0, 56.0
CHAR = 6.6
"""The width of a character of a frame's text, generously, in canvas units."""


@dataclass
class Step:
    """One step of a template: a frame, its text, its nodes in columns."""

    title: str
    text: str
    nodes: list[tuple[str, str, dict[str, Any], int]] = field(default_factory=list)
    columns: int = 1

    def node(self, key: str, identifier: str, column: int = 0, **params: Any) -> str:
        self.nodes.append((key, f"mycelia.{identifier}", dict(params), column))
        self.columns = max(self.columns, column + 1)
        return key


@dataclass
class Template:
    """A patch template: its card in the gallery, its steps and links."""

    name: str
    card: dict[str, Any]
    steps: list[Step] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)

    def step(self, title: str, text: str) -> Step:
        self.steps.append(Step(title, " ".join(text.split())))
        return self.steps[-1]

    def link(self, source: str, pin: str, target: str, into: str) -> None:
        self.links.append(Link(source, pin, target, into))

    def report(self, sections: list[str], figures: list[str]) -> None:
        """The last step: a report with every section and figure."""
        step = self.step(
            "Report",
            "Report gathers what each node found, in plain words, with its "
            "figures. Open it in the preview to read it, and export it from there.",
        )
        step.node("report", "reports.report", title=self.card["title"])
        for key in sections:
            self.link(key, "section", "report", "sections")
        for key in figures:
            self.link(key, "figure", "report", "figures")


def rows_of(registry: Registry, identifier: str) -> int:
    declaration = registry.resolve(identifier, "1.0.0").declaration
    return max(len(declaration.inputs), len(declaration.outputs), 1)


def lay_out(template: Template, registry: Registry) -> Patch:
    """Frames side by side, as tall as one another; nodes stacked in them."""
    widths = [
        s.columns * NODE_WIDTH + (s.columns - 1) * COLUMN_GAP + 2 * PAD
        for s in template.steps
    ]
    headers = []
    for step, width in zip(template.steps, widths, strict=True):
        per_line = max(10, int((width - 2 * PAD) / CHAR))
        lines = sum(math.ceil(len(p) / per_line) for p in step.text.split("\n"))
        headers.append(40.0 + 16.0 * lines + 24.0)
    top = max(headers)  # nodes start at the same height in every frame
    nodes: list[PatchNode] = []
    bottoms = []
    x = 0.0
    for step, width in zip(template.steps, widths, strict=True):
        heights = [top] * step.columns
        for key, identifier, params, column in step.nodes:
            left = x + PAD + column * (NODE_WIDTH + COLUMN_GAP)
            version = registry.resolve(identifier, "1.0.0").declaration.version
            nodes.append(
                PatchNode(key, identifier, version, params, (left, heights[column]))
            )
            tall = HEADER + ROW * rows_of(registry, identifier) + FOOTER
            heights[column] += tall + GAP + 3 * 15.0  # room for a result
        bottoms.append(max(heights))
        x += width + FRAME_GAP
    bottom = max(bottoms) + PAD - GAP
    patch = Patch(
        name=template.name,
        nodes=tuple(nodes),
        links=tuple(template.links),
        view={"template": template.card},
    )
    x = 0.0
    for k, (step, width) in enumerate(zip(template.steps, widths, strict=True)):
        patch, frame = add_frame(
            patch, f"{k + 1} · {step.title}", (x, 0.0, width, bottom)
        )
        patch = change_frame(patch, frame, text=step.text)
        x += width + FRAME_GAP
    return patch


# ------------------------------------------------------------- templates --


CONTROL_TEXT = {
    "shorted input": (
        " The control is the instrument alone (a shorted input): what it "
        "records, the specimen cannot be credited with."
    ),
    "inert substrate": (
        " The control is the electrodes in the substrate without the organism: "
        "what they record too is not the organism's."
    ),
}
"""What the first frame says of the control, by the role it starts from."""


def choose(t: Template, control: bool = False, text: str = "") -> Step:
    """The first step of every template: the session, and its channels.

    A recording is picked for every role of the card (``pick_<slot>``);
    ``text`` replaces what the frame says of the controls.
    """
    roles: dict[str, str] = t.card["roles"]
    controls = [slot for slot in roles if slot != "specimen"]
    if not text and controls:
        text = (
            CONTROL_TEXT[roles[controls[0]]]
            + " If your control is another channel, choose its role."
        )
    step = t.step(
        "Choose the recording",
        "Load session reads every channel of the session with its review "
        "sheet. Select recordings keeps the channel of the role named; change "
        "the role to look at another channel." + (" " + text.strip() if text else ""),
    )
    step.node("load", "input.load_session", session="")
    for slot, role in roles.items():
        step.node(f"pick_{slot}", "input.select_recordings", role=role)
        t.link("load", "recordings", f"pick_{slot}", "recordings")
    return step


def settle(t: Template, control: bool) -> None:
    step = t.step(
        "Let it settle",
        "The first hours after placing the electrodes are their settling, not "
        "the organism: Discard transient takes them out, for as long as the "
        "review sheet says.",
    )
    for who in ("specimen", "control") if control else ("specimen",):
        step.node(f"settle_{who}", "quality.discard_transient", from_sheet=True)
        t.link(f"pick_{who}", "first", f"settle_{who}", "recording")


def card(
    title: str,
    theme: str,
    order: int,
    question: str,
    gives: str,
    needs: list[str],
    control: str = "shorted input",
    controls: dict[str, str] | None = None,
    least: dict[str, int] | None = None,
    sessions: list[str] | None = None,
) -> dict[str, Any]:
    """A template's card in the gallery.

    ``controls`` names the control slots and their roles when there are
    several; ``least`` the fewest recordings of a slot's role the template
    needs; ``sessions`` the other nodes whose ``session`` the gallery fills.
    """
    roles = {"specimen": "living specimen"}
    if controls:
        roles.update(controls)
    elif "control" in needs:
        roles["control"] = control
    slots: dict[str, list[list[str]]] = {
        "session": [["load", "session"]] + [[k, "session"] for k in sessions or []],
    }
    for slot in roles:
        slots[slot] = [[f"pick_{slot}", "role"]]
    found = {
        "title": title,
        "theme": theme,
        "order": order,
        "question": question,
        "gives": gives,
        "needs": ["session", *needs],
        "roles": roles,
        "slots": slots,
    }
    if least:
        found["least"] = least
    return found


def first_look() -> Template:
    t = Template(
        "first_look",
        card(
            "First look",
            "The recording",
            1,
            "What did I record, and how much of it can I use?",
            "The recording's segments and gaps, its quality block by block, "
            "the good stretches, a figure of the raw signal and a report.",
            [],
        ),
    )
    choose(t, control=False)
    step = t.step(
        "How continuous is it?",
        "Segments lists the unbroken stretches. Continuity shows the coverage "
        "day by day and every gap. Integrity measures how much of the "
        "recording exists, and whether disturbances gather near the gaps.",
    )
    for key, identifier in (
        ("segments", "quality.segments"),
        ("continuity", "quality.continuity"),
        ("integrity", "quality.integrity"),
    ):
        step.node(key, identifier)
        t.link("pick_specimen", "first", key, "recording")
    step = t.step(
        "Is it sound?",
        "Block quality judges each half hour: steps of the contact, noise, "
        "saturation. Good stretches joins the good blocks into stretches long "
        "enough to analyse. Contact steps shows when the contact moved.",
    )
    step.node("blocks", "quality.block_quality")
    step.node("stretches", "quality.good_stretches")
    step.node("steps", "quality.contact_steps")
    for key in ("blocks", "steps", "stretches"):
        t.link("pick_specimen", "first", key, "recording")
    t.link("blocks", "blocks", "stretches", "blocks")
    t.link("blocks", "blocks", "continuity", "blocks")
    step = t.step(
        "Look at it",
        "Signal strips draws the raw signal, whole and enlarged. Look at the "
        "signal before trusting any number measured on it.",
    )
    step.node("strips", "figures.signal_strips")
    t.link("pick_specimen", "first", "strips", "specimen")
    t.report(
        ["segments", "continuity", "integrity", "blocks", "stretches", "steps"],
        ["strips"],
    )
    return t


def cleaning() -> Template:
    t = Template(
        "cleaning",
        card(
            "Cleaning",
            "The recording",
            2,
            "Which parts of the recording are the organism, and how do I keep "
            "only those?",
            "The recording without its settling, its excluded windows, its "
            "drift and its bad blocks, as a signal and as activity, ready for "
            "the analyses that follow.",
            [],
        ),
    )
    choose(t, control=False)
    settle(t, control=False)
    t.steps[-1].node("exclude", "quality.exclude_windows")
    t.steps[-1].text += (
        " Exclude windows leaves out what you marked in the sheet (a watering, "
        "a knock)."
    )
    t.link("settle_specimen", "recording", "exclude", "recording")
    step = t.step(
        "Remove the drift",
        "Electrodes drift slowly. Remove baseline subtracts a moving median: "
        "its window must be longer than the slowest activity you want to keep.",
    )
    step.node("baseline", "quality.remove_baseline")
    t.link("exclude", "recording", "baseline", "recording")
    step = t.step(
        "Keep the good blocks",
        "Block quality judges each half hour; Good stretches keeps the good "
        "blocks, joined into stretches long enough to analyse.",
    )
    step.node("blocks", "quality.block_quality")
    step.node("stretches", "quality.good_stretches")
    t.link("baseline", "recording", "blocks", "recording")
    t.link("blocks", "blocks", "stretches", "blocks")
    t.link("baseline", "recording", "stretches", "recording")
    step = t.step(
        "If pulses disturb",
        "For analyses of slow activity, Remove pulses makes a copy with the "
        "short pulses replaced by the baseline. Use it only where pulses "
        "would weigh on a slow measure.",
    )
    step.node("no_pulses", "quality.remove_pulses")
    t.link("stretches", "recording", "no_pulses", "recording")
    step = t.step(
        "Check the result",
        "Signal strips draws the cleaned signal. Activity index turns it into "
        "activity window by window, the form rhythms and states start from.",
    )
    step.node("strips", "figures.signal_strips")
    step.node("activity", "activity.activity_index")
    t.link("stretches", "recording", "strips", "specimen")
    t.link("stretches", "recording", "activity", "recording")
    t.report(
        [
            "settle_specimen",
            "exclude",
            "baseline",
            "blocks",
            "stretches",
            "no_pulses",
            "activity",
        ],
        ["strips"],
    )
    return t


def noise_and_instrument() -> Template:
    t = Template(
        "noise_and_instrument",
        card(
            "Noise and the instrument",
            "The recording",
            3,
            "How far does the specimen stand above what the instrument alone records?",
            "Noise curves and spectra of specimen and control, how many times "
            "larger the specimen's noise is, whether it comes in bouts, three "
            "figures and a report.",
            ["control"],
        ),
    )
    choose(t, control=True)
    settle(t, control=True)
    step = t.step(
        "A fair comparison?",
        "Control coupling checks that the control has the same order of level "
        "and the same kind of noise as the specimen: otherwise comparing them "
        "says little.",
    )
    step.node("coupling", "origin.control_coupling")
    t.link("settle_specimen", "recording", "coupling", "specimen")
    t.link("settle_control", "recording", "coupling", "control")
    step = t.step(
        "Noise at every scale",
        "Allan deviation measures the noise at each window length, for both. "
        "Specimen over instrument says how many times larger the specimen's "
        "noise is, scale by scale.",
    )
    for who in ("specimen", "control"):
        step.node(f"curve_{who}", "noise.allan_deviation")
        t.link(f"settle_{who}", "recording", f"curve_{who}", "recording")
    step.node("over", "noise.over_instrument")
    t.link("curve_specimen", "curve", "over", "specimen")
    t.link("curve_control", "curve", "over", "instrument")
    step = t.step(
        "In frequency, hour by hour",
        "Spectral density shows how much of each signal lies at each "
        "frequency. Hourly stationarity checks that the specimen's noise stays "
        "the same from hour to hour, so that the averages hold.",
    )
    for who in ("specimen", "control"):
        step.node(f"spectrum_{who}", "noise.spectral_density")
        t.link(f"settle_{who}", "recording", f"spectrum_{who}", "recording")
        t.link(f"curve_{who}", "curve", f"spectrum_{who}", "curve")
    step.node("stationarity", "noise.hourly_stationarity")
    t.link("settle_specimen", "recording", "stationarity", "recording")
    step = t.step(
        "Does it come in bouts?",
        "Spectrogram shows how the spectrum changes over time; Row-by-row "
        "contrast says whether the specimen swings more than the control, and "
        "at which time scale.",
    )
    for who in ("specimen", "control"):
        step.node(f"spectrogram_{who}", "noise.spectrogram")
        t.link(f"settle_{who}", "recording", f"spectrogram_{who}", "recording")
    step.node("contrast", "noise.spectrogram_contrast")
    t.link("spectrogram_specimen", "map", "contrast", "specimen")
    t.link("spectrogram_control", "map", "contrast", "control")
    step = t.step(
        "Figures",
        "The noise curves side by side, the spectra with their stability, and "
        "the spectrogram against the control's.",
    )
    step.node("noise_figure", "figures.noise_figure")
    t.link("curve_specimen", "curve", "noise_figure", "specimen")
    t.link("curve_control", "curve", "noise_figure", "instrument")
    step.node("spectra_figure", "figures.spectra_figure")
    t.link("spectrum_specimen", "spectrum", "spectra_figure", "specimen")
    t.link("spectrum_control", "spectrum", "spectra_figure", "instrument")
    t.link("stationarity", "hours", "spectra_figure", "hours")
    t.link("curve_specimen", "curve", "spectra_figure", "specimen_curve")
    t.link("curve_control", "curve", "spectra_figure", "instrument_curve")
    step.node("spectrogram_figure", "figures.spectrogram_figure")
    t.link("settle_specimen", "recording", "spectrogram_figure", "recording")
    t.link("spectrogram_specimen", "map", "spectrogram_figure", "map")
    t.link("spectrogram_control", "map", "spectrogram_figure", "control_map")
    t.report(
        [
            "coupling",
            "curve_specimen",
            "curve_control",
            "over",
            "spectrum_specimen",
            "stationarity",
            "contrast",
        ],
        ["noise_figure", "spectra_figure", "spectrogram_figure"],
    )
    return t


def pulses() -> Template:
    t = Template(
        "pulses",
        card(
            "Pulses",
            "Events",
            4,
            "Are there pulses, and do they come from the organism?",
            "The pulses of specimen and control, whether the specimen has more "
            "size for size, whether they look like the organism's or like "
            "artefacts, their shapes, figures and a report.",
            ["control"],
            control="inert substrate",
        ),
    )
    choose(t, control=True)
    settle(t, control=True)
    step = t.step(
        "Find the pulses",
        "Short pulses finds rare, large, brief departures from the local "
        "baseline, on the specimen and on the control alike.",
    )
    for who in ("specimen", "control"):
        step.node(f"pulses_{who}", "events.short_pulses")
        t.link(f"settle_{who}", "recording", f"pulses_{who}", "recording")
    step = t.step(
        "More than the control?",
        "Control coupling checks that the comparison is fair. Counts at a "
        "common amplitude asks whether the specimen has more pulses, size for "
        "size: each channel finds its pulses at its own threshold, so counting "
        "them as they are would let the noise decide.",
    )
    step.node("coupling", "origin.control_coupling")
    t.link("settle_specimen", "recording", "coupling", "specimen")
    t.link("settle_control", "recording", "coupling", "control")
    step.node("common", "statistics.common_amplitude")
    t.link("pulses_specimen", "pulses", "common", "a")
    t.link("pulses_control", "pulses", "common", "b")
    step = t.step(
        "Are they the organism's?",
        "Artefacts often go both ways alike, last like the control's pulses, "
        "or come where the electrode slides. Polarity, Polarity comparison, "
        "Duration comparison and Drift association look at each.",
    )
    step.node("polarity", "origin.polarity")
    t.link("pulses_specimen", "pulses", "polarity", "events")
    step.node("polarities", "origin.polarity_comparison")
    step.node("durations", "origin.duration_comparison")
    for key in ("polarities", "durations"):
        t.link("pulses_specimen", "pulses", key, "specimen")
        t.link("pulses_control", "pulses", key, "control")
    step.node("drift", "origin.drift_association")
    t.link("settle_specimen", "recording", "drift", "recording")
    t.link("pulses_specimen", "pulses", "drift", "pulses")
    step = t.step(
        "Their shapes",
        "Event shapes measures every pulse: peak, rise, decay, width. The two "
        "figures draw them, the specimen's beside the control's.",
    )
    step.node("shapes", "events.event_shapes")
    t.link("pulses_specimen", "pulses", "shapes", "events")
    t.link("settle_specimen", "recording", "shapes", "recording")
    step.node("pulse_figure", "figures.pulse_shapes")
    t.link("settle_specimen", "recording", "pulse_figure", "specimen")
    t.link("pulses_specimen", "pulses", "pulse_figure", "specimen_pulses")
    t.link("settle_control", "recording", "pulse_figure", "control")
    t.link("pulses_control", "pulses", "pulse_figure", "control_pulses")
    step.node("event_figure", "figures.event_figures")
    t.link("pulses_specimen", "pulses", "event_figure", "events")
    t.link("settle_specimen", "recording", "event_figure", "recording")
    t.report(
        [
            "pulses_specimen",
            "pulses_control",
            "coupling",
            "common",
            "polarity",
            "polarities",
            "durations",
            "drift",
            "shapes",
        ],
        ["pulse_figure", "event_figure"],
    )
    return t


def prepared(t: Template, slots: list[str], many: bool = False) -> dict[str, str]:
    """A step that takes the settling and the excluded windows out.

    Returns, by slot, the key of the node whose output is the prepared
    recording (pin ``recording``, or ``recordings`` with ``many``).
    """
    step = t.step(
        "Let it settle, leave out what you marked",
        "The first hours after placing the electrodes are their settling, not "
        "the organism: Discard transient takes them out, for as long as the "
        "review sheet says. Exclude windows leaves out what you marked in the "
        "sheet (a watering, a knock)."
        + (" On a set, each channel follows its own sheet." if many else ""),
    )
    pin = "recordings" if many else "recording"
    found = {}
    for slot in slots:
        step.node(f"settle_{slot}", "quality.discard_transient", from_sheet=True)
        t.link(f"pick_{slot}", "selected" if many else "first", f"settle_{slot}", pin)
        step.node(f"windows_{slot}", "quality.exclude_windows", column=1)
        t.link(f"settle_{slot}", pin, f"windows_{slot}", pin)
        found[slot] = f"windows_{slot}"
    return found


def slow_events() -> Template:
    t = Template(
        "slow_events",
        card(
            "Slow events and level changes",
            "Events",
            5,
            "Does the level move slowly, and does it come back?",
            "The slow events and their shapes, the changes of level told apart "
            "into pulses that return and steps that stay, the jumps of the "
            "contact to rule out, figures and a report.",
            [],
        ),
    )
    choose(t)
    ready = prepared(t, ["specimen"])["specimen"]
    step = t.step(
        "Set the pulses aside",
        "Large brief pulses can be taken for changes of level. Remove pulses "
        "makes a copy with the short pulses replaced by the baseline; the slow "
        "detectors work on that copy.",
    )
    step.node("no_pulses", "quality.remove_pulses")
    t.link(ready, "recording", "no_pulses", "recording")
    step = t.step(
        "Slow events",
        "Slow events finds changes of level that last minutes, well above the "
        "noise. Event shapes measures each one: size, rise, decay, width.",
    )
    step.node("slow", "events.slow_events")
    t.link("no_pulses", "recording", "slow", "recording")
    step.node("shapes", "events.event_shapes")
    t.link("slow", "events", "shapes", "events")
    t.link("no_pulses", "recording", "shapes", "recording")
    step = t.step(
        "Does it come back?",
        "A pulse returns to where it was, a step stays. Scale scan tries the "
        "detector at many window lengths and suggests one; Level changes uses "
        "it and tells the two apart.",
    )
    step.node("scan", "events.scale_scan")
    t.link("no_pulses", "recording", "scan", "recording")
    step.node("changes", "events.level_changes")
    t.link("no_pulses", "recording", "changes", "recording")
    t.link("scan", "suggestion", "changes", "suggestion")
    step = t.step(
        "Or the contact?",
        "A step can be the electrode moving, not the organism. Contact steps "
        "finds the abrupt jumps of the contact: compare their times with the "
        "steps found before.",
    )
    step.node("contact", "quality.contact_steps")
    t.link(ready, "recording", "contact", "recording")
    step = t.step(
        "Look at them",
        "Event figures draws every slow event, Signal strips the signal they "
        "come from.",
    )
    step.node("event_figure", "figures.event_figures")
    t.link("slow", "events", "event_figure", "events")
    t.link("no_pulses", "recording", "event_figure", "recording")
    step.node("strips", "figures.signal_strips")
    t.link(ready, "recording", "strips", "specimen")
    t.report(
        [
            "settle_specimen",
            "windows_specimen",
            "no_pulses",
            "slow",
            "shapes",
            "changes",
            "contact",
        ],
        ["event_figure", "strips"],
    )
    return t


def propagation() -> Template:
    t = Template(
        "propagation",
        card(
            "Propagation",
            "Events",
            6,
            "Does activity travel from one electrode to another?",
            "The delays between every pair of channels and whether they beat "
            "chance, whether events come together on several channels, a "
            "figure and a report.",
            ["channels"],
            least={"specimen": 2},
        ),
    )
    choose(
        t,
        text="Here every channel of the role is kept, as a set: at least two "
        "electrodes on one organism.",
    )
    ready = prepared(t, ["specimen"], many=True)["specimen"]
    step = t.step(
        "Delays between channels",
        "Propagation filters every channel to one band and measures, pair by "
        "pair, the delay at which they agree best, against shuffled copies. "
        "Write the electrodes' positions to get a speed; choose a preset or "
        "set the band for your organism. A delay of zero on every pair is what "
        "interference reaching all electrodes at once looks like: when the "
        "channels share their sample times (one converter), Common mode can "
        "take it out first.",
    )
    step.node("delays", "events.propagation")
    t.link(ready, "recordings", "delays", "recordings")
    step = t.step(
        "Together on several channels?",
        "Band events finds events in the same band on every channel; "
        "Coincidence asks whether channels have them together more often "
        "than chance would.",
    )
    step.node("band", "events.band_events")
    t.link(ready, "recordings", "band", "recordings")
    step.node("together", "events.coincidence")
    t.link("band", "events", "together", "events")
    step = t.step(
        "Look at them",
        "Event figures draws the events of every channel.",
    )
    step.node("event_figure", "figures.event_figures")
    t.link("band", "events", "event_figure", "events")
    t.link(ready, "recordings", "event_figure", "recordings")
    t.report(
        ["settle_specimen", "windows_specimen", "delays", "band", "together"],
        ["event_figure"],
    )
    return t


def origin() -> Template:
    t = Template(
        "origin",
        card(
            "Is it the organism?",
            "Events",
            7,
            "Does the signal come from the organism, or from the instrument "
            "and the electrodes?",
            "The specimen against the instrument alone and against the "
            "electrodes without the organism: whether the comparisons are fair, "
            "noise at every scale, pulses size for size, the marks artefacts "
            "leave, figures and a report.",
            ["control"],
            controls={"instrument": "shorted input", "substrate": "inert substrate"},
        ),
    )
    choose(
        t,
        text="Two controls: the instrument alone (a shorted input) and the "
        "electrodes in the substrate without the organism. What either records "
        "too is not the organism's; if yours are other channels, choose their "
        "roles.",
    )
    ready = prepared(t, ["specimen", "instrument", "substrate"])
    specimen, instrument, substrate = (
        ready["specimen"],
        ready["instrument"],
        ready["substrate"],
    )
    step = t.step(
        "Fair comparisons?",
        "Control coupling checks that each control has the same order of "
        "level and the same kind of noise as the specimen: otherwise comparing "
        "them says little.",
    )
    for slot in ("instrument", "substrate"):
        step.node(f"coupling_{slot}", "origin.control_coupling")
        t.link(specimen, "recording", f"coupling_{slot}", "specimen")
        t.link(ready[slot], "recording", f"coupling_{slot}", "control")
    step = t.step(
        "Above the instrument?",
        "Allan deviation measures the noise of each channel at every window "
        "length; Specimen over instrument says how many times larger the "
        "specimen's is, scale by scale.",
    )
    for slot in ("specimen", "instrument", "substrate"):
        step.node(f"curve_{slot}", "noise.allan_deviation")
        t.link(ready[slot], "recording", f"curve_{slot}", "recording")
    step.node("over", "noise.over_instrument")
    t.link("curve_specimen", "curve", "over", "specimen")
    t.link("curve_instrument", "curve", "over", "instrument")
    step = t.step(
        "Unlike the electrodes?",
        "The spectrogram of the specimen against that of the electrodes "
        "without the organism: Row-by-row contrast says whether the specimen "
        "swings more, and at which time scale.",
    )
    for slot in ("specimen", "substrate"):
        step.node(f"spectrogram_{slot}", "noise.spectrogram")
        t.link(ready[slot], "recording", f"spectrogram_{slot}", "recording")
    step.node("contrast", "noise.spectrogram_contrast")
    t.link("spectrogram_specimen", "map", "contrast", "specimen")
    t.link("spectrogram_substrate", "map", "contrast", "control")
    step = t.step(
        "More pulses, size for size?",
        "Short pulses finds the pulses of each channel at its own threshold; "
        "Counts at a common amplitude compares the specimen with each control "
        "size for size, so the noise does not decide.",
    )
    for slot in ("specimen", "instrument", "substrate"):
        step.node(f"pulses_{slot}", "events.short_pulses")
        t.link(ready[slot], "recording", f"pulses_{slot}", "recording")
    for slot in ("instrument", "substrate"):
        step.node(f"common_{slot}", "statistics.common_amplitude", column=1)
        t.link("pulses_specimen", "pulses", f"common_{slot}", "a")
        t.link(f"pulses_{slot}", "pulses", f"common_{slot}", "b")
    step = t.step(
        "The marks of artefacts",
        "Artefacts often go both ways alike, last like the electrodes' own "
        "pulses, or come where the baseline slides. Polarity, Polarity "
        "comparison, Duration comparison and Drift association look at each.",
    )
    step.node("polarity", "origin.polarity")
    t.link("pulses_specimen", "pulses", "polarity", "events")
    step.node("polarities", "origin.polarity_comparison")
    step.node("durations", "origin.duration_comparison")
    for key in ("polarities", "durations"):
        t.link("pulses_specimen", "pulses", key, "specimen")
        t.link("pulses_substrate", "pulses", key, "control")
    step.node("drift", "origin.drift_association")
    t.link(specimen, "recording", "drift", "recording")
    t.link("pulses_specimen", "pulses", "drift", "pulses")
    step = t.step(
        "Figures",
        "The three signals together, the three noise curves with the pulses, "
        "and the specimen's pulses beside the electrodes'.",
    )
    step.node("strips", "figures.signal_strips")
    t.link(specimen, "recording", "strips", "specimen")
    t.link(instrument, "recording", "strips", "instrument")
    t.link(substrate, "recording", "strips", "substrate")
    step.node("noise_figure", "figures.noise_figure")
    t.link("curve_specimen", "curve", "noise_figure", "specimen")
    t.link("curve_instrument", "curve", "noise_figure", "instrument")
    t.link("curve_substrate", "curve", "noise_figure", "substrate")
    t.link("pulses_specimen", "pulses", "noise_figure", "specimen_pulses")
    t.link("pulses_instrument", "pulses", "noise_figure", "instrument_pulses")
    step.node("pulse_figure", "figures.pulse_shapes")
    t.link(specimen, "recording", "pulse_figure", "specimen")
    t.link("pulses_specimen", "pulses", "pulse_figure", "specimen_pulses")
    t.link(substrate, "recording", "pulse_figure", "control")
    t.link("pulses_substrate", "pulses", "pulse_figure", "control_pulses")
    t.link("pulses_instrument", "pulses", "pulse_figure", "instrument_pulses")
    t.report(
        [
            "coupling_instrument",
            "coupling_substrate",
            "curve_specimen",
            "over",
            "contrast",
            "pulses_specimen",
            "common_instrument",
            "common_substrate",
            "polarity",
            "polarities",
            "durations",
            "drift",
        ],
        ["strips", "noise_figure", "pulse_figure"],
    )
    return t


def environment() -> Template:
    t = Template(
        "environment",
        card(
            "The environment",
            "Surroundings",
            8,
            "Does the activity follow temperature, humidity, pressure or light?",
            "The sensors checked, the activity beside each reading with its "
            "delay, which reading tells something the others do not, whether "
            "the good blocks were kept in other conditions, the activity left "
            "once the environment is taken out, and a report.",
            ["environment"],
            sessions=["environment"],
        ),
    )
    step = choose(
        t,
        text="Load environment reads the readings of the same session: "
        "temperature, humidity, pressure, light.",
    )
    step.node("environment", "input.load_environment", session="")
    ready = prepared(t, ["specimen"])["specimen"]
    step = t.step(
        "Can the sensors be trusted?",
        "Sensor check looks at each reading: coverage, resolution, time stuck "
        "at its top. Leave out a reading it flags (Variables, in the nodes "
        "that follow). Derived environment adds what the readings imply: "
        "vapour pressure deficit, dew point, rates of change, light on or off.",
    )
    step.node("sensors", "environment.sensor_check")
    t.link("environment", "environment", "sensors", "environment")
    step.node("derived", "environment.derived_environment")
    t.link("environment", "environment", "derived", "environment")
    step = t.step(
        "Activity over time",
        "Activity index turns the signal into one number per ten minutes: how "
        "active it is there. The environment is compared with this.",
    )
    step.node("activity", "activity.activity_index")
    t.link(ready, "recording", "activity", "recording")
    step = t.step(
        "Does it follow the environment?",
        "Environmental coupling asks, reading by reading, whether the "
        "activity follows it and with what delay, against shuffled copies. "
        "Readings move together (warm days are dry): Joint regression asks "
        "which one tells something the others do not.",
    )
    for key, identifier in (
        ("coupling", "environment.environmental_coupling"),
        ("joint", "environment.joint_regression"),
    ):
        step.node(key, identifier)
        t.link("activity", "activity", key, "activity")
        t.link("derived", "environment", key, "environment")
    step = t.step(
        "Kept in other conditions?",
        "If the blocks set aside as bad were warmer, or darker, the good ones "
        "are not a fair sample. Block quality judges each half hour, At times "
        "reads the environment beside each block, Selection bias compares "
        "the kept with the set aside.",
    )
    step.node("blocks", "quality.block_quality")
    t.link(ready, "recording", "blocks", "recording")
    step.node("at_blocks", "environment.at_times")
    t.link("blocks", "blocks", "at_blocks", "table")
    t.link("derived", "environment", "at_blocks", "environment")
    step.node("bias", "quality.selection_bias")
    t.link("at_blocks", "table", "bias", "blocks")
    step = t.step(
        "What the environment does not explain",
        "Remove environment takes away the part of the activity that "
        "temperature explains (change Variables for other readings): what is "
        "left is what the organism does beyond following the conditions, for "
        "the rhythms and states templates.",
    )
    step.node("left", "environment.remove_environment")
    t.link("activity", "activity", "left", "activity")
    t.link("derived", "environment", "left", "environment")
    t.report(
        [
            "settle_specimen",
            "windows_specimen",
            "sensors",
            "derived",
            "activity",
            "coupling",
            "joint",
            "bias",
            "left",
        ],
        [],
    )
    return t


def with_environment(t: Template, text: str) -> Step:
    """The first step, with the session's environment loaded beside it."""
    step = choose(t, text=text)
    step.node("environment", "input.load_environment", session="")
    return step


def activity_step(t: Template, ready: str, text: str = "") -> None:
    step = t.step(
        "Activity over time",
        "Activity index turns the signal into one number per ten minutes: how "
        "active it is there." + (" " + text if text else ""),
    )
    step.node("activity", "activity.activity_index")
    t.link(ready, "recording", "activity", "recording")


def responses() -> Template:
    t = Template(
        "responses",
        card(
            "Responses to events",
            "Surroundings",
            9,
            "Does the organism respond when something happens: the light comes "
            "on, the sun rises, the air dries?",
            "The moments the environment changes, the activity around each "
            "one against chance, its curve before and after, and a report.",
            ["environment"],
            sessions=["environment"],
        ),
    )
    with_environment(
        t,
        "Load environment reads the readings of the same session: the events "
        "are found in them.",
    )
    ready = prepared(t, ["specimen"])["specimen"]
    activity_step(t, ready, "The responses are looked for in this.")
    step = t.step(
        "When does something happen?",
        "Environmental transitions finds the moments a reading changes state "
        "and stays there: here the light coming on and going off. Choose "
        "another preset (sunrise and sunset, air leaving saturation) or a "
        "reading and threshold of your own. Any events can be looked around "
        "instead, such as pulses.",
    )
    step.node(
        "transitions",
        "environment.environmental_transitions",
        preset="light on and off",
    )
    t.link("environment", "environment", "transitions", "environment")
    step = t.step(
        "A response beyond chance?",
        "Response around events averages the activity in the hours before and "
        "after each event, from the level just before, and compares it with "
        "moments drawn at random. When the activity has a daily rhythm, "
        "choose 'same hour, other days' in Chance: daily events would "
        "otherwise seem to cause what the rhythm does anyway.",
    )
    step.node("response", "environment.response_around_events")
    t.link("activity", "activity", "response", "activity")
    t.link("transitions", "events", "response", "events")
    step = t.step(
        "In what conditions?",
        "At times reads every reading at each event: the conditions in which "
        "the organism responded, or did not.",
    )
    step.node("conditions", "environment.at_times")
    t.link("environment", "environment", "conditions", "environment")
    t.link("transitions", "events", "conditions", "events")
    t.report(
        [
            "settle_specimen",
            "windows_specimen",
            "activity",
            "transitions",
            "response",
            "conditions",
        ],
        [],
    )
    return t


def rhythms() -> Template:
    t = Template(
        "rhythms",
        card(
            "Rhythms",
            "Rhythms",
            10,
            "Is there a rhythm, at what period, and what does one turn of it "
            "look like?",
            "The periods found beyond chance, whether a second peak is a rhythm "
            "or a harmonic, the fit of a daily rhythm with its uncertainty, its "
            "average cycle, a rhythm hidden in noise, and a report.",
            [],
        ),
    )
    choose(t, text="A rhythm needs several of its periods: a daily one, days.")
    ready = prepared(t, ["specimen"])["specimen"]
    activity_step(t, ready, "Rhythms are looked for in this.")
    step = t.step(
        "Is there a rhythm?",
        "Rhythm search scans periods from one hour to three days and keeps "
        "the peaks that beat shuffled copies. Harmonic test asks whether a "
        "second peak (8 h beside 24 h) is a rhythm of its own or the shape of "
        "the first: set the two periods to those found.",
    )
    step.node("search", "rhythms.rhythm_search")
    step.node("harmonic", "rhythms.harmonic_test")
    for key in ("search", "harmonic"):
        t.link("activity", "activity", key, "activity")
    step = t.step(
        "The daily rhythm",
        "Rhythm fit fits a rhythm near 24 hours, with its size, its peak hour "
        "and their uncertainty; set another period if the search found one. "
        "Average cycle shows what one turn looks like, at the period fitted.",
    )
    step.node("fit", "rhythms.rhythm_fit")
    t.link("activity", "activity", "fit", "activity")
    step.node("cycle", "rhythms.average_cycle")
    t.link("activity", "activity", "cycle", "activity")
    t.link("fit", "channels", "cycle", "periods")
    step = t.step(
        "Hidden in the noise?",
        "Latent oscillator estimates an oscillation that may lie behind the "
        "activity even when the spectrum shows no clear peak.",
    )
    step.node("latent", "states.latent_oscillator")
    t.link("activity", "activity", "latent", "activity")
    t.report(
        [
            "settle_specimen",
            "windows_specimen",
            "activity",
            "search",
            "harmonic",
            "fit",
            "cycle",
            "latent",
        ],
        [],
    )
    return t


def phase() -> Template:
    t = Template(
        "phase",
        card(
            "Phase and the clock",
            "Rhythms",
            11,
            "Does the daily rhythm keep time, and with what: the clock, the "
            "sunrise, the warmth?",
            "The rhythm cycle by cycle (steady, drifting or jumping), its size "
            "and phase moment by moment, what it keeps time with, whether its "
            "period holds at every temperature, whether warmer swings make it "
            "larger, and a report.",
            ["environment"],
            sessions=["environment"],
        ),
    )
    with_environment(
        t,
        "Load environment reads the readings of the same session. The rhythm "
        "needs many cycles: ten days or more.",
    )
    ready = prepared(t, ["specimen"])["specimen"]
    activity_step(t, ready)
    step = t.step(
        "Days, sunrise and sunset",
        "Derived environment works out day by day what the readings imply. "
        "For sunrise and sunset, turn on Location and give the place; "
        "without it the light the sensor saw stands in.",
    )
    step.node("derived", "environment.derived_environment")
    t.link("environment", "environment", "derived", "environment")
    step = t.step(
        "Does it keep time?",
        "Phase over time follows the rhythm cycle by cycle: is its phase "
        "steady, drifting or jumping? Phase tracker follows its size and "
        "phase moment by moment, as it strengthens or fades.",
    )
    step.node("cycles", "rhythms.phase_over_time")
    step.node("tracker", "rhythms.phase_tracker")
    for key in ("cycles", "tracker"):
        t.link("activity", "activity", key, "activity")
    step = t.step(
        "What does it keep time with?",
        "Phase anchors compares the peak of each cycle with the clock, the "
        "sunrise, the sunset and the warmest moment of the day: the one it "
        "holds closest to sets it.",
    )
    step.node("anchors", "rhythms.phase_anchors")
    t.link("cycles", "cycles", "anchors", "cycles")
    t.link("derived", "days", "anchors", "days")
    t.link("derived", "environment", "anchors", "environment")
    step = t.step(
        "Does the warmth change it?",
        "A clock keeps its period whether warm or cold: Period by condition "
        "compares the period in bands of temperature. Amplitude coupling asks "
        "whether the rhythm grows on days with a wider swing of temperature.",
    )
    step.node("compensation", "rhythms.period_by_condition")
    t.link("cycles", "cycles", "compensation", "cycles")
    t.link("derived", "environment", "compensation", "condition")
    step.node("amplitude", "rhythms.amplitude_coupling")
    t.link("activity", "activity", "amplitude", "activity")
    t.link("derived", "environment", "amplitude", "environment")
    t.report(
        [
            "settle_specimen",
            "windows_specimen",
            "activity",
            "derived",
            "cycles",
            "tracker",
            "anchors",
            "compensation",
            "amplitude",
        ],
        [],
    )
    return t


def states() -> Template:
    t = Template(
        "states",
        card(
            "States and a device index",
            "States",
            12,
            "Does the organism pass through distinct states, and can one number "
            "follow them on a small device?",
            "The signal described window by window, whether it falls into "
            "states or a continuum, one index of state with its weights and a "
            "file for a device, how the state moves and returns, and a report.",
            [],
        ),
    )
    choose(t)
    ready = prepared(t, ["specimen"])["specimen"]
    step = t.step(
        "Describe each window",
        "State features describes every hour of signal with a set of "
        "numbers: the shape of its spectrum, its spread, its trend. Choose a "
        "preset, or set the bands for your organism.",
    )
    step.node("features", "states.state_features")
    t.link(ready, "recording", "features", "recording")
    step = t.step(
        "Distinct states?",
        "State classes tries two to six classes and asks whether they are "
        "real (stable on resampling, beyond a random cloud) or whether the "
        "activity is a continuum.",
    )
    step.node("classes", "states.state_classes")
    t.link("features", "features", "classes", "features")
    step = t.step(
        "One number for the state",
        "State index sums up the state in one number per window and checks "
        "that it stays the same from period to period. Write a folder in "
        "Export folder to get the file a device (such as an ESP32) reads.",
    )
    step.node("index", "states.state_index")
    t.link("features", "features", "index", "features")
    step = t.step(
        "How the state moves",
        "Relaxation dynamics measures how fast the index returns to its "
        "level and how hard it is pushed; Recurrence asks whether it comes "
        "back along the same paths, beyond chance.",
    )
    step.node("relaxation", "states.relaxation_dynamics")
    step.node("recurrence", "states.recurrence")
    for key in ("relaxation", "recurrence"):
        t.link("index", "index", key, "activity")
    t.report(
        [
            "settle_specimen",
            "windows_specimen",
            "features",
            "classes",
            "index",
            "relaxation",
            "recurrence",
        ],
        [],
    )
    return t


def states_in_time() -> Template:
    t = Template(
        "states_in_time",
        card(
            "States in time",
            "States",
            13,
            "When does the organism change state for good, does one state "
            "follow another in an order, and did the environment change then?",
            "The lasting changes of level and of the environment at the same "
            "moments, the states window by window and the order they follow, "
            "how the dynamics differ between warm and cold, and a report.",
            ["environment"],
            sessions=["environment"],
        ),
    )
    with_environment(
        t,
        "Load environment reads the readings of the same session: a change of "
        "state is set beside them. Lasting changes need days.",
    )
    ready = prepared(t, ["specimen"])["specimen"]
    activity_step(t, ready)
    step = t.step(
        "Changes for good",
        "Change points finds when the level of activity changes and stays "
        "changed (at least a day apart), against shuffled copies, and whether "
        "the environment changed at the same moments.",
    )
    step.node("changes", "states.change_points")
    t.link("activity", "activity", "changes", "activity")
    t.link("environment", "environment", "changes", "environment")
    step = t.step(
        "States, and their order",
        "State features describes every hour; State classes asks whether it "
        "falls into states. Motif syntax then asks whether the states follow "
        "one another in an order, beyond shuffles within each day.",
    )
    step.node("features", "states.state_features")
    t.link(ready, "recording", "features", "recording")
    t.link("environment", "environment", "features", "environment")
    step.node("classes", "states.state_classes")
    t.link("features", "features", "classes", "features")
    step.node("order", "motifs.motif_syntax", column=1)
    t.link("classes", "classes", "order", "classes")
    step = t.step(
        "Warm and cold",
        "Relaxation dynamics measures how fast the activity returns to its "
        "level and how hard it is pushed, in bands of temperature: does the "
        "organism move differently when warm? Change Variable for another "
        "reading.",
    )
    step.node("relaxation", "states.relaxation_dynamics", compare="variable")
    t.link("activity", "activity", "relaxation", "activity")
    t.link("environment", "environment", "relaxation", "environment")
    t.report(
        [
            "settle_specimen",
            "windows_specimen",
            "activity",
            "changes",
            "features",
            "classes",
            "order",
            "relaxation",
        ],
        [],
    )
    return t


def motif_steps(
    t: Template, found: str, source: tuple[str, str] | None, recording: str
) -> None:
    """Families, context, order, detectors and the catalogue of ``found``.

    ``recording`` is the recording the motifs were found in: its organism
    goes with the catalogue's proposals and decides what they are compared
    with.
    """
    step = t.step(
        "Families of motifs",
        "Motif families gathers the motifs that resemble each other, in shape "
        "and in duration, and asks whether the families are real: stable on "
        "resampling, beyond a random cloud of shapes.",
    )
    step.node("families", "motifs.motif_families")
    t.link(found, "shapes", "families", "shapes")
    t.link(found, "occurrences", "families", "occurrences")
    step = t.step(
        "When, and in what order?",
        "Motif context asks whether a family prefers an hour of the day, "
        "against the same occurrences shifted in time. Motif syntax asks "
        "whether families follow one another in an order, beyond shuffles "
        "within each day.",
    )
    step.node("context", "motifs.motif_context")
    t.link("families", "occurrences", "context", "occurrences")
    step.node("syntax", "motifs.motif_syntax")
    t.link("families", "occurrences", "syntax", "occurrences")
    step = t.step(
        "Detectors for a device",
        "Motif detector export turns each family into a detector a small "
        "device can run as the signal arrives"
        + (", and tries it on this recording." if source else ".")
        + " Write a folder in Export folder to get the file.",
    )
    step.node("detectors", "motifs.motif_detector_export")
    t.link(found, "motifs", "detectors", "motifs")
    t.link("families", "families", "detectors", "families")
    if source is not None:
        t.link(source[0], source[1], "detectors", source[1])
    step = t.step(
        "The catalogue",
        "Catalogue match compares each family with the motifs already "
        "catalogued (yours and those received), against chance: a family that "
        "matches is a sighting, waiting for you to record it. Catalogue propose "
        "turns each family found beyond chance into a proposed entry, waiting "
        "for you to accept it with a name of your own, or to decline it. "
        "Nothing enters a catalogue without your decision.",
    )
    for key in ("match", "propose"):
        step.node(key, f"motifs.catalogue_{key}")
        t.link("families", "families", key, "families")
        t.link(found, "shapes", key, "shapes")
        t.link(recording, "recording", key, "recordings")
    t.link("families", "occurrences", "propose", "occurrences")
    t.report(
        [
            "settle_specimen",
            "windows_specimen",
            found,
            "families",
            "context",
            "syntax",
            "detectors",
            "match",
            "propose",
        ],
        [],
    )


def signal_motifs() -> Template:
    t = Template(
        "signal_motifs",
        card(
            "Motifs in the signal",
            "Motifs",
            14,
            "Does the organism repeat the same shape of activity?",
            "The shapes that return beyond chance, gathered into families, the "
            "hours they prefer and the order they follow, detectors for a "
            "device, what the catalogue has seen before and proposes, and a "
            "report.",
            [],
        ),
    )
    choose(t, text="Motifs of hours need days of recording.")
    ready = prepared(t, ["specimen"])["specimen"]
    activity_step(t, ready, "Motifs are looked for in this.")
    step = t.step(
        "Shapes that return",
        "Motif search looks for pieces of one to twelve hours whose shape "
        "returns at least four times, and keeps those that beat shuffled "
        "copies of the activity.",
    )
    step.node("search", "motifs.motif_search")
    t.link("activity", "activity", "search", "activity")
    motif_steps(t, "search", ("activity", "activity"), ready)
    return t


def sequence_motifs() -> Template:
    t = Template(
        "sequence_motifs",
        card(
            "Motifs in trains of pulses",
            "Motifs",
            15,
            "Do the pulses come in rhythms that return?",
            "The patterns of intervals between pulses that return beyond "
            "chance, gathered into families, the hours they prefer and the "
            "order they follow, detectors for a device, what the catalogue has "
            "seen before and proposes, and a report.",
            [],
        ),
    )
    choose(t)
    ready = prepared(t, ["specimen"])["specimen"]
    step = t.step(
        "The pulses",
        "Short pulses finds the pulses: their times make the train whose "
        "rhythms are looked at. Steps or slow events can be linked instead.",
    )
    step.node("pulses", "events.short_pulses")
    t.link(ready, "recording", "pulses", "recording")
    step = t.step(
        "Rhythms that return",
        "Event sequence motifs looks for patterns of three to twelve intervals "
        "that return, at any tempo, and keeps those that beat shuffled trains. "
        "Intervals across a gap of the recording are left out.",
    )
    step.node("search", "motifs.event_sequence_motifs")
    t.link("pulses", "pulses", "search", "events")
    t.link(ready, "recording", "search", "signals")
    motif_steps(t, "search", None, ready)  # detectors of intervals read events
    return t


def long_campaign() -> Template:
    t = Template(
        "long_campaign",
        card(
            "Long campaigns",
            "Long campaigns",
            16,
            "Over weeks of recording, across sessions: does the organism "
            "change state, does its rhythm hold, do its dynamics change?",
            "The sessions joined into one recording per electrode, the "
            "coverage day by day and the gaps, the lasting changes and the "
            "environment's, the rhythm week by week, the dynamics period by "
            "period, and a report.",
            ["campaign", "environment"],
            sessions=["environment"],
        ),
    )
    t.card["repeat"] = ["load", "environment"]
    step = t.step(
        "Join the sessions",
        "One Load session and one Load environment for each session of the "
        "campaign, in time order (the gallery adds them). Join sessions makes "
        "one recording per electrode, by name; between sessions nothing is "
        "taken as continuous, and each sheet's settling becomes a window to "
        "leave out.",
    )
    step.node("load", "input.load_session", session="")
    step.node("environment", "input.load_environment", session="", column=1)
    step = t.step(
        "Choose the recording",
        "Select recordings keeps the joined channel of the role named. "
        "Exclude windows leaves out each session's settling and the windows "
        "marked in the sheets.",
    )
    step.node("join", "input.join_sessions")
    t.link("load", "recordings", "join", "recordings")
    t.link("environment", "environment", "join", "environments")
    step.node("pick_specimen", "input.select_recordings", role="living specimen")
    t.link("join", "recordings", "pick_specimen", "recordings")
    step.node("windows_specimen", "quality.exclude_windows", column=1)
    t.link("pick_specimen", "first", "windows_specimen", "recording")
    ready = "windows_specimen"
    step = t.step(
        "Coverage and gaps",
        "Block quality judges each half hour; Continuity shows the coverage "
        "day by day and every gap, between sessions too.",
    )
    step.node("blocks", "quality.block_quality")
    t.link(ready, "recording", "blocks", "recording")
    step.node("continuity", "quality.continuity")
    t.link(ready, "recording", "continuity", "recording")
    t.link("blocks", "blocks", "continuity", "blocks")
    activity_step(t, ready)
    step = t.step(
        "Changes for good",
        "Change points finds when the level of activity changes and stays "
        "changed, and whether the environment changed at the same moments.",
    )
    step.node("changes", "states.change_points")
    t.link("activity", "activity", "changes", "activity")
    t.link("join", "environment", "changes", "environment")
    step = t.step(
        "The rhythm week by week",
        "Phase over time follows the daily rhythm in windows of ten cycles: "
        "does its phase hold, drift or jump? Phase tracker follows its size "
        "and phase as it strengthens or fades.",
    )
    step.node("cycles", "rhythms.phase_over_time")
    step.node("tracker", "rhythms.phase_tracker")
    for key in ("cycles", "tracker"):
        t.link("activity", "activity", key, "activity")
    step = t.step(
        "Dynamics period by period",
        "Relaxation dynamics cuts the campaign into consecutive periods and "
        "compares how fast the activity returns to its level in each.",
    )
    step.node("relaxation", "states.relaxation_dynamics", compare="periods")
    t.link("activity", "activity", "relaxation", "activity")
    t.report(
        [
            "join",
            "windows_specimen",
            "blocks",
            "continuity",
            "activity",
            "changes",
            "cycles",
            "tracker",
            "relaxation",
        ],
        [],
    )
    return t


TEMPLATES = (
    first_look,
    cleaning,
    noise_and_instrument,
    pulses,
    slow_events,
    propagation,
    origin,
    environment,
    responses,
    rhythms,
    phase,
    states,
    states_in_time,
    signal_motifs,
    sequence_motifs,
    long_campaign,
)
"""Every template, in the order of the gallery."""


def build(registry: Registry | None = None) -> dict[str, Patch]:
    """Every template, laid out, by name."""
    registry = registry or Registry([LIBRARY])
    return {t.name: lay_out(t, registry) for t in (make() for make in TEMPLATES)}


def text(patch: Patch) -> str:
    """The file of a template, as it is written."""
    return json.dumps(patch.to_json(), indent=2, ensure_ascii=False) + "\n"


def path_of(name: str) -> Path:
    return FOLDER / f"{name}.json"


if __name__ == "__main__":
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, patch in build().items():
        path_of(name).write_text(text(patch), encoding="utf-8")
        print("wrote", path_of(name).name)
