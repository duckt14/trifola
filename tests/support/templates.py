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
            nodes.append(
                PatchNode(key, identifier, "1.0.0", params, (left, heights[column]))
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


def choose(t: Template, control: bool) -> None:
    """The first step of every template: the session, and its channels."""
    step = t.step(
        "Choose the recording",
        "Load session reads every channel of the session with its review "
        "sheet. Select recordings keeps the channel of the role named; change "
        "the role to look at another channel."
        + (
            CONTROL_TEXT[t.card["roles"]["control"]]
            + " If your control is another channel, choose its role."
            if control
            else ""
        ),
    )
    step.node("load", "input.load_session", session="")
    step.node("pick_specimen", "input.select_recordings", role="living specimen")
    t.link("load", "recordings", "pick_specimen", "recordings")
    if control:
        role = t.card["roles"]["control"]
        step.node("pick_control", "input.select_recordings", role=role)
        t.link("load", "recordings", "pick_control", "recordings")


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
) -> dict[str, Any]:
    roles = {"specimen": "living specimen"}
    slots: dict[str, list[list[str]]] = {
        "session": [["load", "session"]],
        "specimen": [["pick_specimen", "role"]],
    }
    if "control" in needs:
        roles["control"] = control
        slots["control"] = [["pick_control", "role"]]
    return {
        "title": title,
        "theme": theme,
        "order": order,
        "question": question,
        "gives": gives,
        "needs": ["session", *needs],
        "roles": roles,
        "slots": slots,
    }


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


TEMPLATES = (first_look, cleaning, noise_and_instrument, pulses)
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
