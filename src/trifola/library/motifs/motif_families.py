# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Families of motifs: forms that resemble each other, gathered and tested.

*Motif search* and *Event sequence motifs* find motifs one by one, on each
channel, at each length; many are variants of a few forms. This node
gathers them into families by their signatures (each motif's form on 32
points, normalised as it was compared) and, optionally, their durations.

**The distance.** Two signatures are compared by dynamic time warping
within a band of a tenth of their length: a form whose notch comes a
little earlier is the same form, a form reversed is not. With *Duration
weight* the difference of their durations counts too (in logarithm: twice
as long weighs as much whatever the scale), since two motifs of the same
form, one of an hour and one of a day, are likely different phenomena.

**The test.** The motifs are grouped by average linkage for every number of
families from *Fewest families* to *Most families*. A partition counts only
if it is

1. **separated** beyond chance: its silhouette exceeds those of *Null
   clouds* sets of random forms with the same spectra (each signature with
   its phases drawn at random, the durations shuffled), by the normal tail
   of their silhouettes, corrected for the numbers of families tried;
2. **stable**: leaving out a fifth of the motifs and grouping again gives
   the same families (adjusted Rand index at least *Least stability*);
3. **without lone members**: every family has at least two motifs.

Among those that count, the number of families is the one that beats the
random forms by the widest margin. When none counts, the motifs form a
continuum of forms and the families are reported only as a description.

With *Occurrences* linked (the occurrences of the motifs), each occurrence
gets its family: the input of *Motif context*.

Review of the station's ``discover_macro_motif_families.py`` (v1.5): the
same idea of a distance on resampled signatures with duration, the same
hierarchical clustering, the same refusal of lone families. Changed: the
number of families is chosen against random forms (the station chose
between silhouette and gap statistic by a rule of its own on the
separation ratio, tuned on one run of 403 motifs); stability is required;
dynamic time warping within a band replaces soft-DTW (the band keeps a form
from being matched to its mirror); average linkage, since Ward's needs
Euclidean distances; the weights of regime features, tied to one
organism's variables, are left out.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy.cluster import hierarchy

from trifola_sdk import Context, Events, PowerResult, Problem, Table, Verdict
from trifola_sdk.clusters import adjusted_rand, silhouette_of
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

NODE = {
    "id": "trifola.motifs.motif_families",
    "name": "Motif families",
    "category": "Motifs",
    "summary": {
        "does": (
            "Gathers motifs that resemble each other into families, and tests them."
        ),
        "when": "After a motif search that found many similar shapes.",
        "gives": (
            "Each motif's family, a summary per family, and whether "
            "the families are distinct."
        ),
    },
    "version": "1.2.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "sakoe1978",
            "role": "method",
            "note": (
                "dynamic time warping within a band, so that a form is not matched "
                "to its mirror"
            ),
        },
        {
            "key": "sokal1958",
            "role": "method",
            "note": "average linkage",
        },
        {
            "key": "rousseeuw1987",
            "role": "method",
            "note": "the silhouette that measures how separate the families are",
        },
        {
            "key": "hubert1985",
            "role": "method",
            "note": "the adjusted Rand index that measures their stability",
        },
        {
            "key": "theiler1992",
            "role": "method",
            "note": "random forms with each signature's spectrum and random phases",
        },
        {
            "key": "dunn1961",
            "role": "method",
            "note": "the correction across the numbers of families tried",
        },
    ],
    "inputs": {
        "shapes": {
            "type": "Table",
            "label": "Shapes",
            "multiple": True,
            "description": (
                "Shapes of motifs, from Motif search or Event sequence motifs."
            ),
        },
        "occurrences": {
            "type": "Events",
            "label": "Occurrences",
            "multiple": True,
            "optional": True,
            "description": "Their occurrences, to label each with its family.",
        },
    },
    "outputs": {
        "families": {
            "type": "Table",
            "label": "Families",
            "description": "One row per motif: the family it belongs to.",
        },
        "summary": {
            "type": "Table",
            "label": "Summary",
            "description": (
                "One row per family: how many members, which channels, how alike."
            ),
        },
        "partitions": {
            "type": "Table",
            "label": "Partitions",
            "description": (
                "Every number of families tried, with the tests that chose one."
            ),
        },
        "occurrences": {
            "type": "Events",
            "label": "Occurrences with families",
            "description": "The occurrences, each with its family.",
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the motifs fall into distinct families or form a continuum."
            ),
            "answers": {
                "k families": (
                    "The motifs fall into k families, "
                    "more distinct than random forms "
                    "would be."
                ),
                "a continuum of forms, not families": (
                    "The motifs form a continuum of shapes, not distinct families."
                ),
            },
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "duration_weight": {
            "type": "float",
            "default": 0.5,
            "min": 0.0,
            "max": 10.0,
            "label": "Duration weight",
            "description": (
                "How much a difference in duration counts against a "
                "difference in shape."
            ),
        },
        "k_min": {
            "type": "int",
            "default": 2,
            "min": 2,
            "label": "Fewest families",
            "description": "The fewest families tried.",
        },
        "k_max": {
            "type": "int",
            "default": 8,
            "min": 2,
            "label": "Most families",
            "description": "The most families tried.",
        },
        "null_clouds": {
            "type": "int",
            "default": 30,
            "min": 5,
            "label": "Null clouds",
            "description": (
                "How many random clouds of shapes make the chance to beat."
            ),
        },
        "resamplings": {
            "type": "int",
            "default": 20,
            "min": 2,
            "label": "Resamplings",
            "description": (
                "How many resamplings check that the families stay the same."
            ),
        },
        "min_stability": {
            "type": "float",
            "default": 0.6,
            "min": 0.0,
            "max": 1.0,
            "label": "Least stability (adjusted Rand)",
            "description": (
                "Families must come back at least this alike on "
                "resampling (1: always identical)."
            ),
        },
        "alpha": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 1.0,
            "label": "Significance",
            "description": (
                "How small the chance must be to call a result real: 0.05"
                " means less than one time in twenty by chance."
            ),
        },
    },
    "power_check": "power",
    "example": "example",
}

