"""Stage 4b.2: the quality and noise nodes give the October numbers exactly.

The October recordings are read by the test-only reader, the transient is
discarded by the library node, and every number the October summaries
recorded is rebuilt from the nodes' outputs, rounded as the scripts rounded
it, and compared with the reference to within 1e-12 (relative).
"""

from __future__ import annotations

import json
import math
import tarfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from mycelia_sdk import Recording
from support.october import read_october
from support.run_node import run_node

HERE = Path(__file__).parent / "regression" / "october"
ARCHIVE = HERE / "recordings.tar.xz"
REFERENCE = HERE / "reference" / "riepiloghi"
NAMES = {"carpoforo": 0, "cortocircuito": 1, "elettrodi": 2}

pytestmark = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)


def reference(name: str) -> dict[str, Any]:
    found = json.loads((REFERENCE / f"{name}.json").read_text("utf-8"))
    found.pop("generato", None)
    found.pop("script", None)
    return dict(found)


def same(a: Any, b: Any, where: str = "") -> None:
    """Equal to 1e-12 relative, recursively, keys and all."""
    if isinstance(a, dict):
        assert isinstance(b, dict) and set(a) == set(b), (where, sorted(a), sorted(b))
        for key in a:
            same(a[key], b[key], f"{where}.{key}")
    elif isinstance(a, float) or isinstance(b, float):
        assert a is not None and b is not None, where
        assert math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=0.0), (
            where,
            a,
            b,
        )
    else:
        assert a == b, (where, a, b)


@pytest.fixture(scope="module")
def october(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Recording]:
    root = tmp_path_factory.mktemp("october")
    with tarfile.open(ARCHIVE) as archive:
        archive.extractall(root, filter="data")
    recordings = read_october(root).recordings
    return {name: recordings[i] for name, i in NAMES.items()}


def discarded(recording: Recording, hours: float = 1.0) -> Recording:
    outputs, _ = run_node(
        "quality/discard_transient.py",
        {"recording": recording},
        {"from_sheet": False, "hours": hours, "minimum_samples": 3000},
    )
    kept: Recording = outputs["recording"]
    return kept


def first_row(table: Any) -> dict[str, Any]:
    return dict(table.data.to_pylist()[0])


@pytest.mark.parametrize("name", list(NAMES))
def test_integrity(october: dict[str, Recording], name: str) -> None:
    outputs, _ = run_node(
        "quality/integrity.py",
        {"recording": discarded(october[name])},
        {"check_power": False},
    )
    row = first_row(outputs["summary"])
    ref = reference(f"integrita_{name}")
    built = {
        "campioni": row["samples"],
        "ore": round(row["hours"], 2),
        "buchi": row["gaps"],
        "eventi": row["events"],
        "soglia_uV": round(row["threshold_uv"], 2),
        "durata_mediana_s": row["median_duration_s"],
        "p_vicinanza_ai_buchi": row["p_near_gaps"],
    }
    for key in ("radice", "file"):
        ref.pop(key)
    same(built, ref, name)
    assert outputs["near_gaps"].outcome == "not applicable"  # no gaps in October
    assert outputs["events"].threshold_uv == row["threshold_uv"]


def curve_of(recording: Recording) -> Any:
    outputs, _ = run_node("noise/noise_curve.py", {"recording": recording})
    return outputs["curve"]


def as_dict(curve: Any) -> dict[float, float]:
    return dict(zip(curve.column("tau_s"), curve.column("adev"), strict=True))


def test_noise(october: dict[str, Recording]) -> None:
    carpoforo = curve_of(discarded(october["carpoforo"]))
    corto = curve_of(october["cortocircuito"])  # no electrode: nothing discarded
    elettrodi = curve_of(discarded(october["elettrodi"]))
    outputs, ctx = run_node(
        "noise/over_instrument.py", {"specimen": carpoforo, "instrument": corto}
    )
    ratios = {r["tau_s"]: r for r in outputs["ratios"].data.to_pylist()}
    assert ctx.warnings == []  # a shorted input may keep its first hour
    a, b = as_dict(carpoforo), as_dict(corto)
    common = sorted(set(a) & set(b))
    built = {
        "ore": {
            "carpoforo": round(carpoforo.meta["hours"], 2),
            "corto": round(corto.meta["hours"], 2),
            "elettrodi": round(elettrodi.meta["hours"], 2),
        },
        "pendenza_allan_carpoforo": round(carpoforo.meta["slope"], 3),
        "pendenza_allan_corto": round(corto.meta["slope"], 3),
        "corto_uV": {str(int(f)): round(b[f], 6) for f in common},
        "carpoforo_uV": {str(int(f)): round(a[f], 6) for f in common},
        "rapporti": {str(int(f)): round(ratios[f]["ratio"], 1) for f in common},
        "scala_corta_s": int(min(common)),
        "scala_lunga_s": int(max(common)),
    }
    same(built, reference("rumore"))


