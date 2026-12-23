# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6f.1: motif search, event sequence motifs, motif families.

The matrix profile is checked against a brute-force search; each node on
synthetic cases with a known answer: a form returning fourteen times in
noise, a rhythm of intervals at changing tempi, three families of forms;
and on what must not be found (noise, irregular pulses, random forms).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from support.run_node import run_node
from trifola_sdk import Context, Events, Table
from trifola_sdk.activity import series_of

CTX = Context(Path(), 0)


# ---------------------------------------------------------------- profile --


@pytest.mark.parametrize("mode", ["shape", "centred", "raw"])
def test_the_profile_matches_a_brute_force_search(mode: str) -> None:
    from trifola.library.motifs import _profile as kit

    rng = np.random.default_rng(0)
    x = rng.normal(0, 1, 400).cumsum()
    x[150:160] = np.nan
    piece = np.zeros(len(x), dtype=int)
    piece[150:160] = -1
    piece[160:] = 1
    m = 10
    prepared = kit.prepare(x, piece, m, mode)
    found = kit.profile(prepared, m, 2)
    floor = np.median(np.sqrt(prepared.sumsq / m)[prepared.valid])

    def norm(a: np.ndarray) -> np.ndarray:
        if mode == "shape":
            return np.asarray((a - a.mean()) / max(a.std(), floor))
        return np.asarray(a - a.mean() if mode == "centred" else a)

    n = len(prepared.valid)
    for i in range(0, n, 37):
        if not prepared.valid[i]:
            assert not np.isfinite(found[i])
            continue
        row = np.full(n, np.inf)
        for j in range(n):
            if prepared.valid[j] and abs(i - j) >= m:
                row[j] = np.linalg.norm(norm(x[i : i + m]) - norm(x[j : j + m]))
        _, second = kit.nearest(row, m, 2)
        assert found[i] == pytest.approx(second[-1], rel=1e-6)


def test_no_stretch_crosses_a_hole() -> None:
    from trifola.library.motifs._profile import prepare

    x = np.arange(20, dtype=float)
    x[8] = np.nan
    piece = np.r_[np.zeros(8), -1, np.ones(11)].astype(int)
    prepared = prepare(x, piece, 4, "raw")
    assert not prepared.valid[5:9].any()
    assert prepared.valid[:5].all() and prepared.valid[9:].all()


# ----------------------------------------------------------- motif search --


def test_a_returning_form_is_found_where_it_is() -> None:
    from trifola.library.motifs import motif_search

    params = {
        "shortest_h": 6.0,
        "longest_h": 6.0,
        "lengths": 1,
        "compare": "shape",
        "fewest": 4,
        "motifs_per_length": 1,
        "radius": 2.0,
        "max_points": 3000,
        "surrogates": 39,
        "alpha": 0.05,
    }
    series = series_of(motif_search.synthetic(True, 1))[0]
    _, found = motif_search.search_series(series, params, np.random.default_rng(1))
    motifs = [f for f in found if "motif" in f]
    assert len(motifs) == 1 and len(motifs[0]["occurrences"]) >= 10
    quiet = series_of(motif_search.synthetic(False, 1))[0]
    _, found = motif_search.search_series(quiet, params, np.random.default_rng(1))
    assert not [f for f in found if "motif" in f]


def test_motif_search_node_gives_occurrences_for_the_figures() -> None:
    from trifola.library.motifs import motif_search

    inputs, params = motif_search.example(CTX)
    out, _ = run_node("motifs/motif_search.py", inputs, params)
    motifs = out["motifs"].data.to_pandas()
    assert len(motifs) >= 1
    assert out["verdict"].outcome.endswith("recurring motif") or "motifs" in (
        out["verdict"].outcome
    )
    spots = out["occurrences"].data.to_pandas()
    assert {"t_start", "t_end", "t_peak", "channel", "motif"} <= set(spots.columns)
    assert (spots["t_end"] > spots["t_start"]).all()
    shapes = out["shapes"].data.to_pandas()
    assert shapes.groupby("motif")["position"].count().eq(32).all()
    assert out["shapes"].meta["kind"] == "series"