LEAST_MOTIFS = 6
BAND = 0.1
"""Half-width of the warping band, as a share of the signature's length."""


def gather(shapes: list[Table]) -> tuple[pd.DataFrame, np.ndarray, str]:
    """One row per motif (channel, motif, duration) and its signature."""
    kinds = {t.meta.get("kind", "") for t in shapes}
    compares = {t.meta.get("compare", "") for t in shapes}
    if len(kinds) > 1:
        raise Problem(
            "Motifs of series and motifs of intervals are linked together.",
            why="Their forms are of different things: they cannot be one family.",
            fix="Link the shapes of one kind only.",
        )
    if len(compares) > 1:
        raise Problem(
            "These shapes were compared in different ways "
            f"({', '.join(sorted(compares))}).",
            why="Their signatures are not on the same scale.",
            fix="Link shapes from searches made with the same Compare.",
        )
    frame = pd.concat([t.data.to_pandas() for t in shapes], ignore_index=True)
    needed = {"channel", "motif", "duration_s", "position", "value"}
    if not needed <= set(frame.columns):
        raise Problem(
            "These tables are not motif shapes.",
            why="Families are made from the signatures of motifs.",
            fix="Link the Shapes output of Motif search or Event sequence motifs.",
        )
    frame = frame.sort_values(["motif", "position"])
    rows, signatures = [], []
    for name, part in frame.groupby("motif", sort=False):
        rows.append(
            {
                "channel": part["channel"].iloc[0],
                "motif": name,
                "duration_s": float(part["duration_s"].iloc[0]),
            }
        )
        signatures.append(part["value"].to_numpy(float))
    lengths = {len(s) for s in signatures}
    if len(lengths) > 1:
        raise Problem(
            "The signatures have different lengths.",
            why="They come from different versions of the search.",
            fix="Run the searches again and link their Shapes.",
        )
    return pd.DataFrame(rows), np.array(signatures), next(iter(compares))