def test_spectra_and_stationarity(october: dict[str, Recording]) -> None:
    carpoforo = discarded(october["carpoforo"])
    curve = curve_of(carpoforo)
    spectral, _ = run_node(
        "noise/spectral_density.py", {"recording": carpoforo, "curve": curve}
    )
    stationarity, _ = run_node(
        "noise/hourly_stationarity.py", {"recording": carpoforo}, {"check_power": False}
    )
    slopes = first_row(spectral["summary"])
    summary = first_row(stationarity["summary"])
    built = {
        "pendenza_spettrale_carpoforo": round(slopes["spectral_slope"], 3),
        "pendenza_allan_carpoforo": round(slopes["allan_slope"], 3),
        "pendenza_spettrale_attesa": round(slopes["expected_spectral_slope"], 3),
        "ore_analizzate": summary["hours_analysed"],
        "pendenza_media_fra_ore": round(summary["mean_slope"], 3),
        "dispersione_fra_ore": round(summary["scatter"], 3),
        "dispersione_attesa_dalla_stima": round(summary["expected_scatter"], 3),
        "stazionaria": summary["stationary"],
    }
    same(built, reference("spettri"))
    # without its power check, "stationary" is inconclusive, and says so
    assert stationarity["stationary"].outcome == "inconclusive"


def test_spectrogram(october: dict[str, Recording]) -> None:
    carpoforo, _ = run_node(
        "noise/spectrogram.py", {"recording": discarded(october["carpoforo"])}
    )
    corto, _ = run_node("noise/spectrogram.py", {"recording": october["cortocircuito"]})
    contrast, _ = run_node(
        "noise/spectrogram_contrast.py",
        {"specimen": carpoforo["map"], "control": corto["map"]},
        {"check_power": False},
    )
    reading = contrast["reading"]
    median = float(reading.caveats[0].split()[-1])
    frequency = float(reading.caveats[1].split()[2])
    readings = {
        "general modulation of activity": "MODULAZIONE GENERALE DELL'ATTIVITA'",
        "bouts at one time scale": "RAFFICHE A UNA SCALA PRECISA",
        "inconclusive": "NIENTE CHE IL RUMORE NON SPIEGHI",
    }
    built = {
        "finestra_s": 600.0,
        "confronti": {
            "Shorted input": {
                "mediana": round(median, 2),
                "massimo": round(float(reading.statistic), 2),
                "frequenza_Hz": round(frequency, 5),
                "lettura": readings[reading.outcome],
            }
        },
        "bande": {
            row["band"]: {
                "minimo_uV": round(row["minimum_uv"], 3),
                "massimo_uV": round(row["maximum_uv"], 3),
                "rapporto": round(row["ratio"], 1),
            }
            for row in carpoforo["summary"].data.to_pylist()
        },
    }
    same(built, reference("spettrogramma"))
    rows = contrast["rows"].data.to_pandas()
    assert np.isclose(rows["ratio"].max(), reading.statistic, rtol=1e-12)


# ------------------------------------------- against the scripts themselves --


@pytest.fixture(scope="module")
def scripts():  # type: ignore[no-untyped-def]
    """The October scripts, verbatim, imported for an exact comparison."""
    import importlib
    import sys

    pytest.importorskip("matplotlib")
    folder = (
        Path(__file__).parents[1] / "src/mycelia/library/october/_scripts/diagnostics"
    )
    sys.path.insert(0, str(folder))
    try:
        yield {
            name: importlib.import_module(name)
            for name in (
                "figura_rumore",
                "figura_spettri",
                "figura_spettrogramma",
                "integrita_registrazione",
            )
        }
    finally:
        sys.path.remove(str(folder))


def script_arrays(recording: Recording, hours: float) -> tuple[np.ndarray, np.ndarray]:
    t, v = recording.arrays()
    time = t - t[0]
    if hours > 0:
        inside = time >= hours * 3600
        time, v = time[inside] - time[inside][0], v[inside]
    return time, v


def test_every_value_is_bit_for_bit_the_scripts(
    october: dict[str, Recording], scripts: Any
) -> None:
    rumore, spettri, spettrogramma = (
        scripts["figura_rumore"],
        scripts["figura_spettri"],
        scripts["figura_spettrogramma"],
    )
    for name, hours in (("carpoforo", 1.0), ("cortocircuito", 0.0), ("elettrodi", 1.0)):
        recording = discarded(october[name], hours) if hours else october[name]
        time, values = script_arrays(october[name], hours)
        node_t, node_v = recording.arrays()
        assert np.array_equal(node_t - node_t[0], time) and np.array_equal(
            node_v, values
        )
        assert as_dict(curve_of(recording)) == rumore.curva_di_allan(time, values), name
        spectral, _ = run_node("noise/spectral_density.py", {"recording": recording})
        f, asd = spettri.spettro(time, values)
        assert np.array_equal(spectral["spectrum"].column("asd"), asd), name
        assert np.array_equal(spectral["spectrum"].column("frequency_hz"), f), name
        maps, _ = run_node("noise/spectrogram.py", {"recording": recording})
        from mycelia.library.noise.spectrogram import matrix

        fm, tm, sm = matrix(maps["map"])
        fs, ts, ss, _ = spettrogramma.spettrogramma(time, values)
        assert (
            np.array_equal(fm, fs) and np.array_equal(tm, ts) and np.array_equal(sm, ss)
        )