def test_a_motif_too_short_for_the_grid_is_refused() -> None:
    from trifola.library.motifs import motif_search

    with pytest.raises(ValueError, match="fewer than four windows"):
        run_node(
            "motifs/motif_search.py",
            {"activity": motif_search.synthetic(True, 1)},
            {"shortest_h": 0.5, "longest_h": 1.0},
        )


def test_motif_search_power_holds() -> None:
    from trifola.library.motifs import motif_search

    assert motif_search.power(CTX).passed


# --------------------------------------------------- event sequence motifs --


def test_long_intervals_end_a_sequence() -> None:
    from trifola.library.motifs.event_sequence_motifs import intervals_of

    times = np.array([0, 10, 20, 30, 1000, 1010, 1020.0])
    segment = np.zeros(len(times), dtype=np.int64)
    values, piece, limit = intervals_of(times, segment, 0.0)
    assert limit == 100.0  # ten times the median interval
    assert np.isnan(values[3]) and piece[3] == -1
    assert list(piece) == [0, 0, 0, -1, 1, 1]
    segment[5:] = 1  # a new segment between the 6th and 5th event
    _, piece, _ = intervals_of(times, segment, 0.0)
    assert piece[4] == -1


def test_shuffles_stay_within_blocks() -> None:
    from trifola.library.motifs.event_sequence_motifs import local_shuffle

    values = np.arange(40, dtype=float)
    piece = np.zeros(40, dtype=np.int64)
    out = local_shuffle(values, piece, 10, np.random.default_rng(0))
    for start in range(0, 40, 10):
        assert sorted(out[start : start + 10]) == list(values[start : start + 10])


def test_a_rhythm_at_changing_tempi_is_found() -> None:
    from trifola.library.motifs import event_sequence_motifs

    out, _ = run_node(
        "motifs/event_sequence_motifs.py",
        {"events": [event_sequence_motifs.synthetic(True, 1)]},
        {
            "shortest": 6,
            "longest": 6,
            "lengths": 1,
            "motifs_per_length": 1,
            "surrogates": 39,
        },
    )
    motifs = out["motifs"].data.to_pandas()
    assert len(motifs) == 1
    intervals = np.array([float(v) for v in motifs["intervals_s"].iloc[0].split(",")])
    ratios = intervals / intervals[0]
    assert ratios == pytest.approx(event_sequence_motifs.RHYTHM, rel=0.05)
    assert motifs["occurrences"].iloc[0] >= 12
    spots = out["occurrences"].data.to_pandas()
    assert (spots["events"] == 7).all()


def test_too_few_events_are_said_plainly() -> None:
    frame = {"t_start": np.arange(10.0), "t_end": np.arange(10.0) + 0.5}
    with pytest.raises(ValueError, match="30 events"):
        run_node(
            "motifs/event_sequence_motifs.py",
            {"events": [Events.of(frame, label="few")]},
            {},
        )


def test_event_sequence_power_holds() -> None:
    from trifola.library.motifs import event_sequence_motifs

    assert event_sequence_motifs.power(CTX).passed


# ----------------------------------------------------------- motif families --


def test_warping_forgives_a_small_shift_not_a_mirror() -> None:
    from trifola.library.motifs.motif_families import warping

    u = np.linspace(0, 1, 32)
    form = np.exp(-((u - 0.5) ** 2) / 0.01)
    shifted = np.exp(-((u - 0.55) ** 2) / 0.01)
    mirrored = -form
    d = warping(np.array([form, shifted, mirrored]))
    assert d[0, 1] < 0.1 < d[0, 2]
    assert np.allclose(d, d.T)


