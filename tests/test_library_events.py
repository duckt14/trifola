# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 4b.3: the event, statistics and origin nodes give the October numbers.

Every number of the October summaries of ``eventi_rapidi`` (scan and
search), ``anomalie`` (local and common threshold) and ``impulsi_origine`` is
rebuilt from the library nodes' outputs, rounded as the scripts rounded it,
and compared with the reference to within 1e-12 (relative). Then the methods
are compared with the scripts' own functions, imported verbatim: pulses,
slow events, scan rows, event measures, counts at a common amplitude, rate
tests, polarity, durations, drift and coupling are bit for bit the same.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from mycelia_sdk import Context, Events, Recording, Verdict
from mycelia_sdk.guardrails import GuardrailBlocked
from support.regression import (
    ARCHIVE,
    discarded,
    october_recordings,
    october_scripts,
    reference,
    same,
    script_arrays,
)
from support.run_node import run_node

october_data = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)

SKIP = {"carpoforo": 1.0, "cortocircuito": 0.0, "elettrodi": 1.0}
"""Hours October discarded: none from the shorted input, which has no electrode."""

LABELS = {
    "carpoforo": "Carpoforo",
    "cortocircuito": "Cortocircuito",
    "elettrodi": "Elettrodi",
}


@pytest.fixture(scope="module")
def october(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Recording]:
    found = october_recordings(tmp_path_factory.mktemp("october"))
    return {
        name: discarded(recording, SKIP[name]) if SKIP[name] else recording
        for name, recording in found.items()
    }


@pytest.fixture(scope="module")
def pulses(october: dict[str, Recording]) -> dict[str, dict[str, Any]]:
    """Short pulses (local threshold) and slow events of the three recordings."""
    found = {}
    for name, recording in october.items():
        short, _ = run_node("events/short_pulses.py", {"recording": recording})
        slow, _ = run_node("events/slow_events.py", {"recording": recording})
        found[name] = {**short, "slow": slow["events"], "slow_summary": slow["summary"]}
    return found


def row(table: Any) -> dict[str, Any]:
    return dict(table.data.to_pylist()[0])


# ------------------------------------------------------------ the scan --


@october_data
def test_scale_scan_and_search(october: dict[str, Recording]) -> None:
    carpoforo = october["carpoforo"]
    scan, _ = run_node("events/scale_scan.py", {"recording": carpoforo})
    suggestion = row(scan["suggestion"])
    built = {
        "modo": "scansione",
        "ore": round(suggestion["hours"], 2),
        "scansione": [
            {
                "finestra_s": r["window_s"],
                "sigma_uV": round(r["sigma_uv"], 3),
                "soglia_uV": round(r["threshold_uv"], 2),
                "eventi": r["events"],
                "eventi_ora": round(r["events_per_hour"], 1),
            }
            for r in scan["scan"].data.to_pylist()
        ],
        "finestra_consigliata_s": suggestion["window_s"],
        "suggerimento_debole": suggestion["weak"],
    }
    expected = reference("scansione")
    expected.pop("radice")
    same(built, expected)

    search, _ = run_node(
        "events/level_changes.py",
        {"recording": carpoforo, "suggestion": scan["suggestion"]},
    )
    summary = row(search["summary"])
    reasons = {
        "too few events to conclude": "troppo pochi eventi per concludere",
        "too few measurable events": "troppo pochi eventi misurabili",
        "no stable baseline to measure against": (
            "nessuna linea di base stabile contro cui misurare"
        ),
    }
    built = {
        "modo": "ricerca",
        "finestra_s": summary["window_s"],
        "soglia_uV": round(summary["threshold_uv"], 2),
        "eventi": summary["events"],
        "misurabili": summary["measurable"],
        "classificabili": summary["classifiable"],
        "concluso": summary["concluded"],
        "motivo": reasons[summary["reason"]],
    }
    expected = reference("eventi")
    expected.pop("radice")
    same(built, expected)
    assert search["verdict"].outcome == "inconclusive"
    assert search["events"].data.num_rows == 6


# ---------------------------------------------------------- the counts --