def warping(signatures: np.ndarray) -> np.ndarray:
    """Pairwise dynamic time warping within a band, per point (square matrix)."""
    n, length = signatures.shape
    band = max(round(BAND * length), 1)
    a_index, b_index = np.triu_indices(n, 1)
    a, b = signatures[a_index], signatures[b_index]
    inf = np.inf
    previous = np.full((len(a_index), length + 1), inf)
    previous[:, 0] = 0.0
    for i in range(1, length + 1):
        current = np.full((len(a_index), length + 1), inf)
        for j in range(max(1, i - band), min(length, i + band) + 1):
            cost = (a[:, i - 1] - b[:, j - 1]) ** 2
            current[:, j] = cost + np.minimum(
                np.minimum(previous[:, j - 1], previous[:, j]), current[:, j - 1]
            )
        previous = current
    out = np.zeros((n, n))
    out[a_index, b_index] = out[b_index, a_index] = np.sqrt(
        previous[:, length] / length
    )
    return out


def distances_of(
    signatures: np.ndarray, durations: np.ndarray, weight: float
) -> np.ndarray:
    """Form by warping, plus the weighted difference of log durations."""
    d = warping(signatures)
    if weight > 0:
        logs = np.log(np.maximum(durations, 1e-12))
        d = d + weight * np.abs(logs[:, None] - logs[None, :])
    return d


def partition(distance: np.ndarray, k: int) -> np.ndarray:
    """Average-linkage families, k of them (labels from 0)."""
    condensed = distance[np.triu_indices(len(distance), 1)]
    tree = hierarchy.linkage(condensed, method="average")
    return np.asarray(hierarchy.fcluster(tree, k, criterion="maxclust")) - 1


def randomised(
    signatures: np.ndarray, mode: str, rng: np.random.Generator
) -> np.ndarray:
    """Each signature with its spectrum and random phases, normalised again."""
    spectrum = np.fft.rfft(signatures, axis=1)
    phases = np.asarray(rng.uniform(0, 2 * np.pi, spectrum.shape))
    phases[:, 0] = np.angle(spectrum[:, 0])
    out = np.fft.irfft(np.abs(spectrum) * np.exp(1j * phases), n=signatures.shape[1])
    if mode != "raw":
        out = out - out.mean(axis=1, keepdims=True)
    if mode == "shape":
        spread = out.std(axis=1, keepdims=True)
        out = np.where(spread > 0, out / np.where(spread > 0, spread, 1), out)
    return np.asarray(out, dtype=float)


def upper_tail(score: float, null: np.ndarray) -> float:
    """P(null ≥ score) from a normal fitted to the null silhouettes."""
    from math import erfc, sqrt

    null = np.asarray(null, dtype=float)
    null = null[np.isfinite(null)]
    if len(null) < 3:
        return float("nan")
    spread = float(null.std(ddof=1))
    if spread <= 0:
        return 0.0 if score > null.max() else 1.0
    return float(0.5 * erfc((score - float(null.mean())) / spread / sqrt(2)))


