# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 4b.4a: the five October figures, as library nodes.

A figure cannot be compared with the October image pixel for pixel (fonts,
library versions and the new data-driven labels change it), so what is
compared is what each panel is drawn from: the synthetics of the noise
figure, the envelope and the typical hour of the signal strips, the
spectrogram matrix and its reading, the pulse shapes, their common band and
the matched draw. All of it is bit for bit the October scripts'. Then the
figures are drawn on the October recordings: their sentences carry the
reference numbers, and the same data give the same bytes twice.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from mycelia.cli.commands import LIBRARY
from mycelia_sdk import Context, Figure, Recording
from mycelia_sdk.check import check_node
from mycelia_sdk.guardrails import GuardrailBlocked
from mycelia_sdk.loader import load_node
from support.regression import (
    ARCHIVE,
    discarded,
    october_recordings,
    october_scripts,
    script_arrays,
)
from support.run_node import run_node

FIGURES = (
    "noise_figure",
    "spectra_figure",
    "signal_strips",
    "spectrogram_figure",
    "pulse_shapes",
)
SKIP = {"carpoforo": 1.0, "cortocircuito": 0.0, "elettrodi": 1.0}

october_data = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)


def module(name: str) -> Any:
    return load_node(LIBRARY / "figures" / f"{name}.py")


def style() -> Any:
    import importlib
    import sys

    sys.path.insert(0, str(LIBRARY / "figures"))
    try:
        return importlib.import_module("_style")
    finally:
        sys.path.remove(str(LIBRARY / "figures"))


# ------------------------------------------------------------ the nodes --


@pytest.mark.parametrize("name", FIGURES)
def test_every_figure_node_passes_its_check(name: str) -> None:
    report = check_node(LIBRARY / "figures" / f"{name}.py")
    assert report.errors == [], report.errors
    assert report.example == "ran"


@pytest.mark.parametrize("name", FIGURES)
def test_the_same_data_give_the_same_bytes(name: str, tmp_path: Path) -> None:
    node = module(name)
    inputs, params = node.example(Context(tmp_path, 0))
    files = []
    for run in ("one", "two"):
        folder = tmp_path / run
        folder.mkdir()
        outputs, ctx = run_node(f"figures/{name}.py", inputs, params, workdir=folder)
        figure: Figure = outputs["figure"]
        assert figure.path.suffix == ".png" and figure.path.parent == folder
        # the SVG for the web, the chart for the live view (Stage 5a)
        assert [p.suffix for p in figure.alternates] == [".svg", ".npz"]
        assert figure.dpi == params["dpi"] and figure.width_in and figure.height_in
        files.append(tuple(p.read_bytes() for p in (figure.path, *figure.alternates)))
        assert ctx.warnings == []
    assert files[0] == files[1]
    assert b"Matplotlib" not in files[0][1] and b"<dc:date>" not in files[0][1]


def test_the_envelope_keeps_every_extreme() -> None:
    s = style()
    rng = np.random.default_rng(0)
    values = rng.normal(0, 1, 200_000)
    values[123_457] = 40.0  # a one-sample pulse
    values[7] = -40.0
    t = np.arange(len(values)) / 5.0
    tb, low, high = s.envelope(t, values)
    assert len(tb) == s.COLUMNS
    assert high.max() == 40.0 and low.min() == -40.0
    # one point in 120 would have lost the pulse
    assert values[::120].max() < 40.0
    _, short_low, short_high = s.envelope(t[:100], values[:100])
    assert short_low is short_high and len(short_low) == 100


def test_a_trace_that_lost_an_extreme_is_stopped(tmp_path: Path) -> None:
    s = style()
    values = np.zeros(10_000)
    values[5_000] = 9.0
    ctx = Context(tmp_path, 0)
    s.check_envelope(ctx, "fine", values, values, values)
    thinned = values[::120]
    with pytest.raises(GuardrailBlocked, match=r"decimation\.envelope"):
        s.check_envelope(ctx, "thinned", values, thinned, thinned)