@october_data
@pytest.mark.parametrize("name", ["anomalie", "anomalie_scala_comune"])
def test_pulse_counts(pulses: dict[str, dict[str, Any]], name: str) -> None:
    def summary(found: dict[str, Any]) -> dict[str, Any]:
        short = row(found["summary"])
        slow = row(found["slow_summary"])
        return {
            "ore": round(short["hours"], 2),
            "impulsi_brevi": short["events"],
            "eventi_lenti": slow["events"],
            "soglia_brevi_uV": round(short["threshold_uv"], 3),
            "soglia_lenti_uV": round(slow["threshold_uv"], 3),
            "ampiezza_min_uV": round(short["amplitude_min_uv"], 2),
            "ampiezza_mediana_uV": round(short["amplitude_median_uv"], 2),
            "ampiezza_max_uV": round(short["amplitude_max_uv"], 2),
        }

    suggested = round(pulses["carpoforo"]["pulses"].threshold_uv, 2)
    built = {
        "soglia_locale": pulses["carpoforo"]["pulses"].meta["local_threshold"],
        "soglia_sigma": 8.0,
        # October imposed the common threshold only to clean the copies
        "soglia_uv_imposta": suggested if name.endswith("comune") else None,
        "registrazioni": {LABELS[key]: summary(found) for key, found in pulses.items()},
        "soglia_comune_suggerita_uV": suggested,
    }
    same(built, reference(name))


@october_data
def test_counts_at_a_common_amplitude(pulses: dict[str, dict[str, Any]]) -> None:
    specimen = pulses["carpoforo"]["pulses"]
    for control in ("cortocircuito", "elettrodi"):
        outputs, ctx = run_node(
            "statistics/common_amplitude.py",
            {"a": specimen, "b": pulses[control]["pulses"]},
            {"check_power": False},
        )
        assert outputs["counts"].data.num_rows >= 1
        # the same hour discarded on both, or a shorted input: nothing to say
        assert "guardrail.transient.same" not in [code for code, _ in ctx.warnings]
        verdict: Verdict = outputs["verdict"]
        if control == "cortocircuito":
            # above a common amplitude the instrument has nothing: an excess,
            # and the two populations do not even overlap
            assert verdict.outcome == "excess"
            assert any("do not overlap" in c for c in verdict.caveats)
        else:
            assert verdict.outcome in ("no excess", "inconclusive")
    # comparing the raw counts at different thresholds is refused
    with pytest.raises(GuardrailBlocked, match=r"threshold\.common"):
        run_node(
            "statistics/rate_comparison.py",
            {"a": specimen, "b": pulses["cortocircuito"]["pulses"]},
            {"check_power": False},
        )


# ---------------------------------------------------------- the origin --


@october_data
def test_pulse_origin(october: dict[str, Recording], pulses: dict[str, Any]) -> None:
    ore, impulsi, durata, accoppiati, polarita, deriva = {}, {}, {}, {}, {}, {}
    for key in ("carpoforo", "elettrodi", "cortocircuito"):
        name = LABELS[key]
        t = october[key].column("t")
        ore[name] = round(float((t[-1] - t[0]) / 3600), 2)
        found = pulses[key]
        impulsi[name] = found["pulses"].data.num_rows
        durata[name] = round(row(found["summary"])["duration_median_s"], 2)
        test, _ = run_node(
            "origin/polarity.py", {"events": found["pulses"]}, {"check_power": False}
        )
        share = row(test["test"])
        polarita[name] = {"quota_positivi": round(share["share"], 3), "p": share["p"]}
        drift, _ = run_node(
            "origin/drift_association.py",
            {"recording": october[key], "pulses": found["pulses"]},
            {"check_power": False},
        )
        p = row(drift["test"])["p"]
        deriva[name] = None if p is None else {"p": p}
        if key != "carpoforo":
            coupled, ctx = run_node(
                "origin/control_coupling.py",
                {"specimen": october["carpoforo"], "control": october[key]},
            )
            accoppiati[name] = coupled["verdict"].outcome == "coupled"
            assert [code for code, _ in ctx.warnings] == ["guardrail.control.coupling"]
    compared, _ = run_node(
        "origin/polarity_comparison.py",
        {
            "specimen": pulses["carpoforo"]["pulses"],
            "control": pulses["elettrodi"]["pulses"],
        },
        {"check_power": False},
    )
    tests = {r["pulses"]: r for r in compared["tests"].data.to_pylist()}
    built = {
        "ore": ore,
        "impulsi": impulsi,
        "durata_mediana_s": durata,
        "controlli_accoppiati": accoppiati,
        "polarita": polarita,
        "carpoforo_contro_elettrodi": {
            "p_polarita_tutti": tests["all"]["p"],
            "p_polarita_in_banda": tests["common band"]["p"],
        },
        "deriva": deriva,
    }
    same(built, reference("origine"))
    assert compared["verdict"].outcome == "different"
    assert any(
        "not show that they are biological" in c for c in compared["verdict"].caveats
    )
    # with pulses found at a local threshold, a negative drift test says nothing
    drift, ctx = run_node(
        "origin/drift_association.py",
        {"recording": october["carpoforo"], "pulses": pulses["carpoforo"]["pulses"]},
        {"draws": 200, "check_power": False},
    )
    assert drift["verdict"].outcome == "inconclusive"
    assert ("guardrail.power.checked") in [code for code, _ in ctx.warnings]