def test_three_families_are_found_and_random_forms_make_none() -> None:
    from trifola.library.motifs import motif_families

    params = {"null_clouds": 15, "resamplings": 8, "k_max": 6}
    out, _ = run_node(
        "motifs/motif_families.py",
        {"shapes": [motif_families.synthetic("families", 1)]},
        params,
    )
    assert out["verdict"].outcome == "3 families"
    families = out["families"].data.to_pandas()
    index = families["motif"].str.split(":").str[1].astype(int)
    for kind in range(3):
        assert families.loc[index % 3 == kind, "family"].nunique() == 1
    out, _ = run_node(
        "motifs/motif_families.py",
        {"shapes": [motif_families.synthetic("continuum", 1)]},
        params,
    )
    assert out["verdict"].outcome == "a continuum of forms, not families"


def test_families_label_the_occurrences() -> None:
    from trifola.library.motifs import motif_families

    shapes = motif_families.synthetic("families", 2)
    names = shapes.data.to_pandas()["motif"].unique()
    spots = Events.of(
        {
            "channel": [n.split(":")[0] for n in names],
            "motif": list(names),
            "t_start": np.arange(len(names)) * 100.0,
            "t_end": np.arange(len(names)) * 100.0 + 50,
        },
        label="spots",
    )
    out, _ = run_node(
        "motifs/motif_families.py",
        {"shapes": [shapes], "occurrences": [spots]},
        {"null_clouds": 10, "resamplings": 5},
    )
    labelled = out["occurrences"].data.to_pandas()
    assert labelled["family"].notna().all()


def test_too_few_motifs_are_each_a_family_of_their_own() -> None:
    from trifola.library.motifs import motif_families

    shapes = motif_families.synthetic("families", 2)
    frame = shapes.data.to_pandas()
    few = frame[frame["motif"].isin(frame["motif"].unique()[:2])]
    names = few["motif"].unique()
    spots = Events.of(
        {
            "channel": [n.split(":")[0] for n in names],
            "motif": list(names),
            "t_start": [0.0, 100.0],
            "t_end": [50.0, 150.0],
        },
        label="spots",
    )
    out, ctx = run_node(
        "motifs/motif_families.py",
        {
            "shapes": [Table.of(few, shapes.units, **shapes.meta)],
            "occurrences": [spots],
        },
    )
    families = out["families"].data.to_pandas()
    assert sorted(families["family"].unique()) == [1, 2]
    assert not out["families"].meta["valid"]
    assert out["verdict"].outcome == "not tested: too few motifs"
    assert ctx.headline_text.startswith("Too few motifs to look for families (2")
    assert out["occurrences"].data.to_pandas()["family"].tolist() == [1, 2]


def test_shapes_of_two_kinds_are_refused() -> None:
    from trifola.library.motifs import motif_families

    one = motif_families.synthetic("families", 1)
    other = Table.of(one.data, label="x", kind="intervals", compare="centred")
    with pytest.raises(ValueError, match="one kind"):
        run_node("motifs/motif_families.py", {"shapes": [one, other]}, {})


def test_family_power_holds() -> None:
    from trifola.library.motifs import motif_families

    assert motif_families.power(CTX).passed


# ------------------------------------------------------------ 6f.2: context --


def test_the_clock_and_the_state_are_found_and_chance_is_not() -> None:
    from trifola.library.motifs import motif_context

    inputs, params = motif_context.example(CTX)
    out, _ = run_node("motifs/motif_context.py", inputs, params)
    table = out["context"].data.to_pandas()
    bound = set(
        zip(
            table.loc[table["bound"], "group"],
            table.loc[table["bound"], "context"],
            strict=True,
        )
    )
    assert ("family 1", "hour of day") in bound
    assert not any(group == "family 3" for group, _ in bound)
    row = table[(table["group"] == "family 1") & (table["context"] == "hour of day")]
    assert row["detail"].iloc[0] == "around 14.0 h"
    spots = out["occurrences"].data.to_pandas()
    assert {"hour", "state_level"} <= set(spots.columns)