def examine(
    signatures: np.ndarray,
    durations: np.ndarray,
    mode: str,
    params: dict[str, Any],
    rng: np.random.Generator,
) -> tuple[pd.DataFrame, dict[int, np.ndarray], np.ndarray]:
    """Every number of families: silhouette, null, stability, lone members."""
    n = len(signatures)
    weight = params["duration_weight"]
    distance = distances_of(signatures, durations, weight)
    high = min(params["k_max"], n // 2)
    ks = list(range(params["k_min"], high + 1))
    if not ks:
        raise Problem(
            f"{n} motifs are too few for {params['k_min']} families of two at least.",
            why="Each family needs at least two motifs.",
            fix="Lower Fewest families, or find more motifs.",
        )
    nulls: dict[int, list[float]] = {k: [] for k in ks}
    for _ in range(params["null_clouds"]):
        fake = distances_of(
            randomised(signatures, mode, rng), rng.permutation(durations), weight
        )
        for k in ks:
            nulls[k].append(silhouette_of(fake, partition(fake, k)))
    rows, labellings = [], {}
    for k in ks:
        labels = partition(distance, k)
        labellings[k] = labels
        score = silhouette_of(distance, labels)
        agreement = []
        for _ in range(params["resamplings"]):
            keep = np.sort(rng.choice(n, max(int(0.8 * n), k + 1), replace=False))
            again = partition(distance[np.ix_(keep, keep)], k)
            agreement.append(adjusted_rand(labels[keep], again))
        sizes = np.bincount(labels, minlength=k)
        null = np.asarray(nulls[k])
        p = min(upper_tail(score, null) * len(ks), 1.0)
        rows.append(
            {
                "k": k,
                "silhouette": score,
                "null_p95": float(np.nanpercentile(null, 95)),
                "margin": score - float(np.nanpercentile(null, 95)),
                "p": p,
                "stability": float(np.mean(agreement)),
                "smallest": int(sizes.min()),
            }
        )
    table = pd.DataFrame(rows)
    table["separated"] = table["p"] <= params["alpha"]
    table["stable"] = table["stability"] >= params["min_stability"]
    table["no_lone_member"] = table["smallest"] >= 2
    table["valid"] = table["separated"] & table["stable"] & table["no_lone_member"]
    return table, labellings, distance


def medoids(distance: np.ndarray, labels: np.ndarray) -> dict[int, int]:
    """The member of each family closest on average to the others."""
    out = {}
    for f in np.unique(labels):
        members = np.flatnonzero(labels == f)
        inner = distance[np.ix_(members, members)].mean(axis=1)
        out[int(f)] = int(members[np.argmin(inner)])
    return out


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Gather the motifs into families and test the partition."""
    shapes = inputs["shapes"]
    shapes = shapes if isinstance(shapes, list) else [shapes]
    if all(table.data.num_rows == 0 for table in shapes):
        raise Problem(
            "No motif is linked.",
            why="The shapes linked hold no motif: the search found none.",
            fix="Look for motifs with other settings, or in a longer recording.",
        )
    motifs, signatures, mode = gather(shapes)
    if not len(motifs):
        raise Problem(
            "No motif is linked.",
            why="The shapes linked hold no motif: the search found none.",
            fix="Look for motifs with other settings, or in a longer recording.",
        )
    if len(motifs) < LEAST_MOTIFS:
        return each_alone(motifs, shapes, inputs, params, ctx)
    if params["k_max"] < params["k_min"]:
        raise Problem(
            "Most families is smaller than Fewest families.",
            why="The node tries every number of families between the two.",
            fix="Make Most families at least as large as Fewest families.",
        )
    rng = np.random.default_rng(ctx.seed)
    durations = motifs["duration_s"].to_numpy(float)
    partitions, labellings, distance = examine(signatures, durations, mode, params, rng)
    valid = partitions[partitions["valid"]]
    best = (
        int(valid.sort_values("margin", ascending=False)["k"].iloc[0])
        if len(valid)
        else 0
    )
    chosen = best or int(
        partitions.sort_values("silhouette", ascending=False)["k"].iloc[0]
    )
    labels = labellings[chosen]
    centre = medoids(distance, labels)
    motifs["family"] = labels + 1
    motifs["distance_to_medoid"] = [
        float(distance[i, centre[int(f)]]) for i, f in enumerate(labels)
    ]
    summary = []
    for f, m in centre.items():
        members = np.flatnonzero(labels == f)
        inner = distance[np.ix_(members, members)]
        summary.append(
            {
                "family": f + 1,
                "members": len(members),
                "channels": ", ".join(sorted(set(motifs["channel"].iloc[members]))),
                "median_duration_s": float(np.median(durations[members])),
                "medoid": motifs["motif"].iloc[m],
                "cohesion": float(inner[np.triu_indices(len(members), 1)].mean())
                if len(members) > 1
                else 0.0,
            }
        )
    summary_frame = pd.DataFrame(summary)
    family_of = dict(zip(motifs["motif"], motifs["family"], strict=True))
    spots = labelled(inputs, family_of, ctx)
    outcome = f"{best} families" if best else "a continuum of forms, not families"
    words = (
        say("{k} families", k=best)
        if best
        else say("a continuum of forms, not families")
    )
    failed = []
    if not best:
        for _, row in partitions.iterrows():
            reasons = [
                w
                for w, ok in (
                    ("not separated beyond random forms", row["separated"]),
                    ("unstable", row["stable"]),
                    ("a family of one motif", row["no_lone_member"]),
                )
                if not ok
            ]
            failed.append(f"k={int(row['k'])}: {', '.join(reasons)}")
    verdict = Verdict(
        test="average linkage on warped signatures; silhouette against random forms "
        "with the same spectra, stability, no lone member",
        outcome=outcome,
        statistic=float(partitions["silhouette"].max()),
        p=float(valid["p"].min()) if len(valid) else None,
        caveats=tuple(failed),
        power_checked=True,
        correction="Bonferroni across the numbers of families",
    )
    paragraphs = [
        say(
            "{n} motifs grouped by their forms (dynamic time warping) and durations "
            "(weight {weight:g}), from {low} to {high} families, each partition "
            "against {clouds} sets of random forms with the same spectra: "
            "{outcome}.",
            n=len(motifs),
            weight=params["duration_weight"],
            low=params["k_min"],
            high=min(params["k_max"], len(motifs) // 2),
            clouds=params["null_clouds"],
            outcome=words,
        )
    ]
    for _, row in partitions.iterrows():
        paragraphs.append(
            say(
                "k = {k}: silhouette {sil:.2f} (random forms up to {null:.2f}), "
                "stability {stab:.2f}, smallest family {small}.",
                k=int(row["k"]),
                sil=row["silhouette"],
                null=row["null_p95"],
                stab=row["stability"],
                small=int(row["smallest"]),
            )
        )
    label = shapes[0].label if len(shapes) == 1 else f"{len(shapes)} tables of shapes"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Motif families: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Families"), words, key=True)],
        verdict=verdict,
        data={"partitions": partitions.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    ctx.headline(
        f"The motifs fall into {best} distinct families, more distinct than "
        "random forms would be"
        if best
        else "The motifs form a continuum of shapes, not distinct families"
    )
    return {
        "families": Table.of(
            motifs,
            {"duration_s": "s"},
            label=label,
            k=chosen,
            valid=bool(best),
            **lineage(shapes),
            evidence={
                "test": verdict.test,
                "outcome": outcome,
                "p": verdict.p,
                "surrogates": params["null_clouds"],
            },
        ),
        "summary": Table.of(summary_frame, {"median_duration_s": "s"}, label=label),
        "partitions": Table.of(partitions, label=label),
        "occurrences": Events.of(spots, label=label, method="motif families"),
        "verdict": verdict,
        "section": section,
    }


def lineage(shapes: list[Table]) -> dict[str, Any]:
    """What the families inherit from their shapes: kind, comparison, method.

    The method (how the motifs were found, for a catalogue) is handed on only
    when every table of shapes has the same one; otherwise it is ``{}``.
    """
    methods = [t.meta.get("method") or {} for t in shapes]
    same = all(m == methods[0] for m in methods)
    return {
        "kind": shapes[0].meta.get("kind", ""),
        "compare": shapes[0].meta.get("compare", ""),
        "method": dict(methods[0]) if same else {},
    }


def labelled(
    inputs: dict[str, Any], family_of: dict[Any, Any], ctx: Context
) -> pd.DataFrame:
    """The occurrences linked, each with the family of its motif."""
    occurrences = inputs.get("occurrences") or []
    occurrences = occurrences if isinstance(occurrences, list) else [occurrences]
    spots = (
        pd.concat([e.data.to_pandas() for e in occurrences], ignore_index=True)
        if occurrences
        else pd.DataFrame(columns=["channel", "motif", "t_start", "t_end"])
    )
    if len(spots) and "motif" in spots:
        spots["family"] = spots["motif"].map(family_of)
        unknown = spots["family"].isna().sum()
        if unknown:
            ctx.log(f"{unknown} occurrences belong to motifs not among the shapes")
    return spots


def each_alone(
    motifs: pd.DataFrame,
    shapes: list[Table],
    inputs: dict[str, Any],
    params: dict[str, Any],
    ctx: Context,
) -> dict[str, Any]:
    """Too few motifs to test families: each is handed on as its own.

    Finding few motifs is an answer, not a fault: what follows (context,
    order, detectors) still works on them, one family each.
    """
    motifs = motifs.copy()
    motifs["family"] = np.arange(1, len(motifs) + 1)
    motifs["distance_to_medoid"] = 0.0
    summary = pd.DataFrame(
        {
            "family": motifs["family"],
            "members": 1,
            "channels": motifs["channel"].astype(str),
            "median_duration_s": motifs["duration_s"].astype(float),
            "medoid": motifs["motif"],
            "cohesion": 0.0,
        }
    )
    spots = labelled(
        inputs, dict(zip(motifs["motif"], motifs["family"], strict=True)), ctx
    )
    outcome = "not tested: too few motifs"
    verdict = Verdict(
        test="average linkage on warped signatures; not run",
        outcome=outcome,
        caveats=(
            f"{len(motifs)} motif(s): families need at least {LEAST_MOTIFS} to be "
            "told from chance",
        ),
    )
    label = shapes[0].label if len(shapes) == 1 else f"{len(shapes)} tables of shapes"
    words = say("not tested: too few motifs")
    section = report_section(
        ctx,
        NODE,
        params,
        say("Motif families: {label}", label=label),
        subject=label,
        paragraphs=[
            say(
                "{n} motif(s) found: families need at least {least} to be told "
                "from chance, so each is kept as a family of its own.",
                n=len(motifs),
                least=LEAST_MOTIFS,
            )
        ],
        numbers=[number(say("Families"), words, key=True)],
        verdict=verdict,
    )
    ctx.log(outcome)
    ctx.headline(
        f"Too few motifs to look for families ({len(motifs)}, at least "
        f"{LEAST_MOTIFS} needed): each is kept as a family of its own"
    )
    partitions = pd.DataFrame(
        columns=["k", "silhouette", "null_p95", "p", "stability", "smallest", "valid"]
    )
    return {
        "families": Table.of(
            motifs,
            {"duration_s": "s"},
            label=label,
            k=len(motifs),
            valid=False,
            alone=True,
            **lineage(shapes),
        ),
        "summary": Table.of(summary, {"median_duration_s": "s"}, label=label),
        "partitions": Table.of(partitions, label=label),
        "occurrences": Events.of(spots, label=label, method="motif families"),
        "verdict": verdict,
        "section": section,
    }


def synthetic(kind: str, seed: int, per_family: int = 8) -> Table:
    """Shapes of motifs: three families of forms, or forms without families.

    ``families``: a rise, a fall and a notch, each varied a little in time and
    noise; ``continuum``: smooth random forms.
    """
    rng = np.random.default_rng(seed)
    u = np.linspace(0, 1, 32)
    rows = []
    count = 3 * per_family
    for i in range(count):
        if kind == "families":
            shift = rng.uniform(-0.04, 0.04)
            v = u - shift
            form = [
                np.minimum(v / 0.2, 1) * np.exp(-3 * np.maximum(v - 0.2, 0)),
                -np.tanh((v - 0.5) * 8),
                np.where(np.abs(v - 0.6) < 0.08, -1.5, 0.3 * np.sin(2 * np.pi * v)),
            ][i % 3]
            form = form + rng.normal(0, 0.15, 32)
            duration = 3600.0 * [2, 4, 6][i % 3] * rng.uniform(0.8, 1.25)
        else:
            form = np.convolve(rng.normal(0, 1, 48), np.hanning(12), "same")[8:40]
            duration = 3600.0 * rng.uniform(2, 6)
        form = (form - form.mean()) / form.std()
        for position, value in enumerate(form):
            rows.append(
                {
                    "channel": f"c{i % 2}",
                    "motif": f"c{i % 2}:{i}",
                    "duration_s": duration,
                    "position": position,
                    "value": value,
                }
            )
    return Table.of(
        pd.DataFrame(rows), label=f"synthetic {kind}", kind="series", compare="shape"
    )


def power(ctx: Context) -> PowerResult:
    """Three families of forms are found; random forms make none."""
    params = {
        "duration_weight": 0.5,
        "k_min": 2,
        "k_max": 6,
        "null_clouds": 15,
        "resamplings": 8,
        "min_stability": 0.6,
        "alpha": 0.05,
    }
    found = 0
    for seed in range(2):
        rng = np.random.default_rng(seed)
        for kind in ("families", "continuum"):
            motifs, signatures, mode = gather([synthetic(kind, seed)])
            table, _, _ = examine(
                signatures, motifs["duration_s"].to_numpy(float), mode, params, rng
            )
            valid = table[table["valid"]]
            best = (
                int(valid.sort_values("margin", ascending=False)["k"].iloc[0])
                if len(valid)
                else 0
            )
            found += int(best == 3) if kind == "families" else int(best == 0)
    return ctx.power_result(4, found, minimum=4, detail="three families, random none")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Twenty-four motifs of three forms on two channels."""
    return {"shapes": [synthetic("families", 1)]}, {"null_clouds": 15, "resamplings": 8}