def test_a_panel_without_data_says_so(tmp_path: Path) -> None:
    node = module("spectra_figure")
    inputs, params = node.example(Context(tmp_path, 0))
    outputs, ctx = run_node(
        "figures/spectra_figure.py",
        {"specimen": inputs["specimen"]},
        params,
        workdir=tmp_path,
    )
    assert outputs["figure"].path.is_file() and ctx.warnings == []
    shapes = module("pulse_shapes")
    inputs, params = shapes.example(Context(tmp_path, 0))
    with pytest.raises(ValueError, match="or neither"):
        run_node(
            "figures/pulse_shapes.py",
            {**inputs, "control_pulses": None},
            params,
            workdir=tmp_path,
        )


def test_reference_lists_are_read_from_text() -> None:
    node = module("noise_figure")
    assert node.pairs("A = 1\nB=2; C = ADS1262, 32-bit\nno equals") == [
        ("A", "1"),
        ("B", "2"),
        ("C", "ADS1262, 32-bit"),
    ]


# ------------------------------------------- against the October scripts --


@pytest.fixture(scope="module")
def scripts():  # type: ignore[no-untyped-def]
    pytest.importorskip("matplotlib")
    with october_scripts(
        "figura_rumore",
        "figura_segnale",
        "figura_spettrogramma",
        "figura_impulsi",
        "anomalie",
    ) as found:
        yield found