# ------------------------------------------- against the scripts themselves --


@pytest.fixture(scope="module")
def scripts():  # type: ignore[no-untyped-def]
    """The October scripts, verbatim, imported for an exact comparison."""
    pytest.importorskip("matplotlib")
    with october_scripts("eventi_rapidi", "anomalie", "impulsi_origine") as found:
        yield found


def dicts(found: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """October's pulse dictionaries and the kit's, as comparable tuples."""
    out = []
    for d in found:
        if "indice" in d:
            out.append(
                (d["indice"], d["ora"], d["ampiezza"], d["durata_s"], d["sigma"])
            )
        else:
            out.append(
                (d["index"], d["hour"], d["amplitude"], d["duration_s"], d["sigmas"])
            )
    return out


@october_data
def test_every_value_is_bit_for_bit_the_scripts(
    october: dict[str, Recording],
    scripts: Any,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    from mycelia_sdk import events as ev

    rapidi, anomalie, origine = (
        scripts["eventi_rapidi"],
        scripts["anomalie"],
        scripts["impulsi_origine"],
    )
    raw = october_recordings(tmp_path_factory.mktemp("raw"))
    arrays = {name: script_arrays(raw[name], SKIP[name]) for name in raw}
    for name, (time, values) in arrays.items():
        node_t, node_v = october[name].arrays()
        assert np.array_equal(node_t - node_t[0], time)
        assert np.array_equal(node_v, values)
        for local in (False, True):
            theirs: Any = anomalie.trova_impulsi(time, values, locale=local)
            ours: Any = ev.find_pulses(time, values, local=local)
            assert theirs[1:] == ours[1:], (name, local)
            assert dicts(theirs[0]) == dicts(ours[0]), (name, local)
        theirs = anomalie.trova_eventi_lenti(time, values, 8.0, 60.0)
        ours = ev.find_slow_events(time, values, 8.0, 60.0)
        assert theirs[1] == ours[1] and dicts(theirs[0]) == dicts(ours[0]), name
        assert list(origine.caratterizza(time, values).values()) == list(
            ev.characterise(time, values).values()
        )

    time, values = arrays["carpoforo"]
    for window in (5.0, 30.0, 600.0):
        assert rapidi.trova_eventi(time, values, 6.0, window) == ev.find_changes(
            time, values, 6.0, window
        )
    step = float(np.median(np.diff(time)))
    indices, _ = ev.find_changes(time, values, 6.0, 5.0)
    for index in indices:
        a: Any = rapidi.misura_evento(time, values, index, step)
        b: Any = ev.measure_change(time, values, index, step)
        assert (a is None) == (b is None)
        if a is not None and b is not None:
            assert a["ampiezza_uV"] == round(b["amplitude_uv"], 2)
            assert a["rumore_locale_uV"] == round(b["local_noise_uv"], 2)
            assert a["rapporto_su_rumore"] == round(b["ratio_to_noise"], 1)
            assert a["pendenza_uV_ora"] == round(b["trend_uv_per_h"], 1)
            assert a["durata_s"] == round(b["duration_s"], 1)
            assert a["classificabile"] == b["classifiable"]
            assert a["torna"] == b["returns"]

    # counts at a common amplitude, and the rate tests behind them
    def entry(name: str) -> dict[str, Any]:
        t, v = arrays[name]
        short, scale_b, step = anomalie.trova_impulsi(t, v, locale=True)
        slow, scale_l = anomalie.trova_eventi_lenti(t, v, 8.0, 60.0)
        short = [d for d in short if d["durata_s"] <= anomalie.DURATA_IMPULSO_S]
        return {
            "brevi": short,
            "lunghi": slow,
            "ore": len(v) * step / 3600.0,
            "soglie": {"brevi": 8.0 * scale_b, "lunghi": 8.0 * scale_l},
        }

    specimen = entry("carpoforo")
    for control in ("cortocircuito", "elettrodi"):
        other = entry(control)
        for key in ("brevi", "lunghi"):
            theirs = anomalie.scala_comune(specimen, other, key)
            ours = ev.common_amplitude_rows(
                np.array([d["ampiezza"] for d in specimen[key]]),
                specimen["soglie"][key],
                specimen["ore"],
                np.array([d["ampiezza"] for d in other[key]]),
                other["soglie"][key],
                other["ore"],
            )
            assert [
                (x, na, nb, None if c is None else list(c.values()))
                for x, na, nb, c in theirs
            ] == [
                (x, na, nb, None if c is None else list(c.values()))
                for x, na, nb, c in ours
            ], (control, key)

    # polarity, the common band, durations and drift
    def ours_p(found: dict[str, Any] | None) -> float:
        assert found is not None
        return float(found["p"])

    short_c = [
        d
        for d in anomalie.trova_impulsi(*arrays["carpoforo"], locale=True)[0]
        if d["durata_s"] <= 2.0
    ]
    short_e = [
        d
        for d in anomalie.trova_impulsi(*arrays["elettrodi"], locale=True)[0]
        if d["durata_s"] <= 2.0
    ]
    amp_c = np.array([d["ampiezza"] for d in short_c])
    amp_e = np.array([d["ampiezza"] for d in short_e])
    band = origine.banda_comune(short_c, short_e)
    assert band == ev.common_band(amp_c, amp_e)
    assert origine.confronta_polarita("c", short_c, "e", short_e)["p"] == (
        ours_p(ev.compare_polarity(amp_c, amp_e))
    )
    assert origine.confronta_polarita("c", short_c, "e", short_e, band)["p"] == (
        ours_p(ev.compare_polarity(amp_c, amp_e, band))
    )
    theirs = origine.test_polarita("c", short_c)
    ours = ev.polarity_test(amp_c)
    assert ours is not None and (theirs["quota"], theirs["p"]) == (
        ours["share"],
        ours["p"],
    )
    durations_c = np.array([d["durata_s"] for d in short_c])
    durations_e = np.array([d["durata_s"] for d in short_e])
    assert origine.test_durata(short_c, short_e, "c", "e")["p"] == (
        ours_p(ev.compare_durations(durations_c, durations_e))
    )
    theirs = origine.test_deriva("c", *arrays["carpoforo"], short_c)
    ours = ev.drift_test(*arrays["carpoforo"], [d["indice"] for d in short_c])[0]
    assert ours is not None and list(theirs.values()) == list(ours.values())
    profile_c = origine.caratterizza(*arrays["carpoforo"])
    profile_e = origine.caratterizza(*arrays["elettrodi"])
    assert (
        origine.valuta_controllo(profile_c, profile_e, "e")
        == ev.coupling(
            ev.characterise(*arrays["carpoforo"]), ev.characterise(*arrays["elettrodi"])
        )["coupled"]
    )


@october_data
def test_remove_pulses_is_the_october_cleaning(
    scripts: Any, tmp_path_factory: pytest.TempPathFactory
) -> None:
    root = tmp_path_factory.mktemp("cleaning")
    raw = october_recordings(root)
    cleaned, _ = run_node("quality/remove_pulses.py", {"recording": raw["carpoforo"]})
    out = root / "raw_data_pulito"
    scripts["anomalie"].pulisci(root / "raw" / "raw_data", out, 8.0)
    pieces = [pd.read_csv(p) for p in sorted(out.rglob("data_*.csv"))]
    frame = pd.concat(pieces, ignore_index=True).sort_values("timestamp_ns")
    channels = [c for c in frame.columns if c.lower().startswith("channel")]
    theirs = frame[channels].to_numpy(dtype=np.float64).mean(axis=1) * 1e6
    ours = cleaned["recording"].column("value_uv")
    # through CSV text and back: equal to the last digits, not bit for bit
    np.testing.assert_allclose(ours, theirs, rtol=1e-12, atol=0)
    summary = row(cleaned["summary"])
    assert 0 < summary["replaced_samples"] < 0.005 * len(ours)  # 350, 0.173%


# ------------------------------------------------- guardrails, by design --


def table(
    n: int,
    label: str,
    role: str,
    threshold: float,
    hours: float = 10.0,
    discarded_s: float = 0.0,
    amplitude: float = 6.0,
) -> Events:
    return Events.of(
        {
            "t_start": np.arange(n) * 60.0,
            "t_end": np.arange(n) * 60.0,
            "amplitude_uv": np.full(n, amplitude),
        },
        label=label,
        role=role,
        threshold_uv=threshold,
        hours=hours,
        discarded_s=discarded_s,
    )


def test_rate_comparison_only_at_the_same_threshold(tmp_path: Path) -> None:
    same_threshold = {
        "a": table(30, "A", "living specimen", 5.0),
        "b": table(10, "B", "living specimen", 5.0),
    }
    outputs, ctx = run_node(
        "statistics/rate_comparison.py", same_threshold, {"check_power": False}
    )
    assert outputs["verdict"].outcome == "excess" and ctx.warnings == []
    different = {**same_threshold, "b": table(10, "B", "living specimen", 0.19)}
    with pytest.raises(GuardrailBlocked, match="Counts compared at the same threshold"):
        run_node("statistics/rate_comparison.py", different, {"check_power": False})
    # overridden with a reason, it goes on and says so
    from mycelia.cli.commands import LIBRARY
    from mycelia_sdk.declaration import coerce, read_declaration
    from mycelia_sdk.loader import load_node

    path = LIBRARY / "statistics" / "rate_comparison.py"
    declaration = read_declaration(path)
    params = {
        k: coerce(p, p.default, declaration.id) for k, p in declaration.params.items()
    }
    params["check_power"] = False
    ctx = Context(tmp_path, 0, overrides={"threshold.common": "same detector, checked"})
    load_node(path).run(different, params, ctx)
    assert ctx.warnings[0][0] == "guardrail.threshold.common"
    assert "overridden (same detector, checked)" in ctx.warnings[0][1]


def test_different_discarded_hours_are_said() -> None:
    inputs = {
        "a": table(30, "A", "living specimen", 5.0, discarded_s=3600.0),
        "b": table(10, "B", "inert substrate", 5.0),
    }
    _, ctx = run_node("statistics/rate_comparison.py", inputs, {"check_power": False})
    assert [code for code, _ in ctx.warnings] == ["guardrail.transient.same"]
    inputs["b"] = table(10, "B", "shorted input", 5.0)  # no electrode to settle
    _, ctx = run_node("statistics/rate_comparison.py", inputs, {"check_power": False})
    assert ctx.warnings == []


def test_origin_nodes_need_a_control() -> None:
    rng = np.random.default_rng(0)
    specimen = Events.of(
        {
            "t_start": np.arange(20.0),
            "t_end": np.arange(20.0),
            "amplitude_uv": rng.uniform(5, 20, 20),
            "duration_s": np.full(20, 0.4),
        },
        label="A",
        role="living specimen",
    )
    other = specimen.with_meta(label="B", role="living specimen")
    for node in ("origin/polarity_comparison.py", "origin/duration_comparison.py"):
        with pytest.raises(GuardrailBlocked, match=r"origin\.exclusion"):
            run_node(
                node, {"specimen": specimen, "control": other}, {"check_power": False}
            )
        control = specimen.with_meta(label="B", role="inert substrate")
        outputs, _ = run_node(
            node, {"specimen": specimen, "control": control}, {"check_power": False}
        )
        assert outputs["verdict"].outcome in ("not different", "inconclusive")


def test_a_negative_without_power_is_inconclusive() -> None:
    inputs = {
        "a": table(10, "A", "living specimen", 5.0),
        "b": table(10, "B", "living specimen", 5.0),
    }
    outputs, ctx = run_node(
        "statistics/rate_comparison.py", inputs, {"check_power": False}
    )
    assert outputs["verdict"].outcome == "inconclusive"
    assert [code for code, _ in ctx.warnings] == ["guardrail.power.checked"]
    outputs, ctx = run_node("statistics/rate_comparison.py", inputs)
    assert (
        outputs["verdict"].outcome == "no excess" and outputs["verdict"].power_checked
    )


def test_level_changes_tell_steps_from_pulses() -> None:
    from mycelia.cli.commands import LIBRARY
    from mycelia_sdk.loader import load_node

    node = load_node(LIBRARY / "events" / "level_changes.py")
    for kind in ("pulses", "steps"):
        time, values = node.synthetic(kind)
        summary, _, _ = node.assess(time, values, 5.0, 6.0)
        assert node.verdict_of(summary).outcome == kind
    # a scale scan with no credible scale suggests nothing, and the search
    # falls back on its own window
    suggestion = pd.DataFrame([{"window_s": None, "weak": False}])
    from mycelia_sdk import Table
    from mycelia_sdk.series import recording_from_arrays

    time, values = node.synthetic("steps")
    outputs, _ = run_node(
        "events/level_changes.py",
        {
            "recording": recording_from_arrays(time, values, label="s"),
            "suggestion": Table.of(suggestion),
        },
        {"window_s": 10.0},
    )
    assert row(outputs["summary"])["window_s"] == 10.0


def test_the_drift_test_misses_locally_detected_pulses() -> None:
    """The October finding the drift node relies on: on pulses found with a
    local threshold the test does not find the contact's drift, at its true
    places it finds a strong link."""
    import importlib
    import sys

    from mycelia.cli.commands import LIBRARY
    from mycelia_sdk.events import drift_test

    sys.path.insert(0, str(LIBRARY / "origin"))
    try:
        synthetic = importlib.import_module("_synthetic")
    finally:
        sys.path.remove(str(LIBRARY / "origin"))
    values, _ = synthetic.cases()["unstable"]
    found = [p["index"] for p in synthetic.short_pulses(values)]
    result, _ = drift_test(synthetic.TIME, values, found, draws=500)
    assert result is not None and result["p"] >= 0.01


def test_defaults_are_the_methods_constants() -> None:
    from mycelia.cli.commands import LIBRARY
    from mycelia_sdk import events as ev
    from mycelia_sdk.declaration import read_declaration

    def default(relative: str, name: str) -> Any:
        return read_declaration(LIBRARY / relative).params[name].default

    assert default("events/short_pulses.py", "sigmas") == ev.PULSE_SIGMAS
    assert default("events/short_pulses.py", "baseline_s") == ev.BASELINE_S
    assert default("events/short_pulses.py", "max_duration_s") == ev.PULSE_MAX_S
    assert default("events/slow_events.py", "sigmas") == ev.PULSE_SIGMAS
    assert default("events/slow_events.py", "window_s") == ev.SLOW_WINDOW_S
    assert default("events/scale_scan.py", "sigmas") == ev.CHANGE_SIGMAS
    assert default("events/level_changes.py", "sigmas") == ev.CHANGE_SIGMAS
    assert default("quality/remove_pulses.py", "sigmas") == ev.PULSE_SIGMAS
    assert default("origin/drift_association.py", "draws") == ev.DRAWS


def test_every_new_node_passes_its_check() -> None:
    from mycelia.cli.commands import LIBRARY
    from mycelia_sdk.check import check_node

    paths = [LIBRARY / "quality" / "remove_pulses.py"]
    for folder in ("events", "statistics", "origin"):
        paths += [
            p
            for p in sorted((LIBRARY / folder).glob("*.py"))
            if not p.name.startswith("_")
        ]
    for path in paths:
        report = check_node(path)
        assert report.errors == [], (path.name, report.errors)
        assert report.example == "ran", path.name
        assert report.power in ("not declared",) or report.power.startswith("passed")


def test_the_nodes_through_the_engine(tmp_path: Path) -> None:
    import json
    import shutil
    from datetime import UTC, datetime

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
    project = Project.create(tmp_path / "project", "Events")
    project.import_session(session, when=datetime(2026, 11, 23, 12, tzinfo=UTC))
    nodes = (
        PatchNode(
            "load", "mycelia.input.load_session", "1.0.0", {"session": fixture.name}
        ),
        PatchNode("pick", "mycelia.input.select_recordings", "1.0.0"),
        PatchNode("pulses", "mycelia.events.short_pulses", "1.0.0"),
        PatchNode("clean", "mycelia.quality.remove_pulses", "1.0.0"),
        PatchNode(
            "polarity", "mycelia.origin.polarity", "1.0.0", {"check_power": False}
        ),
    )
    links = (
        Link("load", "recordings", "pick", "recordings"),
        Link("pick", "first", "pulses", "recording"),
        Link("pick", "first", "clean", "recording"),
        Link("pulses", "pulses", "polarity", "events"),
    )
    engine = Engine(project.folder, registry_for(project.folder), workers=2)
    result = engine.run(engine.plan(Patch("events", nodes, links)))
    assert result.ok, {k: o.error for k, o in result.outcomes.items() if o.error}

    def output(node: str, name: str) -> Any:
        folder = result.outcomes[node].folder
        assert folder is not None
        stored = json.loads((folder / "outputs.json").read_text("utf-8"))
        return decode(stored[name], folder)

    found = output("pulses", "pulses")
    assert isinstance(found, Events) and found.threshold_uv is not None
    assert found.meta["local_threshold"] is True
    assert isinstance(output("polarity", "verdict"), Verdict)
    assert isinstance(output("clean", "recording"), Recording)