def test_a_burst_on_one_day_is_not_an_hour() -> None:
    from trifola.library.motifs.motif_context import examine

    rng = np.random.default_rng(2)
    start = 1_764_547_200.0
    # twenty occurrences within one hour of one day, ten scattered over a month:
    # counted as thirty independent times they would gather at 13 h (Rayleigh
    # p far below 0.001); turned day by day, the burst is one day among many
    times = np.sort(
        np.r_[
            start + 5 * 86400 + 13 * 3600 + rng.uniform(0, 3600, 20),
            rng.uniform(start, start + 30 * 86400, 10),
        ]
    )
    table = examine(
        {"burst": times},
        [],
        {"zone": "UTC", "fewest": 5, "shifts": 499, "alpha": 0.05},
        rng,
    )
    assert not table["bound"].any()


def test_classes_as_state_are_read_as_categories() -> None:
    from trifola.library.motifs import motif_context

    events, state = motif_context.synthetic(2)
    frame = state.data.to_pandas()
    high = frame["activity"] > frame["activity"].quantile(0.7)
    classes = frame.assign(**{"class": high.astype(int)})
    out, _ = run_node(
        "motifs/motif_context.py",
        {"occurrences": [events], "state": Table.of(classes.drop(columns="activity"))},
        {"zone": "UTC"},
    )
    table = out["context"].data.to_pandas()
    row = table[(table["group"] == "family 2") & (table["context"] == "state class")]
    assert row["bound"].iloc[0]
    assert row["detail"].iloc[0] == "most over-represented: 1"


def test_context_power_holds() -> None:
    from trifola.library.motifs import motif_context

    assert motif_context.power(CTX).passed


# ------------------------------------------------------------- 6f.2: syntax --


def test_a_grammar_is_found_with_its_transitions() -> None:
    from trifola.library.motifs import motif_syntax

    inputs, params = motif_syntax.example(CTX)
    out, _ = run_node("motifs/motif_syntax.py", inputs, params)
    table = out["transitions"].data.to_pandas()
    preferred = set(
        zip(
            table.loc[table["kind"] == "preferred", "before"],
            table.loc[table["kind"] == "preferred", "after"],
            strict=True,
        )
    )
    assert preferred == {
        ("family 1", "family 2"),
        ("family 2", "family 3"),
        ("family 3", "family 1"),
        ("family 3", "family 4"),
        ("family 4", "family 1"),
    }
    assert out["verdict"].outcome.startswith("an order")


def test_memory_beyond_one_step_is_found() -> None:
    from trifola.library.motifs.motif_syntax import Sequence, examine

    # A B A C A B A C ...: after A, what comes depends on the symbol before A
    symbols = list("ABAC" * 80)
    seq = Sequence(
        symbols,
        np.zeros(len(symbols), dtype=np.int64),
        np.arange(len(symbols)) // 40,
        runs=False,
    )
    _, summary = examine(
        seq,
        {"shuffle_within": "each day", "shuffles": 199, "alpha": 0.05},
        np.random.default_rng(0),
    )
    assert summary["memory_p"] <= 0.05
    assert summary["memory_gain_bits"] > 0.5


def test_classes_count_changes_of_state_only() -> None:
    from trifola.library.motifs.motif_syntax import from_classes

    t = 1800.0 * np.arange(12)
    labels = [0, 0, 1, 1, 1, 2, 0, 0, 1, 1, 2, 2]
    seq = from_classes(
        Table.of(pd.DataFrame({"t": t, "class": labels, "channel": ["c"] * 12}))
    )
    assert [seq.names[c] for c in seq.codes] == [
        "class 0",
        "class 1",
        "class 2",
        "class 0",
        "class 1",
        "class 2",
    ]


def test_occurrences_or_classes_but_not_both() -> None:
    from trifola.library.motifs import motif_syntax

    with pytest.raises(ValueError, match="either"):
        run_node("motifs/motif_syntax.py", {}, {})
    with pytest.raises(ValueError, match="either"):
        run_node(
            "motifs/motif_syntax.py",
            {
                "occurrences": [motif_syntax.synthetic(True, 1)],
                "classes": Table.of(pd.DataFrame({"t": [0.0], "class": [1]})),
            },
            {},
        )