@pytest.fixture(scope="module")
def october(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    raw = october_recordings(tmp_path_factory.mktemp("october"))
    recordings = {k: discarded(v, SKIP[k]) if SKIP[k] else v for k, v in raw.items()}
    data: dict[str, Any] = {"raw": raw, "recordings": recordings}
    for key, recording in recordings.items():
        curve, _ = run_node("noise/noise_curve.py", {"recording": recording})
        pulses, _ = run_node("events/short_pulses.py", {"recording": recording})
        spectrum, _ = run_node(
            "noise/spectral_density.py",
            {"recording": recording, "curve": curve["curve"]},
        )
        data[key] = {
            "curve": curve["curve"],
            "pulses": pulses["pulses"],
            "spectrum": spectrum["spectrum"],
        }
    for key in ("carpoforo", "elettrodi"):
        found, _ = run_node("noise/spectrogram.py", {"recording": recordings[key]})
        data[key]["map"] = found["map"]
    hours, _ = run_node(
        "noise/hourly_stationarity.py",
        {"recording": recordings["carpoforo"]},
        {"check_power": False},
    )
    data["hours"] = hours["hours"]
    return data


@october_data
def test_what_the_panels_are_drawn_from_is_the_scripts(
    scripts: Any, october: dict[str, Any]
) -> None:
    rumore, segnale = scripts["figura_rumore"], scripts["figura_segnale"]
    spettrogramma, impulsi = scripts["figura_spettrogramma"], scripts["figura_impulsi"]
    noise, signal = module("noise_figure"), module("signal_strips")
    s = style()

    # panel B of the noise figure: the same three synthetics, the same curves
    theirs = rumore.sintetici()
    ours = noise.synthetics()
    assert list(theirs) == list(ours)
    for name in ours:
        assert np.array_equal(theirs[name][0], ours[name][0])
        assert np.array_equal(theirs[name][1], ours[name][1])
        curve = rumore.curva_di_allan(*theirs[name])
        assert curve == noise.noise_curve(*ours[name])
        assert -rumore.pendenza(curve) == pytest.approx(
            noise.loglog_slope(curve), rel=0, abs=0
        )

    # signal strips: envelope, typical hour, round figures
    t, v = script_arrays(october["raw"]["carpoforo"], 1.0)
    for a, b in zip(segnale.inviluppo(t, v), s.envelope(t, v), strict=True):
        assert np.array_equal(a, b)
    assert segnale.ora_tipica(t, v, 3600.0) == signal.typical_start(t, v, 3600.0)
    for x in (0.004, 0.27, 3.9, 12.0, 487.3):
        assert segnale.cifra_tonda(x) == s.round_figure(x)

    # spectrogram figure: the matrix comes back exactly from its table
    figure = module("spectrogram_figure")
    f, times, density = figure.matrix(october["carpoforo"]["map"])
    tf, tt, ts, _ = spettrogramma.spettrogramma(t, v, 600.0)
    assert np.array_equal(f, tf) and np.array_equal(times, tt)
    assert np.array_equal(density, ts)
    te, ve = script_arrays(october["raw"]["elettrodi"], 1.0)
    fe, _, de, _ = spettrogramma.spettrogramma(te, ve, 600.0)
    theirs_c = spettrogramma.confronto_riga_per_riga(
        tf,
        spettrogramma.normalizza_per_riga(ts),
        fe,
        spettrogramma.normalizza_per_riga(de),
    )
    fo, _, do = figure.matrix(october["elettrodi"]["map"])
    ours_c = figure.compare_rows(
        f, figure.normalise_rows(density), fo, figure.normalise_rows(do)
    )
    assert (theirs_c["massimo"], theirs_c["mediana"]) == (
        ours_c["maximum"],
        ours_c["median"],
    )
    kinds = {"nulla": "nothing", "generale": "general", "scala": "scale"}
    assert kinds[spettrogramma.leggi_confronto(theirs_c)[0]] == figure.read_comparison(
        ours_c
    )

    # pulse shapes: the same cuts, band and draw
    shapes = module("pulse_shapes")
    found = {}
    for key, hours in (("carpoforo", 1.0), ("elettrodi", 1.0)):
        tk, vk = script_arrays(october["raw"][key], hours)
        pulses, _, _ = scripts["anomalie"].trova_impulsi(tk, vk, locale=True)
        found[key] = (tk, vk, [d for d in pulses if d["durata_s"] <= 2.0])
    band = impulsi.banda_comune(found["carpoforo"][2], found["elettrodi"][2])
    assert band == shapes.common_band(
        october["carpoforo"]["pulses"].column("amplitude_uv"),
        october["elettrodi"]["pulses"].column("amplitude_uv"),
    )
    cuts = {}
    for key in ("carpoforo", "elettrodi"):
        offset, theirs_f = impulsi.estrai_forme(*found[key], band)
        ours_offset, ours_f = shapes.shapes(
            october["recordings"][key], october[key]["pulses"], 8.0, band
        )
        assert np.array_equal(offset, ours_offset) and np.array_equal(theirs_f, ours_f)
        cuts[key] = ours_f
    a, b, n = impulsi.pareggia(cuts["carpoforo"], cuts["elettrodi"])
    ma, mb = shapes.matched(cuts["carpoforo"], cuts["elettrodi"], impulsi.SEME)
    assert np.array_equal(a, ma) and np.array_equal(b, mb) and len(ma) == n == 14


@october_data
def test_the_figures_on_the_october_recordings(
    october: dict[str, Any], tmp_path: Path
) -> None:
    carpoforo, cortocircuito, elettrodi = (
        october[k] for k in ("carpoforo", "cortocircuito", "elettrodi")
    )
    recordings = october["recordings"]
    runs = {
        "noise_figure": {
            "specimen": carpoforo["curve"],
            "instrument": cortocircuito["curve"],
            "substrate": elettrodi["curve"],
            "specimen_pulses": carpoforo["pulses"],
            "instrument_pulses": cortocircuito["pulses"],
        },
        "spectra_figure": {
            "specimen": carpoforo["spectrum"],
            "instrument": cortocircuito["spectrum"],
            "substrate": elettrodi["spectrum"],
            "hours": october["hours"],
            "specimen_curve": carpoforo["curve"],
            "instrument_curve": cortocircuito["curve"],
        },
        "signal_strips": {
            "specimen": recordings["carpoforo"],
            "instrument": recordings["cortocircuito"],
            "substrate": recordings["elettrodi"],
        },
        "spectrogram_figure": {
            "recording": recordings["carpoforo"],
            "map": carpoforo["map"],
            "control_map": elettrodi["map"],
        },
        "pulse_shapes": {
            "specimen": recordings["carpoforo"],
            "specimen_pulses": carpoforo["pulses"],
            "control": recordings["elettrodi"],
            "control_pulses": elettrodi["pulses"],
            "instrument_pulses": cortocircuito["pulses"],
        },
    }
    for name, inputs in runs.items():
        folder = tmp_path / name
        folder.mkdir()
        outputs, ctx = run_node(
            f"figures/{name}.py", inputs, {"dpi": 72}, workdir=folder
        )
        assert outputs["figure"].path.stat().st_size > 20_000, name
        assert ctx.warnings == [], (name, ctx.warnings)

    # their sentences carry the numbers of the 29 October report
    noise = module("noise_figure")
    own, shorted = (
        noise.curve_of(carpoforo["curve"]),
        noise.curve_of(cortocircuito["curve"]),
    )
    sentence = noise.subtitle("Carpoforo", own, shorted)
    assert (
        "$W^{-0.49}$" in sentence and "(+0.21)" in sentence and "911\u00d7" in sentence
    )
    assert noise.reading(noise.long_slope(own)) == "rising: averaging makes it worse"
    rows = noise.amplitudes(
        carpoforo["curve"],
        cortocircuito["curve"],
        carpoforo["pulses"],
        cortocircuito["pulses"],
        [],
    )
    assert [round(v, 2) for _, v, _ in rows] == [0.64, 4.75, 11.08, 100.36]
    spectra = module("spectra_figure")
    assert "$f^{-0.51}$" in spectra.subtitle(
        "C", spectra.slope_of(carpoforo["spectrum"]), october["hours"]
    )
    assert "holds steady" in spectra.subtitle("C", -0.51, october["hours"])


def test_a_figure_through_the_engine(tmp_path: Path) -> None:
    from mycelia.cli.commands import registry_for
    from mycelia.core.project import Project
    from mycelia.engine.patch import Link, Patch, PatchNode
    from mycelia.engine.runner import Engine
    from mycelia_sdk.values import decode

    fixture = (
        Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
    )
    session = tmp_path / "sessions" / fixture.name
    shutil.copytree(fixture, session)
    project = Project.create(tmp_path / "project", "Figures")
    project.import_session(session, when=datetime(2026, 11, 23, 12, tzinfo=UTC))
    nodes = (
        PatchNode(
            "load", "mycelia.input.load_session", "1.0.0", {"session": fixture.name}
        ),
        PatchNode("pick", "mycelia.input.select_recordings", "1.0.0"),
        PatchNode(
            "strips",
            "mycelia.figures.signal_strips",
            "1.0.0",
            {"dpi": 60, "zoom_hours": 0.05},
        ),
    )
    links = (
        Link("load", "recordings", "pick", "recordings"),
        Link("pick", "first", "strips", "specimen"),
    )
    engine = Engine(project.folder, registry_for(project.folder), workers=1)
    result = engine.run(engine.plan(Patch("figures", nodes, links)))
    assert result.ok, {k: o.error for k, o in result.outcomes.items() if o.error}
    folder = result.outcomes["strips"].folder
    assert folder is not None
    stored = json.loads((folder / "outputs.json").read_text("utf-8"))
    figure = decode(stored["figure"], folder)
    assert isinstance(figure, Figure) and figure.path.read_bytes()[:4] == b"\x89PNG"
    assert figure.alternates[0].read_text("utf-8").lstrip().startswith("<?xml")


def test_figures_label_what_they_show() -> None:
    """The analysis tables say which recording they come from."""
    from mycelia_sdk.series import recording_from_arrays

    rng = np.random.default_rng(3)
    t = np.arange(int(3 * 3600 * 5.0)) / 5.0
    recording: Recording = recording_from_arrays(
        t, rng.normal(0, 1, len(t)), label="Monstera", organism="plant", session="s1"
    )
    found, _ = run_node("noise/spectrogram.py", {"recording": recording})
    assert found["map"].label == "Monstera" and found["map"].meta["window_s"] == 600.0
    assert found["map"].meta["session"] == "s1"
    curve, _ = run_node("noise/noise_curve.py", {"recording": recording})
    assert curve["curve"].meta["organism"] == "plant"
    assert style().provenance(curve["curve"].meta, found["map"].meta) == "plant · s1"


def test_panel_d_says_what_the_recording_knows_of_its_instrument() -> None:
    noise = module("noise_figure")
    assert noise.instrument_pairs(None) == [] and noise.instrument_pairs({}) == []
    lines = noise.instrument_pairs(
        {
            "program": "USNEA 1.5",
            "gain": 16,
            "rate_sps": 20.0,
            "filter": "SINC4",
            "chopper": False,
            "configurations": [{}, {}],
        }
    )
    assert lines == [
        ("Recorded with", "USNEA 1.5"),
        ("Gain", "16\u00d7"),
        ("Rate", "20 sps"),
        ("Filter", "SINC4"),
        ("Chopper", "off"),
        ("Configuration changes", "1"),
    ]
    assert noise.instrument_pairs({"gain": "high"}) == [("Gain", "high")]
