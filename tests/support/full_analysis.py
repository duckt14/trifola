# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How the test patch ``full_analysis`` is built.

The October analysis, rebuilt on library nodes: a session with a living
specimen, a shorted input and electrodes in an inert substrate, analysed as
``analisi_completa`` analysed the October recordings (integrity, noise,
spectra, spectrogram, events, pulses and their origin, the five figures, the
report). The JSON beside it (``patches/``) is what this module writes; a test checks
that the two never drift apart.

Regenerate it with::

    uv run python -m support.full_analysis   (from the tests folder)
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from trifola.cli.commands import LIBRARY
from trifola.engine.editing import arrange
from trifola.engine.patch import Link, Patch, PatchNode
from trifola.engine.registry import Registry

PATH = Path(__file__).parent / "patches" / "full_analysis.json"
"""Kept with the tests: it checks the library against the October analysis;
the templates in the library are what people start from."""

ROLES = {
    "specimen": "living specimen",
    "shorted": "shorted input",
    "substrate": "inert substrate",
}
"""Key prefix -> role of the recording."""

UNREPORTED = ("spectrum_shorted", "spectrum_substrate")
"""Sections left out of the report: the controls' spectra are drawn in the
spectra figure, and their slopes were not October key numbers."""


def build() -> Patch:
    """The patch, laid out."""
    nodes: list[PatchNode] = []
    links: list[Link] = []

    def node(key: str, identifier: str, **params: Any) -> str:
        nodes.append(PatchNode(key, f"trifola.{identifier}", "1.0.0", dict(params)))
        return key

    def link(source: str, pin: str, target: str, into: str) -> None:
        links.append(Link(source, pin, target, into))

    node("load", "input.load_session", session="")
    sections: list[tuple[str, str]] = []  # (node, pin) feeding the report
    for who, role in ROLES.items():
        node(f"pick_{who}", "input.select_recordings", role=role)
        link("load", "recordings", f"pick_{who}", "recordings")
        # the review sheet says how long each recording took to settle
        node(f"settle_{who}", "quality.discard_transient", from_sheet=True)
        link(f"pick_{who}", "first", f"settle_{who}", "recording")
        # integrity looks at every channel after its first hour, as October
        node(f"hour_{who}", "quality.discard_transient", from_sheet=False, hours=1.0)
        link(f"pick_{who}", "first", f"hour_{who}", "recording")
        node(f"integrity_{who}", "quality.integrity")
        link(f"hour_{who}", "recording", f"integrity_{who}", "recording")
        node(f"curve_{who}", "noise.allan_deviation")
        link(f"settle_{who}", "recording", f"curve_{who}", "recording")
        node(f"spectrum_{who}", "noise.spectral_density")
        link(f"settle_{who}", "recording", f"spectrum_{who}", "recording")
        link(f"curve_{who}", "curve", f"spectrum_{who}", "curve")
        node(f"spectrogram_{who}", "noise.spectrogram")
        link(f"settle_{who}", "recording", f"spectrogram_{who}", "recording")
        node(f"pulses_{who}", "events.short_pulses")
        link(f"settle_{who}", "recording", f"pulses_{who}", "recording")
        node(f"slow_{who}", "events.slow_events")
        link(f"settle_{who}", "recording", f"slow_{who}", "recording")
        node(f"polarity_{who}", "origin.polarity")
        link(f"pulses_{who}", "pulses", f"polarity_{who}", "events")
        node(f"drift_{who}", "origin.drift_association")
        link(f"settle_{who}", "recording", f"drift_{who}", "recording")
        link(f"pulses_{who}", "pulses", f"drift_{who}", "pulses")

    node("over_instrument", "noise.over_instrument")
    link("curve_specimen", "curve", "over_instrument", "specimen")
    link("curve_shorted", "curve", "over_instrument", "instrument")
    node("stationarity", "noise.hourly_stationarity")
    link("settle_specimen", "recording", "stationarity", "recording")
    node("contrast", "noise.spectrogram_contrast")
    link("spectrogram_specimen", "map", "contrast", "specimen")
    link("spectrogram_shorted", "map", "contrast", "control")
    node("scan", "events.scale_scan")
    link("settle_specimen", "recording", "scan", "recording")
    node("changes", "events.level_changes")
    link("settle_specimen", "recording", "changes", "recording")
    link("scan", "suggestion", "changes", "suggestion")
    for who in ("shorted", "substrate"):
        node(f"common_{who}", "statistics.common_amplitude")
        link("pulses_specimen", "pulses", f"common_{who}", "a")
        link(f"pulses_{who}", "pulses", f"common_{who}", "b")
    for who in ("substrate", "shorted"):
        node(f"coupling_{who}", "origin.control_coupling")
        link("settle_specimen", "recording", f"coupling_{who}", "specimen")
        link(f"settle_{who}", "recording", f"coupling_{who}", "control")
    node("polarities", "origin.polarity_comparison")
    link("pulses_specimen", "pulses", "polarities", "specimen")
    link("pulses_substrate", "pulses", "polarities", "control")
    node("durations", "origin.duration_comparison")
    link("pulses_specimen", "pulses", "durations", "specimen")
    link("pulses_substrate", "pulses", "durations", "control")

    # the five figures
    node("noise_figure", "figures.noise_figure")
    link("curve_specimen", "curve", "noise_figure", "specimen")
    link("curve_shorted", "curve", "noise_figure", "instrument")
    link("curve_substrate", "curve", "noise_figure", "substrate")
    link("pulses_specimen", "pulses", "noise_figure", "specimen_pulses")
    link("pulses_shorted", "pulses", "noise_figure", "instrument_pulses")
    node("spectra_figure", "figures.spectra_figure")
    link("spectrum_specimen", "spectrum", "spectra_figure", "specimen")
    link("spectrum_shorted", "spectrum", "spectra_figure", "instrument")
    link("spectrum_substrate", "spectrum", "spectra_figure", "substrate")
    link("stationarity", "hours", "spectra_figure", "hours")
    link("curve_specimen", "curve", "spectra_figure", "specimen_curve")
    link("curve_shorted", "curve", "spectra_figure", "instrument_curve")
    node("signal_strips", "figures.signal_strips")
    link("settle_specimen", "recording", "signal_strips", "specimen")
    link("settle_shorted", "recording", "signal_strips", "instrument")
    link("settle_substrate", "recording", "signal_strips", "substrate")
    node("spectrogram_figure", "figures.spectrogram_figure")
    link("settle_specimen", "recording", "spectrogram_figure", "recording")
    link("spectrogram_specimen", "map", "spectrogram_figure", "map")
    link("spectrogram_substrate", "map", "spectrogram_figure", "control_map")
    node("pulse_shapes", "figures.pulse_shapes")
    link("settle_specimen", "recording", "pulse_shapes", "specimen")
    link("pulses_specimen", "pulses", "pulse_shapes", "specimen_pulses")
    link("settle_substrate", "recording", "pulse_shapes", "control")
    link("pulses_substrate", "pulses", "pulse_shapes", "control_pulses")
    link("pulses_shorted", "pulses", "pulse_shapes", "instrument_pulses")

    # the report: sections in the order of the October key numbers, then
    # the rest; figures in the order of the October report
    node("report", "reports.report", title="Full analysis", language="en")
    order = [
        "over_instrument",
        "spectrum_specimen",
        "stationarity",
        "contrast",
        *(f"integrity_{w}" for w in ROLES),
        *(f"pulses_{w}" for w in ROLES),
        *(f"polarity_{w}" for w in ROLES),
        "polarities",
        "coupling_substrate",
        "coupling_shorted",
        "changes",
        "scan",
        *(f"settle_{w}" for w in ROLES),
        *(f"hour_{w}" for w in ROLES),
        *(f"curve_{w}" for w in ROLES),
        *(f"spectrogram_{w}" for w in ROLES),
        *(f"slow_{w}" for w in ROLES),
        "common_shorted",
        "common_substrate",
        "durations",
        *(f"drift_{w}" for w in ROLES),
    ]
    sections = [(key, "section") for key in order]
    for key, pin in sections:
        link(key, pin, "report", "sections")
    for figure in (
        "noise_figure",
        "spectra_figure",
        "signal_strips",
        "spectrogram_figure",
        "pulse_shapes",
    ):
        link(figure, "figure", "report", "figures")

    registry = Registry([LIBRARY])
    # each node at the version installed, as the editor would add it
    nodes = [
        replace(n, version=registry.resolve(n.node, n.version).declaration.version)
        for n in nodes
    ]
    patch = Patch("full_analysis", tuple(nodes), tuple(links))

    def height(entry: PatchNode) -> float:
        declaration = registry.resolve(entry.node, entry.version).declaration
        pins = max(len(declaration.inputs), len(declaration.outputs), 1)
        return 56.0 + 22.0 * pins

    return arrange(patch, height)


def text() -> str:
    """The patch as it is saved."""
    return json.dumps(build().to_json(), indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    """Write the test patch."""
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(text(), encoding="utf-8")
    print(f"wrote {Path(PATH).name}")


if __name__ == "__main__":
    main()