def test_one_kind_of_motif_has_no_order_to_test() -> None:
    from trifola.library.motifs import motif_syntax

    frame = motif_syntax.synthetic(True, 1).data.to_pandas()
    one = frame[frame["family"] == frame["family"].iloc[0]]
    out, ctx = run_node(
        "motifs/motif_syntax.py", {"occurrences": [Events.of(one, label="one")]}
    )
    assert out["verdict"].outcome.startswith("not tested")
    assert out["transitions"].data.num_rows == 0
    assert ctx.headline_text == "No order to look for: only 1 kind of motif"


def test_syntax_power_holds() -> None:
    from trifola.library.motifs import motif_syntax

    assert motif_syntax.power(CTX).passed


# ------------------------------------------------------------- 6f.2: export --


def test_a_motif_alone_is_its_own_detector(tmp_path: Path) -> None:
    from trifola.library.motifs import motif_search

    activity = motif_search.synthetic(True, 1)
    found, _ = run_node(
        "motifs/motif_search.py",
        {"activity": activity},
        {
            "shortest_h": 6.0,
            "longest_h": 6.0,
            "lengths": 1,
            "motifs_per_length": 1,
            "surrogates": 39,
        },
    )
    families, _ = run_node(
        "motifs/motif_families.py",
        {"shapes": [found["shapes"]], "occurrences": [found["occurrences"]]},
    )
    assert families["families"].meta["alone"]
    out, _ = run_node(
        "motifs/motif_detector_export.py",
        {
            "motifs": [found["motifs"]],
            "families": families["families"],
            "activity": activity,
        },
        {},
        tmp_path,
    )
    assert out["detectors"].data.num_rows == 1


def test_detectors_fire_where_the_search_found_the_motif(tmp_path: Path) -> None:
    import json

    from trifola.library.motifs import motif_search

    activity = motif_search.synthetic(True, 1)
    found, _ = run_node(
        "motifs/motif_search.py",
        {"activity": activity},
        {
            "shortest_h": 6.0,
            "longest_h": 6.0,
            "lengths": 1,
            "motifs_per_length": 1,
            "surrogates": 39,
        },
    )
    out, _ = run_node(
        "motifs/motif_detector_export.py",
        {"motifs": [found["motifs"]], "activity": activity},
        {"export_folder": str(tmp_path / "device"), "export_name": "lights"},
        tmp_path,
    )
    check = out["check"].data.to_pandas()
    occurrences = int(found["motifs"].data.to_pandas()["occurrences"].iloc[0])
    assert abs(int(check["detections"].iloc[0]) - occurrences) <= 2
    written = json.loads((tmp_path / "device" / "lights.json").read_text())
    assert written["format"] == "trifola-motif-detector"
    assert written["compare"] == "shape"
    detector = written["detectors"][0]
    assert len(detector["template"]) == detector["length"] == 12
    assert (tmp_path / "motif_detector.json").exists()


def test_one_detector_per_confirmed_family(tmp_path: Path) -> None:
    from trifola.library.motifs.motif_detector_export import detectors_of

    motifs = Table.of(
        pd.DataFrame(
            {
                "motif": ["a", "b", "c"],
                "length": [4, 4, 4],
                "template": ["1, -1, 1, -1"] * 3,
                "radius": [1.0] * 3,
                "floor": [0.1] * 3,
                "step_s": [60.0] * 3,
            }
        ),
        kind="series",
        compare="shape",
    )
    families = Table.of(
        pd.DataFrame(
            {
                "motif": ["a", "b", "c"],
                "family": [1, 1, 2],
                "distance_to_medoid": [0.3, 0.1, 0.0],
            }
        ),
        valid=True,
    )
    table, _ = detectors_of([motifs], families)
    assert sorted(table["name"]) == ["b", "c"]
    refused = Table.of(families.data, valid=False)
    with pytest.raises(ValueError, match="not confirmed"):
        detectors_of([motifs], refused)
